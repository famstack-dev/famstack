"""A reply that is only command lines, as the call the model meant.

Some replies have no tool calls, and their text is only command lines.
Such text is the call the model meant (`Tools.written`). It runs as a call
to `stack`. The conversation keeps it as that call, never as answer text.
Kept as text, the model read its own command line as an answer. Then it
wrote it again in every later turn of the room.

A line can echo one already run, in this turn or as the conversation's
last change before it. Such a line does not run again and is not posted,
because a "Thanks!" would make the change again.

    reply.text                           # "stack memory capture 'Bart likes donuts'"
    as_meant(reply, tools, talk).tool_calls[0].arguments
    # {"command": "stack memory capture 'Bart likes donuts'"}
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import replace

from ..model import Reply, ToolCall
from ..sessions import Conversation
from ..toolbox import Tools

__all__ = ["as_meant"]

# The log lines keep the loop's name, which the operators know.
_log = logging.getLogger("agent.loop")


def as_meant(reply: Reply, tools: Tools, conversation: Conversation) -> Reply:
    """The reply as the call it meant.

    Text that is only command lines becomes one call to `stack` with those
    lines. It is recorded as the model would have sent it. Lines that echo
    what already ran are left out. A reply of echoes only is an empty
    answer. Any other reply stays as it is. A reply cut off by the output
    limit stays an answer, because its last line may be cut."""
    written = None if reply.tool_calls or reply.cut_off else tools.written(reply.text)
    if written is None:
        return reply
    echoed = _ran_before(conversation, tools)
    command = "\n".join(ln for ln in written.splitlines() if tuple(tools.table.words_of(ln)) not in echoed)
    if not command:
        _log.info("the reply echoed lines that ran already, not run again: %r", written)
        return replace(reply, text="", message={"role": "assistant", "content": ""})
    _log.info("the reply was a command line, run as a call: %r", command)
    arguments = {"command": command}
    call = ToolCall(id=f"call_{uuid.uuid4().hex[:12]}", name=tools.tool,
                    raw_arguments=json.dumps(arguments, ensure_ascii=False), arguments=arguments)
    message = {"role": "assistant", "content": "", "tool_calls": [
        {"id": call.id, "type": "function",
         "function": {"name": call.name, "arguments": call.raw_arguments}}]}
    return replace(reply, text="", tool_calls=(call,), message=message)


def _ran_before(conversation: Conversation, tools: Tools) -> set[tuple[str, ...]]:
    """The lines a written command would echo, as words: every line called since
    the person's last message, and the last change called before it."""
    echoed: set[tuple[str, ...]] = set()
    in_turn = True
    for message in reversed(conversation.messages):
        if conversation.begins_turn(message):
            in_turn = False
        for line in reversed(_called(message, tools)):
            if in_turn:
                echoed.add(tuple(tools.table.words_of(line)))
            elif tools.changes(tools.tool, {"command": line}):
                return echoed | {tuple(tools.table.words_of(line))}
    return echoed


def _called(message: dict, tools: Tools) -> list[str]:
    """The command lines an assistant message's calls ran, in order."""
    lines = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            continue
        line = tools.line(function.get("name", ""), arguments) if isinstance(arguments, dict) \
            else None
        lines += [ln.strip() for ln in (line or "").splitlines() if ln.strip()]
    return lines
