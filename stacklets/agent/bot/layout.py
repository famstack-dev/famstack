"""Where the adapter finds what it reads, and where it keeps what it writes.

The agent stacklet holds the engine, this adapter, the profiles and the
status lines. Compose mounts the agent's data folder into its container. `BotPaths` gathers these places for one bot.
The wiring reads them from that one value (`bot.wiring`).

    paths = paths_for(records, session_dir=Path("/data/agent/bot"))
    paths.profile          # .../stacklets/agent/profiles/stacky
    profile_settings()     # {"plugins": ["status-line", "personality", "aloud"], ...}
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

__all__ = ["PROFILE", "BotPaths", "paths_for", "profile_settings"]

# The agent stacklet: the engine, this adapter, the profiles and status lines.
_AGENT = Path(__file__).resolve().parents[1]
# The bot this adapter answers as: its profile, and its records folder next
# to the account's login folder.
PROFILE = "stacky"
_PROFILE = _AGENT / "profiles" / PROFILE


@dataclass(frozen=True)
class BotPaths:
    """Filesystem locations the adapter reads from and writes to.

        BotPaths(records=records, session_dir=session_dir, profile=profile,
                 familiar_root=familiar_root, stacklets=stacklets)
    """

    records: Path
    session_dir: Path
    profile: Path
    familiar_root: Path
    stacklets: Path

    @property
    def granted_table(self) -> Path:
        """What the granted stacklets' commands do, as `stack up agent` writes it
        (`stack.agent.commands`). The container mounts none of their folders."""
        return self.session_dir / "command-table.json"


def paths_for(records: Path, *, session_dir: Path) -> BotPaths:
    """The bot's places: its records and login folder, the mounts, and the stacklet's own folders.

        paths_for(Path("/data/agent/stacky"), session_dir=Path("/data/agent/bot")).stacklets
        # the folder of all stacklets
    """
    return BotPaths(records=records, session_dir=session_dir, profile=_PROFILE,
                    familiar_root=_AGENT, stacklets=_AGENT.parent)



def profile_settings() -> dict:
    """Load the profile's `settings.toml`."""
    return tomllib.loads((_PROFILE / "settings.toml").read_text(encoding="utf-8"))
