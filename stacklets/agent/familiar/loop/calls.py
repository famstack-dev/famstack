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

The rule for command lines that the model writes as its answer is in
`familiar.loop.written_commands`.
"""

from __future__ import annotations

import asyncio
import logging

from ..kernel import Turn
from ..model import Reply
from ..toolbox import RESULT_CHARS, Result, Tools
from .printed_links import with_printed_links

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
        # What each command that worked printed, whole and without its command line.
        self._printed: list[str] = []

    async def run(self, reply: Reply, turn: Turn) -> list[Result]:
        """The result of each call of the reply, in call order."""
        results = await self._run(reply, turn)
        for ran in results:
            parts = [part for _, part in ran.parts] or [ran]
            self._printed += [part.text for part in parts if not part.error]
        return results

    def with_printed_links(self, answer: str) -> str:
        """The answer with its mistyped links as this turn's commands printed them."""
        return with_printed_links(answer, self._printed)

    async def _run(self, reply: Reply, turn: Turn) -> list[Result]:
        if reply.cut_off:
            return [Result(TRUNCATED, error=True) for _ in reply.tool_calls]
        if any(self._tools.changes(c.name, c.arguments) for c in reply.tool_calls):
            return [await self._call(c.name, c.arguments, turn) for c in reply.tool_calls]
        return list(await asyncio.gather(*(self._call(c.name, c.arguments, turn)
                                           for c in reply.tool_calls)))

    async def _call(self, name: str, arguments: dict | None, turn: Turn) -> Result:
        """The call's result. Of a call with several lines, only the new lines run."""
        if refused := self._tools.replaced(name, arguments, turn):
            return refused
        command = self._tools.line(name, arguments or {}) or ""
        lines = [line.strip() for line in command.splitlines() if line.strip()]
        repeated = [line for line in lines if self._words(line) in self._worked]
        if not repeated:
            return self._remember(await self._tools.call(name, arguments, turn))
        _log.info("the call repeats a change that worked in this turn, not run again: %r", repeated)
        told = "\n\n".join(_RAN_ALREADY.format(line=line, result=self._worked[self._words(line)])
                           for line in repeated)
        new = [line for line in lines if line not in repeated]
        if not new:
            return Result(told)
        ran = self._remember(await self._tools.call(self._tools.tool, {"command": "\n".join(new)}, turn))
        return Result(f"{told}\n\n{ran.text}", ran.error, ran.parts)

    def _remember(self, ran: Result) -> Result:
        """Keep each known change of the call that worked. A command that declined
        (`Result.noop`) changed nothing."""
        for line, part in ran.parts:
            if self._tools.table.parse(line).known_change and not (part.error or part.noop):
                self._worked[self._words(line)] = part.text[:RESULT_CHARS]
        return ran

    def _words(self, line: str) -> tuple[str, ...]:
        return tuple(self._tools.table.words_of(line))
