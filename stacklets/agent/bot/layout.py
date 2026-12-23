"""Where the adapter finds what it reads, and where it keeps what it writes.

The agent stacklet holds the engine, this adapter, the profiles and the
status lines. The bot runner mounts the vault, the secret store and the
extension stacklets into the agent's container. `BotPaths` gathers these
places for one bot. The wiring reads them from that one value
(`bot.wiring`).

    paths = paths_for(records, session_dir=Path("/data/agent/bot"), vault=vault_dir(),
                      secrets=SECRETS)
    paths.profile          # .../stacklets/agent/profiles/stacky
    profile_settings()     # {"plugins": ["status-line", "personality", "aloud"], ...}

The vault's folder comes from `AGENT_VAULT_DIR`. The bot module reads it
when it loads, because the bot runner sets it once for the container.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

__all__ = ["EXTENSIONS", "PROFILE", "SECRETS", "STACKLET", "BotPaths", "paths_for",
           "profile_settings", "vault_dir"]

# The agent stacklet: the engine, this adapter, the profiles and status lines.
_AGENT = Path(__file__).resolve().parents[1]
# The bot this adapter answers as: its profile and records name.
PROFILE = "stacky"
# The folder the records are kept under, next to the account's login folder.
STACKLET = "familiar"
_PROFILE = _AGENT / "profiles" / PROFILE
# The instance's secret store, mounted read-only by the bot runner.
SECRETS = Path("/setup-state/secrets.toml")
# Extension stacklets mounted by the bot runner (`[core] extension_dirs`).
EXTENSIONS = Path("/extensions")


@dataclass(frozen=True)
class BotPaths:
    """Filesystem locations the adapter reads from and writes to.

        BotPaths(records=records, session_dir=session_dir, profile=profile,
                 familiar_root=familiar_root, stacklets=stacklets,
                 extensions=extensions, vault=vault, secrets=SECRETS)
    """

    records: Path
    session_dir: Path
    profile: Path
    familiar_root: Path
    stacklets: Path
    extensions: Path
    vault: Path
    secrets: Path


def paths_for(records: Path, *, session_dir: Path, vault: Path, secrets: Path) -> BotPaths:
    """The bot's places: its records and login folder, the mounts, and the stacklet's own folders.

        paths_for(Path("/data/agent/familiar/stacky"), session_dir=Path("/data/agent/bot"),
                  vault=Path("/data/memory/brain"), secrets=SECRETS).stacklets
        # the folder of all stacklets
    """
    return BotPaths(records=records, session_dir=session_dir, profile=_PROFILE,
                    familiar_root=_AGENT, stacklets=_AGENT.parent,
                    extensions=EXTENSIONS, vault=vault, secrets=secrets)


def vault_dir() -> Path:
    """The vault's folder: `AGENT_VAULT_DIR`, else where the bot runner mounts it."""
    return Path(os.environ.get("AGENT_VAULT_DIR", "/data/memory/brain"))


def profile_settings() -> dict:
    """Load the profile's `settings.toml`."""
    return tomllib.loads((_PROFILE / "settings.toml").read_text(encoding="utf-8"))
