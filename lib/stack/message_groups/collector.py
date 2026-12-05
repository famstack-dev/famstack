"""collector: what a person sends in one go, held in a state file until it is filed as one group.

    collector = GroupCollector(state_path, file_group=file_group,
                               window_minutes=30, enabled=room_groups)   # async: room_id -> bool
    held = held_message(event, content, kind="text")              # stack.matrix.messages
    await collector.add(room_id, held)                             # a line, a photo, "--"
    await collector.edit(room_id, "$line", "the new words", sender="@marge:simpson")
    await collector.run(now_ms)                                    # the minute loop's step

What is it?
    A room that files what a person sends in one go as one entry does not
    file each message on its own. The collector keeps the messages of each
    person in a state file (`store`), in the order the caller hands them
    over. A group closes when its person sends "--" (`is_close_marker`),
    or when the window has passed since the person's last message. A
    closed group is handed to `file_group` as one list, with `ended_by`,
    the id of the message that ended it: the "--", else the group's last
    message. `file_group` files the list as one entry. With a window of 0, each message closes its own group at
    once. A room then files each message through the same path.

How is a group made?
    `group_messages` (`grouping`) makes the groups, one per person per go.
    A held message has no parent, because a quote reply to a person's
    message is an ordinary message of its sender here. Replies to the
    bot's own threads and notices never reach the collector.

    Marge, 30 minute window:
        10:00 photo, 10:01 photo, 10:02 "blue squares", 10:03 "yellow border"
        10:04 "--"         -> one group of four messages, closed at 10:04
        (no "--")          -> closed at 10:33, by the minute loop

Why does the window run on event times?
    After an outage, the caller hands over a backlog of messages sent
    hours ago. The window must measure the pauses between them, not the
    time they arrive. `add` closes groups at the room's newest event time.
    The minute loop leaves a room alone while the caller still reads it
    (`behind`), because its backlog is not read yet. Only a room that is
    caught up is closed by the clock.

What does a held message carry?
    The record `stack.matrix.messages.held_message` makes, and `sign`: the
    id of the reaction that `sign_first` set on the group's first message.
    It is kept in the state file, so that a restart can still remove it
    (`lift_sign`, in `_settle`, when the group is done).

What does the state guard?
    - An add is idempotent by event id. It is saved before `add` returns,
      because the caller may stop right after it.
    - A save that fails (a full disk) keeps the state in memory, and the
      next add and every minute-loop pass try the save again. A restart
      while the save still fails loses what was held since the last save
      that worked.
    - A closed group is kept in the state as one group (`closed`) until it
      is filed, also while its filing fails. A later message of the same
      person starts a new group, because a group is one go of one person.
    - A group leaves the state only after `file_group` returned True. A
      stop between the write and the notice files it again. The filing
      then finds the card on file (its first event id) and writes nothing.
    - The ids of filed messages are kept for a while (`FILED_KEPT`),
      because a replay of a filed message must not come back as a group.
    - A failed filing waits (`rules.BACK_OFF_MINUTES`, doubled up to
      `rules.BACK_OFF_MAX_MINUTES`) before the next try.
    - A room the bot has left is not tried, and its groups stay in the
      state. They file once the bot is back in the room.
    - Only the sender of a message can edit its words in the state.
    - A state file that cannot be read is moved aside (`store`).

What does it not do?
    It does not decide which messages are held: the caller hands over only
    what its route lets through. A link joins the group like a line. It
    does not file: `file_group` does. A group of fewer than `MIN_WORDS`
    words (`rules`) and no photo, voice message, file or link is let go
    without filing ("ok", "👍"), unless its person ended it with "--",
    which means keep this: then any words are filed, and "--" alone files
    nothing.

With grouping turned off for a room (`enabled`), `run` files every group
that is still open. It ignores the window, because no new message can
close the group.

Debt: one lock covers the whole collector, and the minute loop holds it
while it files the groups of every room. A message that the caller hands
over meanwhile waits for the lock. When it waits longer than the bot's
handler timeout (1800 s), the message is lost. Trigger: filings that
hold the lock that long, or many busy rooms.

Debt: `enabled` is asked inside that lock, each minute for every room
that has a waiting message, and a room's option is read from the server.
Trigger: a slow server delays the caller.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path
from typing import Awaitable, Callable, Iterable

from loguru import logger

from .grouping import MessageGroup, group_messages, is_close_marker
from .held import HeldMessage
from .rules import MINUTE_MS, next_wait, too_little, waiting
from .store import empty_room, read_state, save_state

__all__ = ["GroupCollector"]

# How many filed event ids each room remembers, so a replay of a filed
# message is not held again. A sync replays recent events only.
FILED_KEPT = 500

# The minute loop's pause, in seconds.
LOOP_S = 60

# Called with the room, a closed group's messages, oldest first, and
# `ended_by`: the "--" marker, else the group's last message. It is the last
# id of the closed group's `ids`, which the marker is in and the messages are not.
# Returns whether the group is done: filed, on file already, or nothing to file.
FileGroup = Callable[[str, list[HeldMessage], str], Awaitable[bool]]

# Called with the room and the record of a message that starts a group
# that waits for its window. Returns the id of the sign it set on the
# message, or None.
SignFirst = Callable[[str, HeldMessage], Awaitable["str | None"]]

# Called with the room and the sign's id when a group is let go without
# filing, so the sign does not stay on a message nothing will come of.
LiftSign = Callable[[str, "str | None"], Awaitable[None]]

# Whether a room groups its messages, asked with the room's id.
Enabled = Callable[[str], Awaitable[bool]]


async def _always(_room_id: str) -> bool:
    return True


class GroupCollector:
    """Holds a room's open messages and files each group once it closes.

        collector = GroupCollector(Path("session/groups.json"),
                                   file_group=file_group, window_minutes=30)
        await collector.add("!quilt:simpson", HeldMessage("$l1", "@marge:simpson", 1700000000000,
                                                          "text", "Lisa wants blue squares"))
        collector.holds("!quilt:simpson", "$l1")   # True, until the group is filed
    """

    def __init__(self, state_path: Path, *, file_group: FileGroup, window_minutes: int,
                 enabled: Enabled = _always, behind: Callable[[], Iterable[str]] = lambda: (),
                 present: Callable[[str], bool] = lambda _room_id: True,
                 sign_first: SignFirst | None = None, lift_sign: LiftSign | None = None):
        """`file_group(room_id, messages, ended_by)` files one closed group and returns
        whether it is done (filed, on file already, or nothing to file).
        `enabled(room_id)` says whether the room groups its messages; asked
        for a room only while it has a waiting message, because the answer
        may come from the server. A room that is not on
        files what waits at the next step.
        `behind()` names the rooms the caller has not caught up on yet.
        `present(room_id)` says whether the bot is still in the room.
        `sign_first(room_id, message)` shows that a group is being collected: it
        runs for the first message of each group that waits for its window,
        and its answer is kept on the message as `sign` until the group is
        filed (`file_group` reads it there). `lift_sign(room_id, sign)` removes
        the sign of a group that is let go without filing."""
        self.state_path = Path(state_path)
        self._enabled = enabled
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
        return any(m.event_id == event_id for m in waiting(room))

    def has_waiting(self, room_id: str) -> bool:
        """Whether `room_id` has a message that waits to be filed.

        The caller hands such a room its "--" also after grouping is turned
        off. The marker belongs to the waiting group."""
        return bool(waiting(self._state().get(room_id) or {}))

    async def add(self, room_id: str, message: HeldMessage) -> None:
        """Hold one message, then file the groups it closed.

        A message already held or already filed is ignored. The state is
        saved before the groups are filed, because a stop during the
        filing must lose nothing. `message` is what `stack.matrix.messages.held_message`
        returns."""
        async with self._lock:
            state = self._state()
            room = state.setdefault(room_id, empty_room())
            known = ({m.event_id for m in room["messages"]} | set(room["filed"])
                     | {i for group in room["closed"] for i in group["ids"]})
            if message.event_id in known:
                return
            room["messages"].append(message)
            room["newest_ts"] = max(room.get("newest_ts", 0), message.ts)
            self._save(state)
            enabled = await self._enabled(room_id)
            if await self._starts_waiting_group(room, message, enabled):
                signed = replace(message, sign=await self._sign_first(room_id, message))
                room["messages"][room["messages"].index(message)] = signed
                self._save(state)
            await self._close(state, room_id, now_ms=room["newest_ts"], enabled=enabled)

    async def _starts_waiting_group(self, room: dict, message: HeldMessage, enabled: bool) -> bool:
        """Whether `message` is the first of a group that waits for its window.

        Not when there is no window (each message closes its own group at
        once), not for a close marker, and not for a message that joins a
        group that is open already."""
        if not (self._sign_first and enabled and self._window_ms):
            return False
        if is_close_marker(message.body):
            return False
        for group in group_messages(room["messages"], window_s=self._window_ms / 1000):
            if message.event_id in group.event_ids:
                return group.event_ids[0] == message.event_id
        return False

    async def edit(self, room_id: str, event_id: str, body: str, *, sender: str) -> bool:
        """Replace the words of a waiting message. True when it was replaced.

        An edit never adds a message: the edit of a filed or unknown message
        changes nothing. Only the message's own sender can change its words,
        because the note is that person's: an edit from anyone else changes
        nothing."""
        async with self._lock:
            state = self._state()
            for held in _lists_of(state.get(room_id) or {}):
                for i, message in enumerate(held):
                    if message.event_id == event_id and message.sender == sender:
                        held[i] = replace(message, body=body)
                        self._save(state)
                        return True
            return False

    async def run(self, now_ms: int, *, behind: Iterable[str] = ()) -> None:
        """File every group that is closed at `now_ms`.

        A room in `behind` waits for the caller, because its newest messages
        are not handed over yet. A room the bot is not in waits too, because
        no filing can work there. It gets no try and no back-off. Its groups
        stay in the state and file once the bot is back. With grouping
        off, every open group is filed, closed or not."""
        async with self._lock:
            state = self._state()
            skip = set(behind)
            for room_id in [r for r in state if r not in skip and self._present(r)]:
                enabled = await self._enabled(room_id) if state[room_id]["messages"] else True
                await self._close(state, room_id, now_ms=now_ms, enabled=enabled)
            if self._unsaved is not None:
                self._save(state)

    async def loop(self, *, pause_s: float = LOOP_S) -> None:
        """Run once a minute on the clock, for the rooms the caller caught up on.

        A failed step (a full disk, a filing that raised) is logged and the
        loop goes on, because a loop that stopped would file no group again."""
        while True:
            await asyncio.sleep(pause_s)
            try:
                await self.run(int(time.time() * 1000), behind=self._behind())
            except Exception as e:
                logger.exception("message groups: the minute step failed: {}", e)

    # ── Closing groups ──────────────────────────────────────────────────

    async def _close(self, state: dict, room_id: str, *, now_ms: int, enabled: bool) -> None:
        """Set the room's closed groups aside, then file them, oldest first.
        A room that is not `enabled` closes every open group."""
        room = state[room_id]
        self._set_aside(room, now_ms, enabled)
        self._save(state)
        waiting = []
        for group in room["closed"]:
            if not await self._settle(room, room_id, group, now_ms):
                waiting.append(group)
        room["closed"] = waiting
        if not waiting:
            room["back_off"] = {}
        self._save(state)

    def _set_aside(self, room: dict, now_ms: int, enabled: bool) -> None:
        """Move each group that closed from the open messages to `closed`.

        A closed group stays one group until it is filed, because it is one
        go of one person: a later message of the same person starts a new
        group, also while the filing of the closed one fails. A marker is
        kept with its group's ids, so a replay of it closes nothing again.
        A marker that closed nothing goes."""
        groups = group_messages(room["messages"], window_s=self._window_ms / 1000)
        still_open: list[str] = []
        for group in groups:
            if not self._is_closed(group, now_ms, enabled):
                still_open.extend(group.event_ids)
                continue
            ids = list(group.event_ids)
            if group.ended_by not in ids:
                ids.append(group.ended_by)
            room["closed"].append({
                "ids": ids,
                "messages": [m for m in room["messages"] if m.event_id in group.event_ids],
            })
        room["messages"] = [m for m in room["messages"] if m.event_id in still_open]

    @staticmethod
    def _is_closed(group: MessageGroup, now_ms: int, enabled: bool) -> bool:
        closed_by_marker = group.ended_by not in group.event_ids
        return not enabled or closed_by_marker or group.closes_at_ms <= now_ms

    async def _settle(self, room: dict, room_id: str, group: dict, now_ms: int) -> bool:
        """File one closed group; True when it may leave the state.

        The sign of the group's first message is lifted here, in the one
        place where a group is done: filed, a links-only group, or too
        little to file. A failed filing keeps the sign for the retry."""
        messages = group["messages"]
        first = messages[0].event_id
        wait = room["back_off"].get(first)
        if wait and now_ms < wait["next_try_ms"]:
            return False
        kept = bool(set(group["ids"]) - {m.event_id for m in messages})  # the "--" is in ids only
        if not too_little(messages, kept=kept):
            try:
                done = await self._file_group(room_id, messages, group["ids"][-1])
            except Exception as e:
                logger.warning("message groups: filing {} failed: {}", first, e)
                done = False
            if not done:
                room["back_off"][first] = next_wait(wait, now_ms)
                return False
        if self._lift_sign:
            await self._lift_sign(room_id, messages[0].sign)
        room["back_off"].pop(first, None)
        room["filed"] = (room["filed"] + group["ids"])[-FILED_KEPT:]
        return True

    # ── The state file ──────────────────────────────────────────────────

    def _state(self) -> dict:
        """The state of every room: the one a failed save kept in memory, else
        the file's (`store.read_state`)."""
        if self._unsaved is not None:
            return self._unsaved
        return read_state(self.state_path)

    def _save(self, state: dict) -> None:
        """Write `state`; on failure keep it in memory (`_state` reads it there)."""
        try:
            save_state(self.state_path, state)
        except OSError as e:
            if self._unsaved is None:  # once per run of failures, not every minute
                logger.error("message groups: could not save {}, holding the "
                             "messages in memory until a save works: {}", self.state_path, e)
            self._unsaved = state
            return
        if self._unsaved is not None:
            logger.info("message groups: saved {} again", self.state_path)
        self._unsaved = None


# ── Helpers ─────────────────────────────────────────────────────────────


def _lists_of(room: dict) -> list[list[HeldMessage]]:
    """The lists that hold a room's waiting messages: the open ones, then each closed group's.

    An edit replaces a message in its own list, because a held message is frozen."""
    return [room.get("messages", []), *(group["messages"] for group in room.get("closed", []))]
