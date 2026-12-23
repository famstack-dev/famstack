"""Where the agent's tests find the engine, the adapter, the profile and their fixtures.

The engine and the adapter are folders of the agent stacklet, next to the
profile and the status lines. The tests import them as its
package: `stacklets.agent.familiar`, `stacklets.agent.bot.agent`.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

FAMSTACK = Path(__file__).resolve().parents[3]
# The agent stacklet: the engine, the adapter, the profile, the phrases and status lines.
FAMILIAR = FAMSTACK / "stacklets" / "agent"
BOT = FAMILIAR / "bot"
STACKY = FAMILIAR / "profiles" / "stacky"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
# The model `[ai] default` names, as the stack hands it over (`conftest.model_named`).
MODEL = "Qwen3.6-35B-A3B"


def load_bot() -> ModuleType:
    """Load `bot/agent.py` afresh, as the module `stacklets.agent.bot.agent`."""
    from stack.stacklet_code import load

    return load(FAMILIAR, BOT / "agent.py")
