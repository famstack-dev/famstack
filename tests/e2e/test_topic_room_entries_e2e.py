"""End-to-end tests of topic room entries: grouped and single mode.

A topic room (`Topic: <name>`) starts in `entries: grouped`: what a person
sends in one go becomes one entry, closed by a message `--` or by a pause
of `topic_window_minutes`. `!config entries single` files each message on
its own. These tests drive that through the real stack: Synapse, the
archivist in the bot runner and the memory. The AI is the `openai` stand-in.

Run on the e2e laptop:

    script/test remote e2e -k topic_room_entries

Each test creates its own topic room with a unique name and a unique
marker word in its messages, so no test reads another test's state.

Only short, stable parts of the bot's texts are asserted (`--`, the
`!config entries` line), because the wording of the texts still changes.

The pause test needs a short `topic_window_minutes`. The bot reads it from
`stacklets/docs/bot/bot.toml` when the bot runner starts, and the test
instance has no other way to set it. `_short_window` therefore edits the
file, restarts core, and puts the file and the running bot back afterwards.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from nio.api import RoomVisibility
from nio.responses import RoomInviteResponse

from tests.e2e.matrix import (
    ensure_joined,
    event_type,
    resolve_room,
    upload_and_send_file,
    wait_for_room_event,
)
from tests.e2e.openai_stub import stub_classify, stub_reformat
from tests.e2e.test_archivist_e2e import (
    ARCHIVIST_MXID,
    DOCS_ROOM_ALIAS,
    _envelope,
    _wait_for_bot_membership,
)

EYES, CHECK = "👀", "✅"
BOT_TOML = Path(__file__).resolve().parents[2] / "stacklets/docs/bot/bot.toml"
SHORT_WINDOW_MINUTES = 1
MEMORY_OWNER, MEMORY_REPO = "family", "memory"


# Long enough that a lone message counts as a note, not as chat.
_PLAN_TEXT = (
    "The treehouse needs a rope ladder, three planks and a flag before "
    "the summer holidays start, and Bart wants a trapdoor as well."
)


# ── Helpers ───────────────────────────────────────────────────────────────


def _unique() -> str:
    """A word no other test sends, so a memory search finds only this test."""
    return "marker" + uuid.uuid4().hex[:8]


def _norm(key: str) -> str:
    return (key or "").replace("️", "").strip()


def _from_bot(e) -> bool:
    return getattr(e, "sender", None) == ARCHIVIST_MXID


def _said(events, needle: str) -> list:
    """The bot's messages whose text contains `needle`."""
    return [
        e for e in events
        if _from_bot(e) and event_type(e) == "m.room.message"
        and needle in (getattr(e, "body", "") or "")
    ]


def _reacted(events, key: str, target: str) -> bool:
    return any(
        event_type(e) == "m.reaction" and _from_bot(e)
        and getattr(e, "reacts_to", None) == target
        and _norm(getattr(e, "key", "")) == key
        for e in events
    )


async def _send(client, room_id: str, body: str) -> str:
    resp = await client.room_send(
        room_id, "m.room.message", {"msgtype": "m.text", "body": body},
    )
    return resp.event_id


async def _topic_room(homer, name: str) -> tuple[str, object]:
    """Create `Topic: <name>`, invite the archivist, wait for its welcome.

    Returns the room id and the welcome event. The welcome is the bot's
    signal that it listens, so nothing is sent before it.
    """
    create = await homer.room_create(
        name=f"Topic: {name}", visibility=RoomVisibility.private,
    )
    room_id = create.room_id
    assert isinstance(
        await homer.room_invite(room_id, ARCHIVIST_MXID), RoomInviteResponse,
    )
    await _wait_for_bot_membership(homer, room_id)
    welcome = await wait_for_room_event(
        homer, room_id,
        lambda e: _from_bot(e) and event_type(e) == "m.room.message"
        and bool((getattr(e, "body", "") or "").strip()),
        timeout=130,
    )
    assert welcome, "the archivist never posted its welcome"
    return room_id, welcome


async def _ask_config(homer, room_id: str, command: str, *, expect: str):
    """Send a `!config` command and return the bot's answer containing `expect`."""
    await _send(homer, room_id, command)
    answer = await wait_for_room_event(
        homer, room_id,
        lambda e: _from_bot(e) and expect in (getattr(e, "body", "") or ""),
        timeout=45,
    )
    assert answer, f"no answer containing {expect!r} to {command!r}"
    return answer


async def _history(client, room_id: str) -> list:
    """The room's newest 100 events, read from the timeline (not a sync),
    so a wait never loses an event that an earlier wait already saw."""
    resp = await client.room_messages(room_id, limit=100)
    return list(getattr(resp, "chunk", None) or [])


async def _wait_history(client, room_id: str, predicate, *, timeout: int) -> list:
    """Poll the timeline until `predicate(events)` holds; return the events.
    Returns the last read when the time runs out, so the caller's assert
    shows what was there."""
    deadline = time.monotonic() + timeout
    events = await _history(client, room_id)
    while not predicate(events) and time.monotonic() < deadline:
        await asyncio.sleep(3)
        events = await _history(client, room_id)
    return events


async def _filed_notices(homer, room_id: str, *, want: int, timeout: int = 150):
    """The bot's "Filed:" notices, once at least `want` exist."""
    events = await _wait_history(
        homer, room_id, lambda evs: len(_said(evs, "Filed:")) >= want,
        timeout=timeout,
    )
    return _said(events, "Filed:")


async def _no_more_notices(homer, room_id: str, *, seconds: float = 25.0) -> list:
    """The notices after a quiet stretch, to prove none follows."""
    await asyncio.sleep(seconds)
    return _said(await _history(homer, room_id), "Filed:")


def _entry_files_with(code, marker: str, timeout: int = 90) -> list[str]:
    """Paths of the memory's notes whose text holds `marker`. A topic's own
    page is no entry, so only files under `notes/` count."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        hits = []
        for item in code.list_tree(MEMORY_OWNER, MEMORY_REPO):
            path = item.get("path", "")
            if item.get("type") != "blob" or "/notes/" not in path:
                continue
            got = code.get_file(MEMORY_OWNER, MEMORY_REPO, path)
            if got and marker in (got.get("content") or ""):
                hits.append(path)
        if hits:
            return hits
        time.sleep(3)
    return []


def _classify_stub(openai, title: str) -> None:
    stub_classify(openai, {
        "title": title, "persons": ["Homer"], "tags": ["Treehouse"],
        "summary": f"{title}.", "facts": [],
    })


@contextmanager
def _short_window(test_stack):
    """Run with `topic_window_minutes = 1`, then restore file and bot.

    The bot reads the setting at start, so core restarts on both sides.
    The original file is written back also when the test fails.
    """
    original = BOT_TOML.read_text()
    changed = re.sub(
        r"(?m)^topic_window_minutes\s*=.*$",
        f"topic_window_minutes = {SHORT_WINDOW_MINUTES}", original,
    )
    assert changed != original or f"= {SHORT_WINDOW_MINUTES}" in original, \
        "topic_window_minutes not found in bot.toml"
    BOT_TOML.write_text(changed)
    try:
        test_stack.run("restart", "core", timeout=180)
        yield
    finally:
        BOT_TOML.write_text(original)
        test_stack.run("restart", "core", timeout=180)


# ── 1. A new room starts grouped ──────────────────────────────────────────


async def test_new_topic_room_starts_grouped(bdd, openai, paperless, code, homer):
    """Given a new topic room, when the archivist joins, then its welcome is
    the grouped welcome and `!config` shows `entries: grouped`."""
    bdd.scenario("A new topic room starts grouped")
    room_id, welcome = await _topic_room(homer, f"Grouped {_unique()}")

    bdd.then("the welcome explains `--`, and names the way to single mode")
    body = welcome.body
    assert "--" in body, body
    assert "!config entries single" in body, body

    bdd.and_("`!config` shows entries: grouped")
    shown = await _ask_config(homer, room_id, "!config", expect="entries")
    assert re.search(r"entries\W+grouped", shown.body), shown.body


# ── 2. `--` closes an entry ───────────────────────────────────────────────


async def test_dashes_close_an_entry(bdd, openai, paperless, code, homer):
    """Given a grouped room, when Homer sends a sentence, a link and `--`,
    then 👀 marks the first message while it waits, one notice follows, ✅
    marks the first message, and one entry holds both."""
    bdd.scenario("`--` closes one entry holding a sentence and a link")
    marker = _unique()
    # The link is classified as a page, then the entry as a note.
    _classify_stub(openai, f"Treehouse link {marker}")
    _classify_stub(openai, f"Treehouse plan {marker}")
    room_id, _ = await _topic_room(homer, f"Dashes {marker}")

    bdd.when("Homer sends a sentence, a link and `--`")
    first = await _send(homer, room_id, f"We need planks for the treehouse {marker}")
    await _send(homer, room_id, "https://en.wikipedia.org/wiki/Tree_house")
    waiting = await _wait_history(
        homer, room_id, lambda evs: _reacted(evs, EYES, first), timeout=20,
    )
    bdd.then("the first message has 👀 while the entry is open")
    assert _reacted(waiting, EYES, first), "no 👀 on the first message"
    assert not _said(waiting, "Filed:"), "filed before `--`"
    await _send(homer, room_id, "--")

    bdd.then("one notice follows and the first message has ✅")
    notices = await _filed_notices(homer, room_id, want=1)
    done = await _wait_history(
        homer, room_id, lambda evs: _reacted(evs, CHECK, first), timeout=60,
    )
    assert _reacted(done, CHECK, first), "no ✅ on the first message"
    assert len(notices) == 1, [n.body for n in notices]

    bdd.and_("one entry in the memory holds the sentence and the link")
    files = _entry_files_with(code, marker)
    assert len(files) == 1, files
    text = code.get_file(MEMORY_OWNER, MEMORY_REPO, files[0])["content"]
    assert "en.wikipedia.org/wiki/Tree_house" in text, text
    assert "We need planks for the treehouse" in text, text


# ── 3. The pause closes an entry ──────────────────────────────────────────


async def test_pause_closes_an_entry(bdd, openai, paperless, code, test_stack, homer):
    """Given a grouped room and a short pause, when Homer sends two messages
    and nothing else, then one entry is filed after the pause."""
    bdd.scenario("The pause closes one entry")
    marker = _unique()
    _classify_stub(openai, f"Pause plan {marker}")
    with _short_window(test_stack):
        room_id, _ = await _topic_room(homer, f"Pause {marker}")

        bdd.when("Homer sends two messages and stops")
        await _send(homer, room_id, f"Paint the door green {marker}")
        await _send(homer, room_id, "And the roof red")

        bdd.then("one entry is filed after the pause")
        notices = await _filed_notices(homer, room_id, want=1, timeout=240)
        assert len(notices) == 1, [n.body for n in notices]
        files = _entry_files_with(code, marker)
        assert len(files) == 1, files
        text = code.get_file(MEMORY_OWNER, MEMORY_REPO, files[0])["content"]
        assert "And the roof red" in text, text
        later = await _no_more_notices(homer, room_id, seconds=10)
        assert len(later) == 1, "a second entry was filed"


# ── 4. Separate entries ───────────────────────────────────────────────────


async def test_two_closed_groups_are_two_entries(bdd, openai, paperless, code, homer):
    """Given a grouped room, when Homer sends a message, `--`, another
    message, `--`, then two entries are filed."""
    bdd.scenario("Two groups, two entries")
    marker = _unique()
    _classify_stub(openai, f"First plan {marker}")
    _classify_stub(openai, f"Second plan {marker}")
    room_id, _ = await _topic_room(homer, f"Separate {marker}")

    bdd.when("Homer sends two groups, each closed with `--`")
    await _send(homer, room_id, f"Buy rope {marker}one. {_PLAN_TEXT}")
    await _send(homer, room_id, "--")
    await _send(homer, room_id, f"Buy nails {marker}two. {_PLAN_TEXT}")
    await _send(homer, room_id, "--")

    bdd.then("two notices and two entries exist")
    notices = await _filed_notices(homer, room_id, want=2)
    assert len(notices) == 2, [n.body for n in notices]
    one = _entry_files_with(code, f"{marker}one")
    two = _entry_files_with(code, f"{marker}two")
    assert len(one) == 1 and len(two) == 1, (one, two)
    assert one != two, "both groups landed in one entry"


# ── 5. Switch to single ───────────────────────────────────────────────────


async def test_switch_to_single_files_each_message(bdd, openai, paperless, code, homer):
    """Given a grouped room, when a member sends `!config entries single`,
    then the reply is the switch text and the next message is filed at once
    as its own note."""
    bdd.scenario("Switch a topic room to single")
    marker = _unique()
    _classify_stub(openai, f"Single note {marker}")
    room_id, _ = await _topic_room(homer, f"Single {marker}")

    bdd.when("a member sends `!config entries single`")
    await _ask_config(
        homer, room_id, "!config entries single", expect="!config entries grouped",
    )
    bdd.then("the reply names the way back")  # checked by `expect` above

    bdd.when("Homer sends one long message, with no `--`")
    long_text = (
        f"The treehouse needs a rope ladder, three planks and a flag {marker}. "
        "Bart wants a trapdoor, Lisa wants a bookshelf, and Homer wants a "
        "fridge up there before the summer ends, whatever it costs."
    )
    await _send(homer, room_id, long_text)

    bdd.then("it is filed on its own, with no pause and no `--`")
    assert _entry_files_with(code, marker, timeout=120), "message was not filed at once"


# ── 6. Switch to grouped ──────────────────────────────────────────────────


async def test_switch_to_grouped_collects_messages(bdd, openai, paperless, code, homer):
    """Given a single room, when a member sends `!config entries grouped`,
    then the reply is the switch text and the next two messages plus `--`
    become one entry."""
    bdd.scenario("Switch a topic room back to grouped")
    marker = _unique()
    _classify_stub(openai, f"Grouped again {marker}")
    room_id, _ = await _topic_room(homer, f"Regroup {marker}")
    await _ask_config(homer, room_id, "!config entries single",
                      expect="!config entries grouped")

    bdd.when("a member sends `!config entries grouped`")
    reply = await _ask_config(
        homer, room_id, "!config entries grouped", expect="!config entries single",
    )
    assert "--" in reply.body, reply.body

    bdd.when("Homer sends two messages and `--`")
    await _send(homer, room_id, f"Rope ladder {marker}")
    await _send(homer, room_id, "Trapdoor")
    await _send(homer, room_id, "--")

    bdd.then("one notice and one entry")
    notices = await _filed_notices(homer, room_id, want=1)
    assert len(notices) == 1, [n.body for n in notices]
    files = _entry_files_with(code, marker)
    assert len(files) == 1, files
    text = code.get_file(MEMORY_OWNER, MEMORY_REPO, files[0])["content"]
    assert "Trapdoor" in text, text


# ── 7. Other rooms are unchanged ──────────────────────────────────────────


async def test_documents_room_ignores_entries_mode(
    bdd, openai, paperless, paperless_scope, homer, sample_invoice_pdf,
):
    """Given the documents room, when `!config entries grouped` is sent
    there, then a document is still filed as before."""
    bdd.scenario("The documents room is unaffected by entries mode")
    scope = paperless_scope
    stub_classify(openai, {
        "title": scope.tag("Duff Insurance - Entries check"),
        "topics": [scope.tag("Insurance")],
        "persons": ["Homer"],
        "correspondent": scope.tag("Duff Insurance"),
        "document_type": "Invoice",
        "date": "2026-03-15",
        "summary": "Annual car insurance renewal.",
        "facts": ["EUR 340.00/year"],
        "action_items": [],
    })
    stub_reformat(openai, "# Entries check\n\nDuff Insurance.")
    room_id = await resolve_room(homer, DOCS_ROOM_ALIAS)
    await ensure_joined(homer, room_id)

    bdd.when("`!config entries grouped` is sent in the documents room")
    await _ask_config(
        homer, room_id, "!config entries grouped", expect="!config entries single",
    )

    bdd.and_("Homer uploads an invoice")
    await upload_and_send_file(
        homer, room_id, sample_invoice_pdf, filename="invoice.pdf",
        mime_type="application/pdf", msgtype="m.file",
    )

    bdd.then("the archivist files it and posts its classification summary")
    try:
        summary = await wait_for_room_event(
            homer, room_id,
            lambda e: _from_bot(e) and event_type(e) == "m.room.message"
            and _envelope(e) is not None,
            timeout=180,
        )
        assert summary, "no classification summary: the document was not filed"
    finally:
        # The documents room is shared: leave its entries option as it was.
        await _send(homer, room_id, "!config entries single")
