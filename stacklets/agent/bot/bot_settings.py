"""The engine's `Settings` for this bot: from its config, the environment and its places.

`settings_for` fills `familiar.Settings` from three sources:

| Source | What it gives |
|---|---|
| the bot's config (`bot.toml` over the profile's `settings.toml`) | `direct_commands`, `speak_reminders` |
| the environment `stack up agent` renders | `LANGUAGE`, `TIMEZONE`, `STACK_COMMIT` |
| the bot's places (`bot.layout.BotPaths`) and the offered commands (`bot.command_list`) | the records, the profile, the command lines and their docs |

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

__all__ = ["settings_for"]


def settings_for(config: dict, names: list[str], offered: OfferedCommands, *,
                 paths: BotPaths, name: str, turn_seconds: float) -> Settings:
    """Build `familiar.Settings` from bot config and famstack environment."""
    return Settings(
        records=paths.records, profile=paths.profile, name=name,
        language=language_code(os.environ.get("LANGUAGE", "")),
        timezone=os.environ.get("TIMEZONE", ""),
        plugins=tuple(n for n in names if n != "status-line"),
        commands=offered.lines,
        command_docs=offered.docs,
        command_roots=(paths.stacklets, paths.extensions),
        direct_commands=config.get("direct_commands", True),
        commit=_commit(),
        turn_seconds=turn_seconds,
        speak_reminders=config.get("speak_reminders", True),
    )


def _commit() -> str | None:
    """Return the commit `stack up` started the bot runner from, or None."""
    commit = os.environ.get("STACK_COMMIT", "").strip()
    return None if commit in ("", "unknown") else commit
