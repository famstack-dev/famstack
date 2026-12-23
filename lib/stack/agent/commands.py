"""stack.agent.commands: the one table of what the agent may run, and what it is offered.

The host API runs a line of the agent only when a row of this table names its
leading words (`famstack-api.py`, `agent_command`). `stack up agent` writes
the offered rows into the agent's list file, with usage, help and
documentation. The host writes it because the agent's container has no
command files.

    commands_for_agent(stack)
    # [AgentCommand(words=("memory", "find"), usage="stack memory find <words> ...",
    #               reads="audience", module=".../memory/cli/find.py"), ...]

A row has a usage line when the agent is offered it. A row without one is
allowed and not offered:

    the commands that only nanobot's skills name
    the bare stacklet of a whole-stacklet grant
    `ai say` while nothing speaks

How a row reads the memory comes from `stack.agent_audience`, the one
home of that rule. A memory or docs command that rule refuses gets no row.
Then neither the API nor the list names it, whatever `[agent] allow` says.

The admin's `[agent] allow` adds rows after the built-in ones (`judge_allow`).
The API reads them on every request, which makes a grant run at once. The
agent's list names it after the next `stack up agent`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from ..agent_audience import reads_of
from ..plugins import plugin_help, stacklet_commands
from ..profile import speech_is_off
from ..stack import ai_off

__all__ = ["AgentCommand", "BUILT_IN", "commands_for_agent", "judge_allow", "write_command_list"]

SPEECH = ("ai", "say")

# The built-in rows, `(words, usage)`. The offered ones come first, in the
# order the agent has always seen them. There is no `docs show`, because
# Paperless has one account for the stack and would show any person's
# document in any room. A document's text is in its card, which `memory
# card` reads for the room. `core schedule` covers `add` too: the agent's
# reminder tool adds, and the API checks what a reminder runs.
BUILT_IN: tuple[tuple[tuple[str, ...], str], ...] = (
    (("memory", "find"), "stack memory find <words> [--type <type>] [--since YYYY-MM-DD]"),
    (("memory", "card"), "stack memory card <id> [<id> ...]"),
    (("memory", "links"), "stack memory links <id> [--depth 2]"),
    (("memory", "history"), "stack memory history"),
    (("memory", "list"), "stack memory list show|add|create|tick|untick|remove|move|set|reset ..."),
    (("memory", "capture"), 'stack memory capture "<text>"'),
    (SPEECH, 'stack ai say "<text>"'),
    (("core", "schedule"), "stack core schedule list|remove <name>"),
    # Allowed and not offered: only nanobot's own skills name these.
    (("memory", "search"), ""),
    (("memory", "person", "show"), ""),
    (("memory", "topic"), ""),
    (("memory", "lookup"), ""),
    (("memory", "correspondents"), ""),
    (("memory", "write"), ""),
)


@dataclass(frozen=True)
class AgentCommand:
    """One command the agent may run.

    `words` are the leading words the API matches. `usage` is the line the
    agent is offered, "" when it is not. `reads` says how it reads the
    memory (`stack.agent_audience.reads_of`). `module` is its command file,
    "" when the stack has none.
    """

    words: tuple[str, ...]
    usage: str
    reads: str
    module: str


def judge_allow(stack) -> tuple[list[list[str]], list[str]]:
    """`[agent] allow` split into granted word lists and refused entries.

    An entry is granted when its first word is a discovered stacklet with
    commands. Its second word, if any, must be one of them. Further words
    narrow the match, as the API matches leading words. No entry can name a
    framework command (`up`, `destroy`, `config`), because those are not
    stacklet commands.

        judge_allow(stack)   # allow = ["kettle", "up"] -> ([["kettle"]], ["up"])
    """
    commands = stacklet_commands(stack)
    granted, refused = [], []
    for entry in _configured_entries(stack):
        words = entry.split()
        stacklet = commands.get(words[0]) if words else None
        if stacklet and (len(words) == 1 or words[1] in stacklet):
            granted.append(words)
        else:
            refused.append(entry)
    return granted, refused


def commands_for_agent(stack) -> list[AgentCommand]:
    """Every command the agent may run: the built-in rows, then the granted ones.

    Each word list has one row. A memory or docs command that
    `stack.agent_audience` refuses gets none, built-in or granted. Read fresh
    on every call, as the API needs.
    """
    commands = stacklet_commands(stack)
    # The same two rules as `{ai_speech_off}`: speech is off, or no AI.
    silent = ai_off(stack.config) or speech_is_off(stack.config)
    candidates = [(words, "" if silent and words == SPEECH else usage) for words, usage in BUILT_IN]
    candidates += [(words, "" if len(words) == 1 else " ".join(("stack", *words)))
                   for words in _granted_commands(judge_allow(stack)[0], commands)]
    rows: dict[tuple[str, ...], AgentCommand] = {}
    for words, usage in candidates:
        reads = reads_of(list(words))
        if reads is not None and words not in rows:
            rows[words] = AgentCommand(words, usage, reads, _module(commands, words))
    return list(rows.values())


def write_command_list(stack, path: Path) -> None:
    """Write the offered commands to the agent's list file, whole or not at all.

    A JSON list, in the order of `commands_for_agent`, one object for each
    offered row: `{"usage": ..., "help": ..., "doc": ...}`, where `help` is
    the command's `HELP` line and `doc` its docstring ("" when it has none).
    The same stack gives the same bytes, because the agent's prompt cache
    needs a prompt that does not change.
    """
    entries = []
    for row in commands_for_agent(stack):
        if row.usage:
            short, full = plugin_help(row.module) if row.module else (None, None)
            entries.append({"usage": row.usage, "help": short or "", "doc": full or ""})
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written next to it and renamed, because a reader must never see half a
    # list. A plain write keeps the mode the agent's container can read.
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n")
    os.replace(partial, path)


# ── Helpers ──────────────────────────────────────────────────────────────

def _configured_entries(stack) -> list[str]:
    """`[agent] allow` as written. A bare string is a one-entry list."""
    raw = stack.config.get("agent", {}).get("allow", [])
    if isinstance(raw, str):
        raw = [raw]
    return [str(entry) for entry in raw]


def _granted_commands(granted: list[list[str]], commands: dict) -> list[tuple[str, ...]]:
    """The word lists a grant allows: a whole stacklet as itself and as each
    of its commands, a named command as written."""
    found = []
    for words in granted:
        sid = words[0]
        if len(words) == 1:
            found.append((sid,))
            found += [(sid, name) for name in commands[sid]]
        else:
            found.append(tuple(words))
    return found


def _module(commands: dict, words: tuple[str, ...]) -> str:
    return commands.get(words[0], {}).get(words[1], "") if len(words) > 1 else ""
