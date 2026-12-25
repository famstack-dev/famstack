"""stack.agent.commands: the one table of what the agent may run, and what it is offered.

The host API runs a line of the agent only when a row of this table names its
leading words (`famstack-api.py`, `agent_command`). `stack up agent` writes
the offered rows into the agent's list file, with usage and help. A built-in
row brings a worked example. An added row brings its documentation. The host
writes the file because the agent's container has no command files.

    commands_for_agent(stack)
    # [AgentCommand(words=("memory", "find"), usage="stack memory find <words> ...",
    #               example='"When was ...?" -> ["memory","find",...]',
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
from ..profile import speech_is_silent

__all__ = ["AgentCommand", "BUILT_IN", "commands_for_agent", "judge_allow", "write_command_list"]

SPEECH = ("ai", "say")

# The built-in rows, `(words, usage, example)`. The offered ones come first, in
# the order the agent has always seen them. There is no `docs show`, because
# Paperless has one account for the stack and would show any person's
# document in any room. A document's text is in its card, which `memory
# card` reads for the room. `core schedule` covers `add` too: the agent's
# reminder tool adds, and the API checks what a reminder runs.
#
# An example is prompt text: what a person writes, and the calls that answer
# it. It is in English, because the prompt serves every language. It shows an
# item of several words as one entry, which models otherwise split. Never
# take an example from a case that measures the agent, because the measurement
# would then only show that the model copies.
#
# Keep the examples short. The shared prompt is filled to the end of a cache
# block of 4,096 tokens (`familiar.cache.calibration`). It has to stay under
# one block, because every call otherwise carries two.
BUILT_IN: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("memory", "find"), "stack memory find <words> [--type <type>] [--since YYYY-MM-DD]",
     '"When was the boiler last serviced?" -> ["memory","find","boiler service"]'),
    (("memory", "card"), "stack memory card <id> [<id> ...]",
     '"Open both manuals" -> ["memory","card","<id>","<id>"]'),
    (("memory", "links"), "stack memory links <id> [--depth 2]",
     '"What else belongs to the allotment?" -> ["memory","links","<its id>"]'),
    (("memory", "history"), "stack memory history",
     '"What changed last week?" -> ["memory","history","--since","last week"]'),
    # One line for each verb in daily use, because the usage only names the verbs.
    (("memory", "list"), "stack memory list show|add|create|tick|untick|remove|move|set|reset ...",
     '"Cotton pads and the mint dental floss from the drugstore" -> '
     '["memory","list","add","drugstore","cotton pads","mint dental floss"]\n'
     '"I got the peanut butter and the paper towels" -> '
     '["memory","list","tick","groceries","peanut butter","paper towels"]\n'
     '"No potatoes after all" -> ["memory","list","remove","groceries","potatoes"]\n'
     '"The mountain cheese I buy at the farm" -> '
     '["memory","list","move","groceries","mountain cheese","--to","farm"]\n'
     '"Vet with the cat on 7 November 2026 at 11am" -> '
     '["memory","list","add","calendar","11:00 Vet with the cat","--due","2026-11-07"]\n'
     '"Are we doing anything at the weekend?" -> '
     '["memory","list","show","calendar","--days","7"]'),
    (("memory", "capture"), 'stack memory capture "<text>"',
     '"Keep in mind that the ladder is in the shed" -> '
     '["memory","capture","The ladder is in the shed"]'),
    # The agent's own `aloud`, because its engine refuses a call to `ai say`
    # and names `aloud` instead.
    (SPEECH, 'stack ai say "<text>"',
     '"Read that out to me" -> ["aloud"], then the answer'),
    (("core", "schedule"), "stack core schedule list|remove <name>",
     'Marge: "Which reminders do I have?" -> ["core","schedule","list","--for","marge"]'),
    # Allowed and not offered: only nanobot's own skills name these.
    (("memory", "search"), "", ""),
    (("memory", "person", "show"), "", ""),
    (("memory", "topic"), "", ""),
    (("memory", "lookup"), "", ""),
    (("memory", "correspondents"), "", ""),
    (("memory", "write"), "", ""),
)


@dataclass(frozen=True)
class AgentCommand:
    """One command the agent may run.

    `words` are the leading words the API matches. `usage` is the line the
    agent is offered, "" when it is not. `example` shows its use in the
    agent's prompt, "" for a row the admin added. `reads` says how it reads
    the memory (`stack.agent_audience.reads_of`). `module` is its command
    file, "" when the stack has none.
    """

    words: tuple[str, ...]
    usage: str
    example: str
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
    silent = speech_is_silent(stack.config)
    candidates = [(words, "", "") if silent and words == SPEECH else (words, usage, example)
                  for words, usage, example in BUILT_IN]
    candidates += [(words, "" if len(words) == 1 else " ".join(("stack", *words)), "")
                   for words in _granted_commands(judge_allow(stack)[0], commands)]
    rows: dict[tuple[str, ...], AgentCommand] = {}
    for words, usage, example in candidates:
        reads = reads_of(list(words))
        if reads is not None and words not in rows:
            rows[words] = AgentCommand(words, usage, example, reads, _module(commands, words))
    return list(rows.values())


def write_command_list(stack, path: Path) -> None:
    """Write the offered commands to the agent's list file, whole or not at all.

    A JSON list, in the order of `commands_for_agent`, one object for each
    offered row: `{"usage": ..., "help": ..., "example": ..., "doc": ...}`.
    `help` is the command's `HELP` line and `doc` its docstring. A row with
    an example has an empty `doc`, because the prompt shows the example instead.
    The same stack gives the same bytes, because the agent's prompt cache
    needs a prompt that does not change.
    """
    entries = []
    for row in commands_for_agent(stack):
        if row.usage:
            short, full = plugin_help(row.module) if row.module else (None, None)
            entries.append({"usage": row.usage, "help": short or "", "example": row.example,
                            "doc": "" if row.example else full or ""})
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
