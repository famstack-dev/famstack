"""The commands the agent is offered, read from the list that `stack up agent` writes.

The host writes the list from the stack's table of agent commands
(`stack.agent.commands`). Each entry holds a usage line and a help. A built-in
command adds a worked example. A command the admin allowed adds its
documentation. The agent's process has no command files to read them from.

The host API checks every line against the same table. The adapter offers
exactly what the list holds, in its order. It keeps no table of its own.

    offered = OfferedCommands.read(Path("/data/agent/bot/allowed-commands.json"))
    offered.lines[0]   # ("stack memory find <words> ...", "Search the family memory")
    offered.docs[0]    # "\\nA message in any language ...\\n\\n<the examples, one after another>"
    offered.docs[1]    # "\\n### stack kettle status\\n\\n<the command's documentation>"
    offered.speech     # True when `stack ai say` is offered

The list comes from outside the adapter. A missing or damaged list stops the
agent with an error. The error names the file and the command that writes
it, because a guessed list would offer commands the API refuses.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

__all__ = ["OfferedCommands", "SPEECH"]

# The usage line that says the stack can speak on the Mac.
SPEECH = "stack ai say"
_FIELDS = ("usage", "help", "example", "doc")
_EXAMPLES = "\nA message in any language -> the `stack` args. Items keep the person's words.\n\n"


@dataclass(frozen=True)
class OfferedCommands:
    """The offered commands: `(usage, help)` lines, and the sections that show their use.

    `lines` and `docs` are in the engine's shape (`familiar.Settings.commands`
    and `command_docs`). The first section of `docs` holds every example. A
    section for each documented command follows. `speech` tells whether the
    list offers `stack ai say`.
    """

    lines: tuple[tuple[str, str], ...]
    docs: tuple[str, ...]
    speech: bool

    @classmethod
    def read(cls, path: Path) -> OfferedCommands:
        """Read the list file at `path`. Raises `RuntimeError` when it is missing or damaged."""
        entries = _entries(Path(path))
        examples = [e["example"] for e in entries if e["example"]]
        documented = [e for e in entries if e["doc"].strip()]
        return cls(
            lines=tuple((e["usage"], e["help"]) for e in entries),
            docs=(*([_EXAMPLES + "\n".join(examples)] if examples else []),
                  *(f"\n### {_command_of(e['usage'])}\n\n{e['doc'].strip()}" for e in documented)),
            speech=any(e["usage"].startswith(SPEECH + " ") for e in entries),
        )


def _entries(path: Path) -> list[dict[str, str]]:
    """The list's entries, each with a text for every field of `_FIELDS`."""
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError(_unreadable(path, str(e))) from e
    if not isinstance(entries, list) or not entries:
        raise RuntimeError(_unreadable(path, "it holds no list of commands"))
    for entry in entries:
        if not (isinstance(entry, dict) and all(isinstance(entry.get(f), str) for f in _FIELDS)):
            raise RuntimeError(_unreadable(path, f"an entry is not {', '.join(_FIELDS)}: {entry!r}"))
    return entries


def _unreadable(path: Path, why: str) -> str:
    return (f"The agent's command list {path} cannot be read ({why}). "
            "Run 'stack up agent', which writes it.")


def _command_of(usage: str) -> str:
    """A usage line's command words: those before its first placeholder,
    quoted text or choice (`stack memory list show|add ...` gives
    `stack memory list`)."""
    words = []
    for word in usage.split():
        if word[:1] in '<["-.' or "|" in word:
            break
        words.append(word)
    return " ".join(words)
