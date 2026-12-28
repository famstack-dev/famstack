"""Matrix room plugins: typing indicator and editable status notices.

`TypingPlugin` keeps Matrix typing notifications active while a turn runs,
including greetings that run outside the framework's message handler.
`StatusLineNotice` shows a single editable `m.notice` while slow tool rounds
execute.

    plugins = [TypingPlugin(bot),
               StatusLineNotice.for_stacklets(bot, [stacklets], own_status, granted=table_file)]
    plugins = own_plugins(bot, ["status-line"], paths)     # the same, from the bot's places

This module exists because Matrix typing indicators and notice edits depend
on Matrix event payloads rather than the core agent loop.
"""

from __future__ import annotations

from pathlib import Path

from typing_extensions import override

from ..familiar import CommandTable, Plugin, StatusLine, StatusLines

from .bot_settings import TOOL
from .layout import BotPaths
from .matrix_channel import accepted, record_sent

__all__ = ["RoomNotice", "StatusLineNotice", "TypingPlugin", "own_plugins"]


def own_plugins(bot, names: list[str], paths: BotPaths) -> list[Plugin]:
    """Return the Matrix-side plugins: typing indicator and optional status line."""
    plugins: list[Plugin] = [TypingPlugin(bot)]
    if "status-line" in names:
        plugins.append(StatusLineNotice.for_stacklets(
            bot, [paths.stacklets], paths.familiar_root / "status",
            granted=paths.granted_table))
    return plugins


class TypingPlugin(Plugin):
    """Turn the room typing indicator on when a turn starts and off when it ends.

        plugin = TypingPlugin(bot)
        await plugin.agent_start(turn)
    """

    name = "typing"

    def __init__(self, bot):
        self.bot = bot

    @override
    async def agent_start(self, turn) -> None:
        await self.bot._set_typing(turn.room, on=True)

    @override
    async def agent_end(self, result, turn) -> None:
        await self.bot._set_typing(turn.room, on=False)


class StatusLineNotice(Plugin):
    """Post and update one Matrix notice while a slow turn runs commands.

        notice = StatusLineNotice(bot, lines)
        await notice.tool_execution_start(reply, turn)
    """

    name = "status-line"

    def __init__(self, bot, lines: StatusLines):
        self.bot = bot
        self.lines = lines
        self._status: dict[int, tuple[RoomNotice, StatusLine]] = {}

    @classmethod
    def for_stacklets(cls, bot, roots: list[Path], own_status: Path, *,
                      granted: Path) -> StatusLineNotice:
        """Discover command status lines under `roots`, in `own_status` and in the file `granted`."""
        table = CommandTable.discover(roots, own_status, tool=TOOL, granted=granted)
        return cls(bot, StatusLines(table))

    @override
    async def tool_execution_start(self, reply, turn) -> None:
        _, status = self._status_of(turn)
        await status.step(reply.tool_calls)

    @override
    async def moved_to_background(self, line: str, turn) -> bool:
        """Put `line` in the notice's place and leave it there.

        The status line stays closed, because a later round of tools would
        write over it. False when the homeserver refused the line. The
        engine then posts it as a message of its own.
        """
        notice, status = self._status_of(turn)
        status.close()
        return await notice.show(line)

    @override
    async def agent_end(self, result, turn) -> None:
        if of_turn := self._status.pop(id(turn), None):
            of_turn[1].close()

    def _status_of(self, turn) -> tuple[RoomNotice, StatusLine]:
        """The turn's notice and the status line that writes it, made at the first use."""
        if id(turn) not in self._status:
            notice = RoomNotice(self.bot, turn.room, turn.thread)
            self._status[id(turn)] = notice, StatusLine(
                notice.show, self.lines, turn.language, started=turn.started,
                names=turn.list_titles)
        return self._status[id(turn)]


class RoomNotice:
    """One Matrix notice posted once and edited in place on subsequent updates.

        notice = RoomNotice(bot, "!kitchen:simpson", thread=None)
        await notice.show("Looking at the Groceries list...")
    """

    def __init__(self, bot, room_id: str, thread: str | None):
        self.bot, self.room_id, self.thread = bot, room_id, thread
        self.event_id: str | None = None

    async def show(self, line: str) -> bool:
        """Send `line` as a new notice or replace the previous notice in place.

        Returns whether the homeserver took it."""
        content: dict = {"msgtype": "m.notice", "body": line}
        if self.event_id:
            content = {"msgtype": "m.notice", "body": f"* {line}",
                       "m.new_content": {"msgtype": "m.notice", "body": line},
                       "m.relates_to": {"rel_type": "m.replace", "event_id": self.event_id}}
        elif self.thread:
            content["m.relates_to"] = {"rel_type": "m.thread", "event_id": self.thread}
        resp = await self.bot.client.room_send(self.room_id, "m.room.message", content)
        if self.event_id is None:
            self.event_id = getattr(resp, "event_id", None)
            record_sent(self.event_id)
        await self.bot._set_typing(self.room_id, on=True)
        return accepted(resp)
