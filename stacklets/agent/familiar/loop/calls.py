"""Runs the tool calls of a turn's replies.

Calls that only read run at the same time. One call that changes something
makes all calls of its reply run in order. The calls of a reply that was
cut off do not run, because their arguments can be cut too.

A change that worked runs once in a turn. A model sometimes sends a change,
reads its success and sends the same call again. Qwen3.6-35B-A3B did this
with a reminder, and the person was reminded twice. The second call does
not run. The model reads that the change ran already, with the first result.

    calls = Calls(tools)             # one for each turn
    await calls.run(reply, turn)     # [Result("Added remind-homer-8753b8 ...")]
    await calls.run(reply, turn)     # [Result("Not run again: ...")]

Two changes are the same when their command lines have the same words
(`Tools.line`). A reminder at another time or for another person thus runs.
A change that failed can be tried again. A read always runs, because
its answer can differ after a change. A command that the table does not
know always runs too, because it can be a read (`Command.known_change`).

A command that a typed tool took over runs nothing here (`Tools.replaced`).
The model reads which tool to call. The refusal is a failed change, which
the call of that tool repairs.

A read that has to wait for a typed tool runs nothing either
(`Tools.kept_back`). A question about reminders thus reads the reminders
before the family memory. Once a call of that tool worked in the turn, the
read runs.

The rule for command lines that the model writes as its answer is in
`familiar.loop.written_commands`.
"""

from __future__ import annotations

import asyncio
import logging

from ..kernel import Turn
from ..model import Reply
from ..toolbox import RESULT_CHARS, Result, Tools

__all__ = ["TRUNCATED", "Calls"]

_log = logging.getLogger("agent.loop")

TRUNCATED = ("Error: your reply was cut off by the output limit, so this call was "
             "not run. Send it again, shorter.")

# What the model reads in place of a second run, before the first result.
_RAN_ALREADY = "Not run again: `{line}` already worked in this turn. Its result was:\n{result}"


class Calls:
    """Runs one turn's calls, and leaves out each change that worked before in it.

        results = await Calls(tools).run(reply, turn)     # one for each call, in order

    A call that is left out has no `Result.parts`, because nothing ran. The
    turn's record then keeps the change once.
    """

    # shortcut: a change that another one undid (tick, untick, tick) does not run
    # again. Compare with the changes in between when a model does this on request.

    def __init__(self, tools: Tools):
        self._tools = tools
        # The changes that worked, by their words, with what each returned.
        self._worked: dict[tuple[str, ...], str] = {}
        # The names of the typed tools of which a call worked.
        self._tools_worked: set[str] = set()

    async def run(self, reply: Reply, turn: Turn) -> list[Result]:
        """The result of each call of the reply, in call order."""
        if reply.cut_off:
            return [Result(TRUNCATED, error=True) for _ in reply.tool_calls]
        turn.calls[:] = reply.tool_calls
        if any(self._tools.changes(c.name, c.arguments) for c in reply.tool_calls):
            return [await self._call(c.name, c.arguments, turn) for c in reply.tool_calls]
        return list(await asyncio.gather(*(self._call(c.name, c.arguments, turn)
                                           for c in reply.tool_calls)))

    async def _call(self, name: str, arguments: dict | None, turn: Turn) -> Result:
        """The call's result. Of a call with several lines, only the new lines run."""
        if refused := self._tools.replaced(name, arguments, turn):
            return refused
        if waits := self._tools.kept_back(name, arguments, turn, self._tools_worked):
            _log.info("the read waits for another tool, not run: %s", waits.text)
            return waits
        command = self._tools.line(name, arguments or {}) or ""
        lines = [line.strip() for line in command.splitlines() if line.strip()]
        repeated = [line for line in lines if self._words(line) in self._worked]
        if not repeated:
            ran = self._remember(await self._tools.call(name, arguments, turn), turn)
            if name in self._tools.typed and not ran.error:
                self._tools_worked.add(name)
            return ran
        _log.info("the call repeats a change that worked in this turn, not run again: %r", repeated)
        told = "\n\n".join(_RAN_ALREADY.format(line=line, result=self._worked[self._words(line)])
                           for line in repeated)
        new = [line for line in lines if line not in repeated]
        if not new:
            return Result(told)
        ran = self._remember(
            await self._tools.call(self._tools.tool, {"command": "\n".join(new)}, turn), turn)
        return Result(f"{told}\n\n{ran.text}", ran.error, ran.parts)

    def _remember(self, ran: Result, turn: Turn) -> Result:
        """Keep what each line that worked printed, for the reply's next call too,
        and each known change. A command that declined (`Result.noop`) changed nothing."""
        for line, part in ran.parts:
            if not part.error:
                turn.printed.append(part.text)
            if self._tools.table.parse(line).known_change and not (part.error or part.noop):
                self._worked[self._words(line)] = part.text[:RESULT_CHARS]
        return ran

    def _words(self, line: str) -> tuple[str, ...]:
        return tuple(self._tools.table.words_of(line))
