"""The tools the model called in a turn, read from the conversation the agent keeps.

    tool_calls(bot, "$typed-1760000000000")
    # [{"line": "memory list show groceries", "ok": True}]

The turn's record counts the model's calls and does not name them. The
conversation's file has them in full: its messages, and after each turn an
entry that names the turn's event.

A model writes a command in several ways, and the agent runs them all. The
agent's own `Tools.line` gives the command here too, because a second reading
of these forms would differ from what ran.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from stacklets.agent.familiar.sessions import read_file
from stacklets.agent.familiar.toolbox import Tools

from .matrix_bot import Bot

__all__ = ["tool_calls"]

# The type of the entry that ends a turn in a conversation's file.
TURN = "famstack.turn"


def tool_calls(bot: Bot, event: str) -> list[dict]:
    """Each call of the turn that `event` started, as its `line` and whether it was `ok`.

    The line of the `stack` tool is the command. A call of several commands
    has an entry for each, all `ok` or none. The line of another tool is its
    name and its fields: `change_list action=tick list=groceries`. A `stack`
    call that makes no command reads like that too.
    """
    # The model's turn is always the last answerer. It holds the tools the model was offered.
    tools = bot.bot.agent.answerers.answerers[-1].tools
    messages = _messages(bot.bot.records, event)
    failed = {m["toolCallId"] for m in messages if m["role"] == "toolResult" and m["isError"]}
    return [{"line": line, "ok": part["id"] not in failed}
            for message in messages if message["role"] == "assistant"
            for part in message["content"] if part["type"] == "toolCall"
            for line in _lines(tools, part["name"], part["arguments"])]


def _messages(records: Path, event: str) -> list[dict]:
    """The messages between the turn's entry and the one of the turn before it."""
    for path in (records / "conversations").glob("*.jsonl"):
        messages: list[dict] = []
        for entry in read_file(path)[1]:
            if entry["type"] == "message":
                messages.append(entry["message"])
            elif entry.get("customType") == TURN:
                if entry["data"]["event"] == event:
                    return messages
                messages = []
    return []


# ── A call as lines ───────────────────────────────────────────────────────

def _lines(tools: Tools, name: str, arguments) -> list[str]:
    """The lines of a call. One without any words is an empty line, because it was still a call."""
    fields = arguments if isinstance(arguments, dict) else {"arguments": arguments}
    command = None
    if fields is arguments and (name == tools.tool or name.startswith(f"{tools.tool} ")):
        command = tools.line(name, fields)
    if command is None:
        return [shlex.join([name, *(f"{field}={value}" for field, value in fields.items())])]
    # The agent drops a leading "stack" when it runs a line.
    lines = [line.strip().removeprefix(f"{tools.tool} ") for line in command.splitlines()]
    return [line for line in lines if line] or [""]
