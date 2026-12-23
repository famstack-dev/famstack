"""The agent stacklet's secrets, as the bot reads them for each command.

    secrets = AgentSecrets(Path("/setup-state/secrets.toml"))
    api = StackAPI(token=secrets.token, sign=secrets.signed_audience)

familiar answers as the agent stacklet's account. Because of this, its
`stack` commands use the agent stacklet's two secrets. The token opens the
host API. The audience key signs the people in the room. A memory read
then shows only what these people may see (`stack.agent_audience`).

    stack up agent   writes agent__STACK_API_TOKEN, agent__STACK_AUDIENCE_KEY
      |              to the secret store, /setup-state/secrets.toml
    AgentSecrets     reads both for each command, signs the room's people
      |
    StackAPI         token <t> audience bart,marge:<expiry>:<mac> memory find gift

- The secrets come from the secret store, not from the environment. The
  bot runner runs in core, and its `STACK_API_TOKEN` is core's token. The
  runner reads the account's password from the same store
  (`agent__AGENT_BOT_PASSWORD`).
- They are read for each command, because `stack up agent` can make a
  secret while the bot runs. The next command uses it without a restart.
- The key stays in this process. Only the signature goes on the line. No
  model output, no tool result and no shell holds the key.
- nanobot's runtime uses the same two secrets.
"""

from __future__ import annotations

import time
import tomllib
from collections.abc import Sequence
from pathlib import Path

from stack.agent_audience import AUDIENCE_KEY, sign

__all__ = ["AgentSecrets"]


class AgentSecrets:
    """The agent stacklet's token and audience key, read from the secret store at `path`.

        secrets = AgentSecrets(Path("/setup-state/secrets.toml"))
        secrets.token()                            # the value of agent__STACK_API_TOKEN
        secrets.signed_audience(["marge", "bart"]) # "bart,marge:1765380120:9f2c..."
    """

    def __init__(self, path: Path):
        self.path = path

    def token(self) -> str | None:
        """The agent's token for the host API, or None when `stack up agent` did not run."""
        return self._secret("STACK_API_TOKEN")

    def signed_audience(self, people: Sequence[str]) -> str:
        """The names of `people`, signed for the next two minutes (`stack.agent_audience.sign`).

        Returns "" when there is no audience key yet, because `stack up agent` did not run.
        """
        key = self._secret(AUDIENCE_KEY)
        return sign(people, key, now=time.time()) if key else ""

    def _secret(self, name: str) -> str | None:
        try:
            store = tomllib.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return None
        value = store.get(f"agent__{name}")
        return value if isinstance(value, str) and value else None
