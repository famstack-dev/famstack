"""The engine's `Settings` for this bot: from its config, the environment and its places.

`settings_for` fills `familiar.Settings` from three sources:

| Source | What it gives |
|---|---|
| the bot's config (`bot.toml` over the profile's `settings.toml`) | `direct_commands`, `speak_reminders` |
| the environment `stack up agent` renders | `LANGUAGE`, `TIMEZONE`, `STACK_COMMIT` |
| the bot's places (`bot.layout.BotPaths`) and the offered commands (`bot.command_list`) | the records, the profile, the command lines, their docs and what they do |

    settings = settings_for(config, ["personality", "aloud"], offered, paths=paths,
                            name="Stacky", turn_seconds=480)
    settings.language      # "de" with LANGUAGE=de

`status-line` never reaches the engine, because it is the adapter's own plugin.
"""

from __future__ import annotations

import os

from stack.ai.language import language_code

from ..familiar import Settings
from .command_list import OfferedCommands
from .layout import BotPaths

__all__ = ["NAMESPACE", "TOOL", "settings_for"]

# The name of the engine's one command tool: famstack's command line.
TOOL = "stack"
# famstack's name in the engine's records: the conversations are kept under
# it, and the runtime's own entries carry it (`famstack.turn`). It stays the
# same, because the stored records are read under this name.
NAMESPACE = "famstack"


def settings_for(config: dict, names: list[str], offered: OfferedCommands, *,
                 paths: BotPaths, name: str, turn_seconds: float) -> Settings:
    """Build `familiar.Settings` from bot config and famstack environment."""
    return Settings(
        records=paths.records, profile=paths.profile, name=name, tool=TOOL, namespace=NAMESPACE,
        language=language_code(os.environ.get("LANGUAGE", "")),
        timezone=os.environ.get("TIMEZONE", ""),
        plugins=tuple(n for n in names if n != "status-line"),
        commands=offered.lines,
        command_docs=offered.docs,
        command_roots=(paths.stacklets,),
        granted_table=paths.granted_table,
        direct_commands=config.get("direct_commands", True),
        commit=_commit(),
        turn_seconds=turn_seconds,
        speak_reminders=config.get("speak_reminders", True),
    )


def _commit() -> str | None:
    """Return the commit `stack up` started the agent's container from, or None."""
    commit = os.environ.get("STACK_COMMIT", "").strip()
    return None if commit in ("", "unknown") else commit
