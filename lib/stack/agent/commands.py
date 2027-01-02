"""stack.agent.commands: the one table of what the agent may run, and what it is offered.

The host API runs a line of the agent only when a row of this table names its
leading words (`famstack-api.py`, `agent_command`). `stack up agent` writes
the offered rows into the agent's list file, with usage, help and
documentation. Next to it goes the command table: what the granted
stacklets' own `cli/status.toml` says about their commands. The host writes
both because the agent's container has no command files.

    commands_for_agent(stack)
    # [AgentCommand(words=("memory", "find"), usage="stack memory find <words> ...",
    #               reads="audience", module=".../memory/cli/find.py"), ...]

A row has a usage line when the agent is offered it. A row without one is
allowed and not offered:

    `memory topic`, which the brief of a topic's room names
    `messages send --to`, which the agent's `send` tool runs
    the bare stacklet of a whole-stacklet grant
    `ai say` while nothing speaks

How a row reads the memory comes from `stack.agent_audience`, the one
home of that rule. A memory or docs command that rule refuses gets no row.
Then neither the API nor the list names it, whatever `[agent] allow` says.

The admin's `[agent] allow` adds rows after the built-in ones (`judge_allow`).
The API reads them on every request, which makes a grant run at once. The
agent's list names it after the next `stack up agent`.

A row names leading words only. `stack.agent.refusals.sender_refusal` adds the limit on a
`messages` line: the agent sends to a person only as itself. The API asks it,
because the agent's container can send the API any line.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from ..agent_audience import reads_of
from ..plugins import plugin_help, stacklet_commands
from ..profile import speech_is_silent

__all__ = ["AgentCommand", "BUILT_IN", "commands_for_agent", "judge_allow",
           "write_command_list"]

SPEECH = ("ai", "say")
# The command table's file, next to the list. The adapter reads it by this
# name (`BotPaths.granted_table`).
TABLE_FILE = "command-table.json"

# The built-in rows, `(words, usage)`. The offered ones come first, in the
# order the agent sees them. There is no `docs show`, because Paperless has
# one account for the stack and would show any person's document in any room.
# `memory card` reads a document's card for the room, and `memory source ask`
# the document itself. `memory look` shows its pages.
#
# `core schedule` covers `add` and `move` too: the agent's reminder tool runs
# them, and the API checks what a reminder runs. `memory list` covers `add`, `tick`,
# `untick`, `remove` and `move` too: the agent's `change_list` tool runs them.
BUILT_IN: tuple[tuple[tuple[str, ...], str], ...] = (
    (("memory", "find"), "stack memory find <words> [--type <type>] [--since YYYY-MM-DD]"),
    (("memory", "card"), "stack memory card <id> [<id> ...]"),
    (("memory", "look"), "stack memory look <id> [<n>]"),
    (("memory", "source"), 'stack memory source ask <id> "<question>"'),
    (("memory", "links"), "stack memory links <id> [--depth 2]"),
    (("memory", "history"), "stack memory history"),
    (("memory", "list"), "stack memory list show|create|set|reset ..."),
    (("memory", "capture"), 'stack memory capture "<text>"'),
    (SPEECH, 'stack ai say "<text>"'),
    (("core", "schedule"), "stack core schedule list|remove <name>"),
    # Allowed and not offered: the brief names it in the room of a topic
    # with a card (`stacklets/agent/bot/room_brief.py`).
    (("memory", "topic"), ""),
    # Allowed and not offered: the agent's `send` tool runs it
    # (`stacklets/agent/familiar/household/sending.py`). SAFETY: the row
    # holds `--to`, because `messages send <room>` would post into any room.
    # The command refuses an empty `--to`. No word after it is a room. The
    # API refuses the line without `--as agent` (`stack.agent.refusals.sender_refusal`).
    (("messages", "send", "--to"), ""),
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
    silent = speech_is_silent(stack.config)
    candidates = [(words, "" if silent and words == SPEECH else usage) for words, usage in BUILT_IN]
    candidates += [(words, "" if len(words) == 1 else " ".join(("stack", *words)))
                   for words in _granted_commands(judge_allow(stack)[0], commands)]
    rows: dict[tuple[str, ...], AgentCommand] = {}
    for words, usage in candidates:
        reads = reads_of(list(words))
        if reads is not None and words not in rows:
            rows[words] = AgentCommand(words, usage, reads, _module(commands, words))
    return list(rows.values())


def write_command_list(stack, path: Path) -> list[str]:
    """Write the offered commands to the agent's list file, and the command table next to it.

    Returns a warning for each table that could not be read or written. Each
    file is written whole or not at all.

    A JSON list, in the order of `commands_for_agent`, one object for each
    offered row: `{"usage": ..., "help": ..., "doc": ...}`, where `help` is
    the command's `HELP` line and `doc` its docstring ("" when it has none).
    The same stack gives the same bytes, because the agent's prompt cache
    needs a prompt that does not change.

    The table is one JSON object: `{"web ask": {"kind": "live", ...}}`.
    """
    path = Path(path)
    rows = commands_for_agent(stack)
    warnings = _write_command_table(stack, rows, path.with_name(TABLE_FILE))
    entries = []
    for row in rows:
        if row.usage:
            short, full = plugin_help(row.module) if row.module else (None, None)
            entries.append({"usage": row.usage, "help": short or "", "doc": full or ""})
    _write_whole(path, json.dumps(entries, ensure_ascii=False, indent=1) + "\n")
    return warnings


# ── The command table ────────────────────────────────────────────────────

def _write_command_table(stack, rows: list[AgentCommand], path: Path) -> list[str]:
    """Write what the stacklets of `rows` say about their commands. Returns the warnings.

    A write that fails removes the old file, because it can hold a command
    that is no longer granted. The agent then runs these commands as ones it
    does not know."""
    entries, warnings = _granted_entries(stack, rows)
    try:
        _write_whole(path, json.dumps(entries, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    except OSError as e:
        path.unlink(missing_ok=True)
        warnings.append(f"The agent's command table {path} cannot be written ({e}). The agent does "
                        "not know what the commands of extensions do. "
                        "Run './stack up agent' again once this is fixed.")
    return warnings


def _granted_entries(stack, rows: list[AgentCommand]) -> tuple[dict[str, dict], list[str]]:
    """The `cli/status.toml` entries of the granted commands, and a warning for each broken file.

    An entry has its whole command as its key: `["ask"]` of `web` is "web ask"."""
    granted = {row.words[0] for row in rows}
    entries: dict[str, dict] = {}
    warnings = []
    for stacklet in stack.discover():
        sid, path = stacklet["id"], Path(stacklet["path"]) / "cli" / "status.toml"
        if sid not in granted or not path.exists():
            continue
        try:
            table = _status_table(path)
        except (OSError, ValueError, TypeError) as e:
            warnings.append(f"{path} cannot be read ({e}). The agent does not know what the "
                            f"commands of '{sid}' do. Fix the file, then run './stack up agent'.")
            continue
        entries |= {f"{sid} {key}": entry for key, entry in table.items()
                    if _is_granted((sid, *key.split()), rows)}
    return entries, warnings


def _status_table(path: Path) -> dict[str, dict]:
    """A stacklet's `cli/status.toml`. Raises `ValueError` or `TypeError` when it is no command table."""
    table = tomllib.loads(path.read_text(encoding="utf-8"))
    for key, entry in table.items():
        if not isinstance(entry, dict):
            raise ValueError(f"'{key}' is a value outside a command's entry")
    json.dumps(table)  # TOML has dates and JSON has none: one date must not cost every table
    return table


def _is_granted(words: tuple[str, ...], rows: list[AgentCommand]) -> bool:
    """Whether an entry's words are a granted command, a part of one, or the group it is in."""
    return any(all(a == b for a, b in zip(words, row.words)) for row in rows)


# ── Helpers ──────────────────────────────────────────────────────────────

def _write_whole(path: Path, text: str) -> None:
    """Write a file next to `path` and rename it, because a reader must never see half of it.

    A plain write keeps the mode the agent's container can read."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(text, encoding="utf-8")
    os.replace(partial, path)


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
