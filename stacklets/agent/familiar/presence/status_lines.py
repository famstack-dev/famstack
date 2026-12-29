"""One plain line for the room while a long turn works.

A turn with tools takes several seconds on a local model. Most are done
in three to six, and a line that arrives a second before the answer is
noise. For that reason, the line shows only when the turn is slow.

A turn is slow when it has no answer after `SHOW_AFTER` seconds. It is also slow
after a third round of tools, when the agent makes its fourth model call.
The line says what the agent does right now, in the asker's language.
It is edited in place as the agent moves on.

The line comes with the command, from the command table
(`familiar.toolbox.commands`). familiar keeps the lines for the commands it
knows in `status/`. `agent.toml` holds the lines for its own tools, and
`<stacklet>.toml` the lines for a stacklet's commands. A stacklet may say in
its `cli/status.toml` what the room reads while one of its commands runs.
That way, a contributed command brings its own lines. A small model writing the line
instead read oddly on the test machine ("The chef is cooking in the kitchen...", the
question repeated back).

    lines = StatusLines.discover([stacklets_dir], familiar_dir / "status", tool="stack")
    status = StatusLine(room_notice, lines, language="de", started=turn.started)
    await status.step(reply.tool_calls)    # each round of tools
    status.close()                         # the answer is there
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from ..toolbox import ANY, CommandTable

# Seconds without an answer before the room is told what is going on.
SHOW_AFTER = 7.0
# The round of tools from which a turn counts as long: the fourth model call follows.
SHOW_FROM_ROUND = 3
__all__ = ["ANY", "SHOW_AFTER", "SHOW_FROM_ROUND", "Show", "StatusLine", "StatusLines"]

Show = Callable[[str], Awaitable[object]]


class StatusLines:
    """What the room reads while a command runs: the command table's status lines.

        lines = StatusLines.discover([stacklets_dir], familiar_dir / "status", tool="stack")
        lines.line("stack", {"command": "memory find Zeichnung"}, "en")   # "Looking for “Zeichnung”…"
    """

    def __init__(self, table: CommandTable):
        self.table = table

    @classmethod
    def discover(cls, roots: list[Path], own: Path, *, tool: str) -> StatusLines:
        """The lines of familiar's own commands in `own` and of each stacklet's
        `cli/status.toml` under `roots` (`CommandTable.discover`). `tool` is
        the name of the command tool."""
        return cls(CommandTable.discover(roots, own, tool=tool))

    def line(self, name: str, arguments: dict | None, language: str,
             names: dict[str, str] | None = None) -> str:
        """A tool call as the room reads it, in `language`, English without one.

        `names` turns a list's slug into the family's title
        ("groceries" -> "Shopping").
        """
        return self.table.parse(_first_line(arguments or {}, name, self.table),
                                names).status_line(language)

    def general(self) -> set[str]:
        """The line of no command in every language ("One moment", and the German "Einen Moment")."""
        return {text for text in self.table.entries.get(ANY, {}).values() if isinstance(text, str)}


class StatusLine:
    """One turn's line: shown once the turn is slow, then kept current.

    `show(text)` posts the line the first time and edits it after that.
    The caller owns the room. Showing never holds up the turn.

        status = StatusLine(room_notice, lines, language="en", started=time.monotonic(),
                            names={"groceries": "Shopping"})
        await status.step(reply.tool_calls)   # stack memory list show groceries
        # 7 s and no answer: the room reads "Checking the groceries list…"
        status.close()                        # the answer is there; no more edits
    """

    def __init__(self, show: Show, lines: StatusLines, language: str, *, started: float,
                 names: dict[str, str] | None = None,
                 show_after: float = SHOW_AFTER, from_round: int = SHOW_FROM_ROUND):
        self._show, self._lines, self.language, self._names = show, lines, language, names
        self._due = started + show_after
        self._from_round = from_round
        self.rounds = 0
        self.text = ""
        self.shown = ""
        self._timer: asyncio.Task | None = None
        self._closed = False

    async def step(self, tool_calls) -> None:
        """A round of tools is about to run. The line names its last call."""
        if self._closed or not tool_calls:
            return
        self.rounds += 1
        call = tool_calls[-1]
        self.text = self._lines.line(call.name, call.arguments, self.language, self._names)
        if self.shown or self.rounds >= self._from_round or time.monotonic() >= self._due:
            await self._update()
        elif self._timer is None:
            self._timer = asyncio.create_task(self._when_due())

    def close(self) -> None:
        """The answer is there: nothing more is shown."""
        self._closed = True
        if self._timer and not self._timer.done():
            self._timer.cancel()

    async def _when_due(self) -> None:
        await asyncio.sleep(max(0.0, self._due - time.monotonic()))
        await self._update()

    async def _update(self) -> None:
        if self._closed or not self.text or self.text == self.shown:
            return
        self.shown = self.text
        try:
            await self._show(self.text)
        except Exception:  # a status line is a courtesy, and it never fails a turn
            pass


def _first_line(arguments: dict, name: str, table: CommandTable) -> str:
    """The first command line a call carries, its named fields read as words."""
    command = str(arguments.get("command", "")) or " ".join(
        f"{k} {v}" for k, v in arguments.items())
    first = (command.strip().splitlines() or [""])[0]
    if name.startswith(f"{table.tool} "):  # the line split between the tool's name and its argument
        first = table.command_line(name, first)
    return first
