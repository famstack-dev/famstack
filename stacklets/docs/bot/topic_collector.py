"""topic_collector: what a person sends in one go in a topic room, held until it is one note.

    collector = TopicCollector(state_path, file_group=captures.capture_group,
                               window_minutes=30, enabled=True)
    await collector.add(room_id, held_message(event, content))   # a line, a photo, "--"
    await collector.edit(room_id, "$line", "the new words", sender="@marge:simpson")
    await collector.run(now_ms)                                    # the minute loop's step

What is it?
    With the route on (`topic_entries`), a topic room does not file each
    message on its own. The collector keeps the messages of each person in
    a state file, in the order the drain hands them over. A group closes
    when its person sends "--" (`is_close_marker`), or when the window
    (`topic_window_minutes`) has passed since the person's last message.
    A closed group is handed to `file_group` as one list, and that files it
    as one note. With a window of 0, each message closes its own group at
    once. A room then files each message through the same path.

How is a group made?
    `stack.message_groups.group_messages` makes the groups, one per person
    per go. A held message has no parent, because a quote reply to a
    person's message is an ordinary message of its sender here. Only the
    archivist's own threads and its notices take replies, and those never
    reach the collector.

    Marge, 30 minute window:
        10:00 photo, 10:01 photo, 10:02 "blue squares", 10:03 "yellow border"
        10:04 "--"         -> one group of four messages, closed at 10:04
        (no "--")          -> closed at 10:33, by the minute loop

Why does the window run on event times?
    After an outage, the drain hands over a backlog of messages sent hours
    ago. The window must measure the pauses between them, not the time
    they arrive. `add` closes groups at the room's newest event time. The
    minute loop leaves a room alone while the drain still reads it
    (`DueRooms.due`), because its backlog is not read yet. Only a room that
    is caught up is closed by the clock.

What does a held message carry?
    The record `held_message` makes, and `sign`: the id of the reaction
    that `sign_first` set on the group's first message. It is kept in the
    state file, so that a restart can still remove it (`lift_sign`, in
    `_settle`, when the group is done).

What does the state file guard?
    - An add is idempotent by event id. It is saved before `add` returns,
      because the drain may stop right after the handler.
    - A save that fails (a full disk) keeps the state in memory, and the
      next add and every minute-loop pass try the save again. A restart
      while the save still fails loses what was held since the last save
      that worked.
    - A closed group is kept in the state as one group (`closed`) until it
      is filed, also while its filing fails. A later message of the same
      person starts a new group, because a group is one go of one person.
    - A group leaves the state only after `file_group` returned True. A
      stop between the write and the notice files it again. The filing core
      then finds the card on file (its first event id) and writes nothing.
    - The ids of filed messages are kept for a while (`FILED_KEPT`),
      because a replay of a filed message must not come back as a group.
    - A failed filing waits (`BACK_OFF_MINUTES`, doubled up to
      `BACK_OFF_MAX_MINUTES`) before the next try.
    - A room the bot has left is not tried, and its groups stay in the
      state. They file once the bot is back in the room.
    - Only the sender of a message can edit its words in the state.
    - A state file that cannot be read is moved to `<name>.broken` (or
      `.broken.<n>`) before anything is saved, and the state starts empty.
      A missing file starts empty without a word.

What does it not do?
    It does not decide which messages are held. The archivist hands over
    only what its route lets through: no mention, question, thread or
    command. A link joins the group like a line. It does not file:
    `file_group` does. A group of fewer than `MIN_WORDS` words and no
    photo, voice message, file or link is let go without filing ("ok",
    "👍").

With the route turned off, `run` files every group that is still open.
It ignores the window, because no new message can close the group.

Debt: one lock covers the whole collector, and the minute loop holds it
while it files the groups of every room. A message that the drain hands
over meanwhile waits for the lock. When it waits longer than the bot's
handler timeout (1800 s), the message is lost. Trigger: filings that
hold the lock that long, or many busy topic rooms.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Iterable

from loguru import logger

from stack.message_groups import MessageGroup, group_messages, is_close_marker

from .group_links import links_of
from .text_utils import strip_reply_fallback

__all__ = ["TopicCollector", "held_message", "replaced_words"]

# Fewer words than this, and no photo, voice message or file, is chat
# ("ok", "👍", "see you later"), not something to keep.
MIN_WORDS = 4

# The first wait after a failed filing, and the longest. A filing fails
# when the memory or the model is down, which takes minutes to hours.
BACK_OFF_MINUTES = 5
BACK_OFF_MAX_MINUTES = 60

# How many filed event ids each room remembers, so a replay of a filed
# message is not held again. The drain replays recent events only.
FILED_KEPT = 500

# The minute loop's pause, in seconds.
LOOP_S = 60

MINUTE_MS = 60_000

FileGroup = Callable[[str, list[dict]], Awaitable[bool]]

# Called with the room and the record of a message that starts a group
# that waits for its window. Returns the id of the sign it set on the
# message, or None.
SignFirst = Callable[[str, dict], Awaitable["str | None"]]

# Called with the room and the sign's id when a group is let go without
# filing, so the sign does not stay on a message nothing will come of.
LiftSign = Callable[[str, "str | None"], Awaitable[None]]


class TopicCollector:
    """Holds a topic room's open messages and files each group once it closes.

        collector = TopicCollector(Path("session/topic-groups.json"),
                                   file_group=file_group, window_minutes=30)
        await collector.add("!quilt:simpson", {"event_id": "$l1", "sender": "@marge:simpson",
                                                "ts": 1700000000000, "kind": "text",
                                                "body": "Lisa wants blue squares"})
        collector.holds("!quilt:simpson", "$l1")   # True, until the group is filed
    """

    def __init__(self, state_path: Path, *, file_group: FileGroup, window_minutes: int,
                 enabled: bool = True, behind: Callable[[], Iterable[str]] = lambda: (),
                 present: Callable[[str], bool] = lambda _room_id: True,
                 sign_first: SignFirst | None = None, lift_sign: LiftSign | None = None):
        """`file_group(room_id, messages)` files one closed group and returns
        whether it is done (filed, on file already, or nothing to file).
        `behind()` names the rooms the drain has not caught up on yet.
        `present(room_id)` says whether the bot is still in the room.
        `sign_first(room_id, message)` shows that a group is being collected: it
        runs for the first message of each group that waits for its window,
        and its answer is kept on the message as `sign` until the group is
        filed (`file_group` reads it there). `lift_sign(room_id, sign)` removes
        the sign of a group that is let go without filing."""
        self.state_path = Path(state_path)
        self.enabled = enabled
        self._window_ms = max(0, window_minutes) * MINUTE_MS
        self._file_group = file_group
        self._behind = behind
        self._present = present
        self._sign_first = sign_first
        self._lift_sign = lift_sign
        self._lock = asyncio.Lock()
        # The state whose save failed (newer than the file), else None.
        self._unsaved: dict | None = None

    def holds(self, room_id: str, event_id: str) -> bool:
        """Whether `event_id` is a message of `room_id` that waits to be filed."""
        room = self._state().get(room_id) or {}
        return any(m["event_id"] == event_id for m in _waiting(room))

    async def add(self, room_id: str, message: dict) -> None:
        """Hold one message, then file the groups it closed.

        A message already held or already filed is ignored. The state is
        saved before the groups are filed, because a stop during the
        filing must lose nothing. `message` is what `held_message` returns."""
        async with self._lock:
            state = self._state()
            room = state.setdefault(room_id, _empty_room())
            known = ({m["event_id"] for m in room["messages"]} | set(room["filed"])
                     | {i for group in room["closed"] for i in group["ids"]})
            if message["event_id"] in known:
                return
            room["messages"].append(message)
            room["newest_ts"] = max(room.get("newest_ts", 0), int(message["ts"]))
            self._save(state)
            if await self._starts_waiting_group(room, message):
                message["sign"] = await self._sign_first(room_id, message)
                self._save(state)
            await self._close(state, room_id, now_ms=room["newest_ts"])

    async def _starts_waiting_group(self, room: dict, message: dict) -> bool:
        """Whether `message` is the first of a group that waits for its window.

        Not when there is no window (each message closes its own group at
        once), not for a close marker, and not for a message that joins a
        group that is open already."""
        if not (self._sign_first and self.enabled and self._window_ms):
            return False
        if is_close_marker(message.get("body", "")):
            return False
        for group in group_messages([_Held.of(m) for m in room["messages"]],
                                    window_s=self._window_ms / 1000):
            if message["event_id"] in group.event_ids:
                return group.event_ids[0] == message["event_id"]
        return False

    async def edit(self, room_id: str, event_id: str, body: str, *, sender: str) -> bool:
        """Replace the words of a waiting message. True when it was replaced.

        An edit never adds a message: the edit of a filed or unknown message
        changes nothing. Only the message's own sender can change its words,
        because the note is that person's: an edit from anyone else changes
        nothing."""
        async with self._lock:
            state = self._state()
            for message in _waiting(state.get(room_id) or {}):
                if message["event_id"] == event_id and message["sender"] == sender:
                    message["body"] = body
                    self._save(state)
                    return True
            return False

    async def run(self, now_ms: int, *, behind: Iterable[str] = ()) -> None:
        """File every group that is closed at `now_ms`.

        A room in `behind` waits for the drain, because its newest messages
        are not handed over yet. A room the bot is not in waits too, because
        no filing can work there. It gets no try and no back-off. Its groups
        stay in the state and file once the bot is back. With the route
        off, every open group is filed, closed or not."""
        async with self._lock:
            state = self._state()
            skip = set(behind)
            for room_id in [r for r in state if r not in skip and self._present(r)]:
                await self._close(state, room_id, now_ms=now_ms)
            if self._unsaved is not None:
                self._save(state)

    async def loop(self, *, pause_s: float = LOOP_S) -> None:
        """Run once a minute on the clock, for the rooms the drain caught up on.

        A failed step (a full disk, a filing that raised) is logged and the
        loop goes on, because a loop that stopped would file no group again."""
        while True:
            await asyncio.sleep(pause_s)
            try:
                await self.run(int(time.time() * 1000), behind=self._behind())
            except Exception as e:
                logger.exception("[archivist] topic groups: the minute step failed: {}", e)

    # ── Closing groups ──────────────────────────────────────────────────

    async def _close(self, state: dict, room_id: str, *, now_ms: int) -> None:
        """Set the room's closed groups aside, then file them, oldest first."""
        room = state[room_id]
        self._set_aside(room, now_ms)
        self._save(state)
        waiting = []
        for group in room["closed"]:
            if not await self._settle(room, room_id, group, now_ms):
                waiting.append(group)
        room["closed"] = waiting
        if not waiting:
            room["back_off"] = {}
        self._save(state)

    def _set_aside(self, room: dict, now_ms: int) -> None:
        """Move each group that closed from the open messages to `closed`.

        A closed group stays one group until it is filed, because it is one
        go of one person: a later message of the same person starts a new
        group, also while the filing of the closed one fails. A marker is
        kept with its group's ids, so a replay of it closes nothing again.
        A marker that closed nothing goes."""
        groups = group_messages([_Held.of(m) for m in room["messages"]],
                                window_s=self._window_ms / 1000)
        still_open: list[str] = []
        for group in groups:
            if not self._is_closed(group, now_ms):
                still_open.extend(group.event_ids)
                continue
            ids = list(group.event_ids)
            if group.ended_by not in ids:
                ids.append(group.ended_by)
            room["closed"].append({
                "ids": ids,
                "messages": [m for m in room["messages"] if m["event_id"] in group.event_ids],
            })
        room["messages"] = [m for m in room["messages"] if m["event_id"] in still_open]

    def _is_closed(self, group: MessageGroup, now_ms: int) -> bool:
        closed_by_marker = group.ended_by not in group.event_ids
        return not self.enabled or closed_by_marker or group.closes_at_ms <= now_ms

    async def _settle(self, room: dict, room_id: str, group: dict, now_ms: int) -> bool:
        """File one closed group; True when it may leave the state.

        The sign of the group's first message is lifted here, in the one
        place where a group is done: filed, a links-only group, or too
        little to file. A failed filing keeps the sign for the retry."""
        messages = group["messages"]
        first = messages[0]["event_id"]
        wait = room["back_off"].get(first)
        if wait and now_ms < wait["next_try_ms"]:
            return False
        if not _too_little(messages):
            try:
                done = await self._file_group(room_id, messages)
            except Exception as e:
                logger.warning("[archivist] topic groups: filing {} failed: {}", first, e)
                done = False
            if not done:
                room["back_off"][first] = _next_wait(wait, now_ms)
                return False
        if self._lift_sign:
            await self._lift_sign(room_id, messages[0].get("sign"))
        room["back_off"].pop(first, None)
        room["filed"] = (room["filed"] + group["ids"])[-FILED_KEPT:]
        return True

    # ── The state file ──────────────────────────────────────────────────

    def _state(self) -> dict:
        """The state of every room: the one a failed save kept in memory, else
        the file's, else empty when there is no file.

        A file that cannot be read, is not UTF-8 JSON or holds no object is
        moved aside (`_move_aside`) and the state starts empty. When that
        move fails, the OSError is raised, so nothing is saved over the file."""
        if self._unsaved is not None:
            return self._unsaved
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(f"the top level is a {type(data).__name__}, not an object")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:  # ValueError covers bad JSON and bad UTF-8
            # Never saved over: a lost filed id lets a deleted card come back.
            broken = _move_aside(self.state_path)
            logger.warning("[archivist] topic groups: {} is unreadable ({}), moved it to {} "
                           "and starting empty", self.state_path, e, broken)
            return {}
        return {room_id: {**_empty_room(), **room} for room_id, room in data.items()
                if isinstance(room, dict)}

    def _save(self, state: dict) -> None:
        """Write `state`; on failure keep it in memory (`_state` reads it there)."""
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as e:
            if self._unsaved is None:  # once per run of failures, not every minute
                logger.error("[archivist] topic groups: could not save {}, holding the "
                             "messages in memory until a save works: {}", self.state_path, e)
            self._unsaved = state
            return
        if self._unsaved is not None:
            logger.info("[archivist] topic groups: saved {} again", self.state_path)
        self._unsaved = None


# ── What a held message records ─────────────────────────────────────────


def held_message(event, content: dict, *, kind: str, caption: str = "") -> dict:
    """The record the collector keeps of one Matrix message.

    `kind` is `text`, `voice`, `image` or `file`. The body is the words
    without a reply's quoted fallback, so a quote reply "--" is a marker.
    An upload keeps its address, type and name, because it is downloaded
    only when its group is filed. The collector adds `sign` to the first
    message of a group that waits for its window (see the header).

        held_message(event, {"msgtype": "m.text", "body": "> <@marge> hi\\n\\n--"}, kind="text")
        # {"event_id": "$end", "sender": "@marge:simpson", "ts": ..., "kind": "text", "body": "--"}
    """
    record = {
        "event_id": event.event_id, "sender": event.sender,
        "ts": int(getattr(event, "server_timestamp", 0) or 0), "kind": kind,
        "body": strip_reply_fallback(getattr(event, "body", "") or "").strip(),
        "caption": caption,
    }
    if kind in ("image", "file"):
        record.update(url=content.get("url", ""),
                      mime=(content.get("info") or {}).get("mimetype", ""),
                      filename=content.get("filename") or content.get("body") or "upload")
    return record


def replaced_words(content: dict) -> tuple[str, str] | None:
    """`(target event id, new words)` of an edit (`m.replace`), else None.

        replaced_words({"m.new_content": {"body": "green"},
                        "m.relates_to": {"rel_type": "m.replace", "event_id": "$l1"}})
        # ("$l1", "green")
    """
    relates = content.get("m.relates_to") or {}
    if relates.get("rel_type") != "m.replace" or not relates.get("event_id"):
        return None
    new = content.get("m.new_content") or {}
    return relates["event_id"], str(new.get("body") or "").strip()


# ── Helpers ─────────────────────────────────────────────────────────────


@dataclass
class _Held:
    """A held message in the shape `group_messages` reads."""

    event_id: str
    sender: str
    ts: int
    kind: str
    body: str
    duration_ms: int | None = None
    parent: str | None = None

    @classmethod
    def of(cls, m: dict) -> "_Held":
        return cls(m["event_id"], m["sender"], int(m["ts"]), m["kind"], m.get("body", ""))


def _empty_room() -> dict:
    return {"messages": [], "closed": [], "newest_ts": 0, "back_off": {}, "filed": []}


def _waiting(room: dict) -> list[dict]:
    """A room's messages that wait to be filed: the open ones and the closed groups'."""
    return [*room.get("messages", []),
            *(m for group in room.get("closed", []) for m in group["messages"])]


def _too_little(messages: list[dict]) -> bool:
    """A group of only a few words and no photo, voice message, file or link."""
    if any(m["kind"] != "text" for m in messages) or links_of(messages):
        return False
    words = sum(len(m.get("body", "").split()) for m in messages
                if not is_close_marker(m.get("body", "")))
    return words < MIN_WORDS


def _move_aside(path: Path) -> Path:
    """Rename an unreadable state file to `<name>.broken`, or `.broken.<n>`
    when an older one is there, and return the new path. An older broken
    file is never overwritten, because each may hold messages to recover."""
    broken = path.with_name(path.name + ".broken")
    number = 1
    while broken.exists():
        broken = path.with_name(f"{path.name}.broken.{number}")
        number += 1
    path.rename(broken)
    return broken


def _next_wait(wait: dict | None, now_ms: int) -> dict:
    """The next back-off after a failed try: doubled, at most the maximum."""
    minutes = min(BACK_OFF_MAX_MINUTES, (wait or {}).get("minutes", BACK_OFF_MINUTES // 2) * 2)
    minutes = max(minutes, BACK_OFF_MINUTES)
    return {"minutes": minutes, "next_try_ms": now_ms + minutes * MINUTE_MS}
