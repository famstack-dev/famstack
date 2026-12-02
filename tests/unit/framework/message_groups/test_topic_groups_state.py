"""What the message-group collector does when its state file fails.

The collector keeps the held messages of every room in one state file
(`topic-groups.json`): the open messages, the closed groups that wait to be
filed, and the ids of filed messages. These tests drive the collector through
its public API (`add`, `run`, `loop`, `holds`) over a real file in a real
folder. A failure is made the way a disk makes it: a file that is not JSON,
a directory where the file should be, a folder the collector may not write.
No code is patched.

What they pin: an unreadable file is moved aside, never overwritten, so its
held messages can be recovered; a message held while a save fails reaches
the file at the next save that works; a failed save does not stop the
minute loop; a readable file and a working disk change nothing; a
saved message keeps the keys an installed release reads.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from loguru import logger

from stack.message_groups.collector import GroupCollector
from stack.message_groups.held import HeldMessage

QUILT = "!quilt:simpson"
MARGE = "@marge:simpson"
T0 = 1_700_000_000_000
MINUTE = 60_000

HELD_BEFORE = {QUILT: {"messages": [{"event_id": "$old", "sender": MARGE, "ts": T0,
                                     "kind": "text", "body": "the yellow border first"}],
                       "closed": [], "newest_ts": T0, "back_off": {}, "filed": []}}


# ── Helpers ──────────────────────────────────────────────────────────────


def line(event_id: str, body: str, ts: int) -> HeldMessage:
    """A held text message of Marge, as `held_message` records it."""
    return HeldMessage(event_id, MARGE, ts, "text", body)


class Filings:
    """The `file_group` the collector calls: keeps each group it was given."""

    def __init__(self):
        self.groups: list[list[str]] = []

    async def __call__(self, room_id: str, messages: list[HeldMessage]) -> bool:
        self.groups.append([m.event_id for m in messages])
        return True


def collector(state: Path, filings: Filings | None = None) -> GroupCollector:
    return GroupCollector(state, file_group=filings or Filings(), window_minutes=30)


@contextmanager
def warnings():
    """The warnings the collector logs inside the block, as plain lines."""
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="WARNING")
    try:
        yield lines
    finally:
        logger.remove(sink)


@contextmanager
def read_only(folder: Path):
    """A folder nobody may write into, as on a full or read-only disk."""
    folder.chmod(0o555)
    try:
        yield
    finally:
        folder.chmod(0o755)


# ── An unreadable state file is moved aside ──────────────────────────────


def test_a_state_file_that_is_not_json_is_moved_aside_before_the_next_save(tmp_path):
    """Given a `topic-groups.json` that is not JSON (a cut-off write),
    when the next message arrives,
    then the old file is at `topic-groups.json.broken`, byte for byte, the
    new state holds only the new message, and a warning names both paths.

    Overwriting it would lose every room's held messages and filed ids,
    and a filed id that is gone lets a deleted card come back."""
    state = tmp_path / "topic-groups.json"
    cut_off = json.dumps(HELD_BEFORE)[:40]
    state.write_text(cut_off, encoding="utf-8")

    with warnings() as logged:
        asyncio.run(collector(state).add(QUILT, line("$new", "blue squares in the middle", T0)))

    broken = tmp_path / "topic-groups.json.broken"
    assert broken.read_text(encoding="utf-8") == cut_off
    assert [m["event_id"] for m in json.loads(state.read_text())[QUILT]["messages"]] == ["$new"]
    assert any(str(state) in w and str(broken) in w for w in logged)


def test_an_older_broken_file_is_kept_when_another_is_moved_aside(tmp_path):
    """Given a `topic-groups.json.broken` from an earlier failure and a new
    unreadable state file,
    when the collector reads its state,
    then both broken files are kept, the earlier one unchanged."""
    state = tmp_path / "topic-groups.json"
    earlier = tmp_path / "topic-groups.json.broken"
    earlier.write_text("the first failure", encoding="utf-8")
    state.write_text("the second failure", encoding="utf-8")

    assert collector(state).holds(QUILT, "$old") is False

    assert earlier.read_text(encoding="utf-8") == "the first failure"
    kept = sorted(p.read_text(encoding="utf-8") for p in tmp_path.glob("topic-groups.json.broken*"))
    assert kept == ["the first failure", "the second failure"]
    assert not state.exists()


def test_a_state_file_that_cannot_be_read_is_moved_aside(tmp_path):
    """Given a directory where `topic-groups.json` should be (a read error),
    when the next message arrives,
    then the directory is at `topic-groups.json.broken` with its contents,
    and the message is held in a new state file."""
    state = tmp_path / "topic-groups.json"
    state.mkdir()
    (state / "inside").write_text("kept", encoding="utf-8")

    with warnings() as logged:
        asyncio.run(collector(state).add(QUILT, line("$new", "blue squares in the middle", T0)))

    assert (tmp_path / "topic-groups.json.broken" / "inside").read_text() == "kept"
    assert collector(state).holds(QUILT, "$new")
    assert logged


@pytest.mark.parametrize("unreadable", [b"[]", b'{"\xff\xfe": 1}'],
                         ids=["json-that-is-not-an-object", "bytes-that-are-not-utf-8"])
def test_a_state_file_of_the_wrong_shape_is_moved_aside(tmp_path, unreadable):
    """Given a `topic-groups.json` that is JSON but not an object, or not
    UTF-8 at all,
    when the next message arrives,
    then the file is at `topic-groups.json.broken` as it was, and the
    message is held in a new state file.

    Starting empty over it would overwrite it at the next save, and a
    file that fails every read would drop every message of every room."""
    state = tmp_path / "topic-groups.json"
    state.write_bytes(unreadable)

    asyncio.run(collector(state).add(QUILT, line("$new", "blue squares in the middle", T0)))

    assert (tmp_path / "topic-groups.json.broken").read_bytes() == unreadable
    assert collector(state).holds(QUILT, "$new")


# ── A failed save ────────────────────────────────────────────────────────


def test_a_message_held_while_the_disk_is_full_reaches_the_file_at_the_next_minute(tmp_path):
    """Given a folder the collector cannot write (a full disk),
    when a message arrives, the drain hands it over again, the disk is
    back and the minute loop passes once,
    then the file holds the message once, and one error was logged.

    The drain moves past a message once its handler returned, so the
    collector is the only place that still has it."""
    state = tmp_path / "topic-groups.json"
    topics = collector(state)
    new = line("$new", "blue squares in the middle", T0)

    with read_only(tmp_path), warnings() as logged:
        asyncio.run(topics.add(QUILT, new))
        asyncio.run(topics.add(QUILT, replace(new)))
        assert topics.holds(QUILT, "$new")
    asyncio.run(topics.run(T0 + MINUTE))

    held = json.loads(state.read_text(encoding="utf-8"))[QUILT]["messages"]
    assert [m["event_id"] for m in held] == ["$new"]
    assert len(logged) == 1


def test_a_message_held_while_the_disk_is_full_reaches_the_file_with_the_next_message(tmp_path):
    """Given a message held while the folder could not be written,
    when the disk is back and the next message arrives,
    then the file holds both messages, in the order they came."""
    state = tmp_path / "topic-groups.json"
    topics = collector(state)

    with read_only(tmp_path):
        asyncio.run(topics.add(QUILT, line("$first", "blue squares in the middle", T0)))
    asyncio.run(topics.add(QUILT, line("$second", "and a yellow border", T0 + MINUTE)))

    held = json.loads(state.read_text(encoding="utf-8"))[QUILT]["messages"]
    assert [m["event_id"] for m in held] == ["$first", "$second"]


def test_the_minute_loop_goes_on_when_a_save_fails(tmp_path):
    """Given a held group whose window has passed and a folder the collector
    cannot write,
    when the minute loop runs several steps,
    then the loop is still running and logged the failure once; once the
    folder is writable, the next step saves the group as filed.

    A loop that stopped on a full disk would never file a group again."""
    state = tmp_path / "topic-groups.json"
    state.write_text(json.dumps(HELD_BEFORE), encoding="utf-8")
    filings = Filings()
    steps: list[int] = []
    topics = GroupCollector(state, file_group=filings, window_minutes=30,
                            behind=lambda: steps.append(1) or ())

    async def steps_until(count: int, loop: asyncio.Task) -> None:
        while len(steps) < count and not loop.done():
            await asyncio.sleep(0)

    async def a_full_disk_then_a_working_one() -> tuple[bool, list[str]]:
        loop = asyncio.create_task(topics.loop(pause_s=0))
        with read_only(tmp_path), warnings() as logged:
            await steps_until(3, loop)
        alive = not loop.done()
        await steps_until(5, loop)
        loop.cancel()
        return alive, logged

    alive, logged = asyncio.run(a_full_disk_then_a_working_one())

    assert alive
    assert len(logged) == 1
    assert filings.groups == [["$old"]]
    assert "$old" in json.loads(state.read_text(encoding="utf-8"))[QUILT]["filed"]


# ── The resting state ────────────────────────────────────────────────────


def test_a_missing_state_file_starts_empty_without_a_warning(tmp_path):
    """Given no state file yet (a new install),
    when the first message arrives,
    then it is held, nothing is moved aside and nothing is logged."""
    state = tmp_path / "session" / "topic-groups.json"

    with warnings() as logged:
        asyncio.run(collector(state).add(QUILT, line("$new", "blue squares in the middle", T0)))

    assert collector(state).holds(QUILT, "$new")
    assert not list(state.parent.glob("*.broken*"))
    assert logged == []


def test_a_readable_state_file_keeps_its_messages(tmp_path):
    """Given a readable state file with a held message and a working disk,
    when another message arrives and the window then passes,
    then both are filed as one group, nothing is moved aside and nothing
    is logged."""
    state = tmp_path / "topic-groups.json"
    state.write_text(json.dumps(HELD_BEFORE), encoding="utf-8")
    filings = Filings()

    with warnings() as logged:
        topics = collector(state, filings)
        asyncio.run(topics.add(QUILT, line("$new", "blue squares in the middle", T0 + MINUTE)))
        asyncio.run(topics.run(T0 + 40 * MINUTE))

    assert filings.groups == [["$old", "$new"]]
    assert not list(tmp_path.glob("*.broken*"))
    assert logged == []


def test_a_state_file_with_a_sign_from_an_earlier_release_still_files_its_group(tmp_path):
    """Given a state file written before the 👀 was dropped, with a `sign` on
    a held message, when the window passes, then the group is filed."""
    state = tmp_path / "topic-groups.json"
    held = {QUILT: {**HELD_BEFORE[QUILT],
                    "messages": [{**HELD_BEFORE[QUILT]["messages"][0], "sign": "$r1"}]}}
    state.write_text(json.dumps(held), encoding="utf-8")
    filings = Filings()

    with warnings() as logged:
        asyncio.run(collector(state, filings).run(T0 + 40 * MINUTE))

    assert filings.groups == [["$old"]]
    assert logged == []


def test_a_saved_message_keeps_the_keys_an_installed_release_reads(tmp_path):
    """Given a working disk,
    when a line and a photo arrive,
    then the state file records the line with exactly the keys `event_id`,
    `sender`, `ts`, `kind`, `body` and `caption`, and the photo adds `url`.

    The state file outlives a release: a renamed key would leave the held
    messages of an installed release unreadable after an update."""
    state = tmp_path / "topic-groups.json"
    topics = collector(state)
    picture = HeldMessage("$p1", MARGE, T0 + MINUTE, "image", url="mxc://simpson/p1")

    asyncio.run(topics.add(QUILT, line("$l1", "blue squares in the middle", T0)))
    asyncio.run(topics.add(QUILT, picture))

    held = json.loads(state.read_text(encoding="utf-8"))[QUILT]["messages"]
    base = {"event_id", "sender", "ts", "kind", "body", "caption"}
    assert [set(m) for m in held] == [base, base | {"url"}]


@pytest.fixture(autouse=True)
def _writable_again(tmp_path):
    """Give the test's folder its write permission back, so pytest can
    remove it also when a test failed inside `read_only`."""
    yield
    tmp_path.chmod(0o755)
