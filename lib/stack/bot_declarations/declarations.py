"""The bot declarations of stacklets: where they are, and how one is read.

    roots = [repo / "stacklets", extensions]
    for path in declaration_files(bot_dir("docs", roots)):
        declaration = read(path, {"AGENT_BOT_ID": "stacky-bot"})
        password_name("docs", declaration)      # "docs__ARCHIVIST_BOT_PASSWORD"

A stacklet declares a bot in `bot/bot.toml`, and more bots in
`bot/<name>.bot.toml`. Two sides read these files. The host collects the
bots' passwords for core's env (`runner_env`). The bot runner
(`stacklets/core/bot-runner/main.py`) looks up each bot's password there.
Both take the files and the name of a password from here, because a
password that the two name differently is never found.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

# ── Finding the declarations ─────────────────────────────────────────────

def bot_dir(stacklet_id: str, roots: Sequence[Path]) -> Path:
    """The `bot/` folder of a stacklet, in the first of `roots` that has it.

    The repo's tree comes first in `roots`, because an extension can add a
    stacklet and never replace one the release ships. Without the folder in
    any root it is the path in the first one, which an admin recognises in
    a log.
    """
    for root in roots:
        candidate = root / stacklet_id / "bot"
        if candidate.is_dir():
            return candidate
    return roots[0] / stacklet_id / "bot"


def declaration_files(folder: Path) -> list[Path]:
    """Every bot declaration in a stacklet's `bot/` folder.

    `bot.toml` comes first, then its `<name>.bot.toml` siblings. Core ships the stacker (`bot.toml`) and the mail
    bot (`mail.bot.toml`).
    """
    primary = folder / "bot.toml"
    siblings = sorted(folder.glob("*.bot.toml"))
    return [primary, *siblings] if primary.exists() else siblings


# ── Reading one ──────────────────────────────────────────────────────────

def read(path: Path, env: Mapping[str, str]) -> dict:
    """The declaration at `path`, with `${VAR}` in its values taken from `env`.

    The agent's id, name and room come from `[agent] name` in `stack.toml`
    this way. A variable that `env` lacks stays as written. Raises `OSError`
    or `ValueError` for a file that does not open or parse.
    """
    declaration = tomllib.loads(path.read_text(encoding="utf-8"))
    return {key: _expanded(value, env) if isinstance(value, str) else value
            for key, value in declaration.items()}


def _expanded(value: str, env: Mapping[str, str]) -> str:
    return re.sub(r"\$\{(\w+)\}", lambda m: env.get(m.group(1), m.group(0)), value)


def password_name(stacklet_id: str, declaration: dict) -> str:
    """The name of the bot's password in the secrets store.

    The declared `password_key`, which keeps the agent's password when the
    agent gets a new name. Otherwise the name follows from the bot's id. The
    stacklet is the one that declares the bot, whichever ships its code.
    """
    bot_id = str(declaration.get("id", ""))
    key = declaration.get("password_key") or f"{bot_id.upper().replace('-', '_')}_PASSWORD"
    return f"{stacklet_id}__{key}"
