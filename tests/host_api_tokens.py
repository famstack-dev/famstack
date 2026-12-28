"""The host API's callers and their tokens, for tests that drive the API.

The host API (`stacklets/core/famstack-api.py`) answers only a caller that
sends its own token. Core's opens the JSON surface, and the bot runner's a
few commands of it. The agent's opens the plaintext surface. The API reads
them from the instance's secret store on every request, where `stack up
core` and `stack up agent` generate them. A test that drives the API gives
its instance the tokens with `give_tokens`, and sends one as the caller does:

    give_tokens(instance)                     # instance = STACK_DIR
    monkeypatch.setenv("STACK_API_TOKEN", CORE_TOKEN)   # as the tools server has it
    ask(api, {"cmd": "list", "token": CORE_TOKEN})

The agent's memory reads also carry the people in its room. The agent's
audience key signs them, and `give_tokens` stores that key as well. `signed`
signs them as the agent's runtime does:

    send(api, f"token {AGENT_TOKEN} audience {signed('marge')} memory find gift")
"""

from __future__ import annotations

import time
from pathlib import Path

from stack.agent_audience import AUDIENCE_KEY, sign
from stack.secrets import TomlSecretStore

__all__ = ["AGENT_TOKEN", "AUDIENCE_SECRET", "CORE_TOKEN", "RUNNER_TOKEN",
           "TOKEN_NAME", "give_tokens", "signed"]

# The secret's name in each calling stacklet's namespace, and the variable
# its containers read it from.
TOKEN_NAME = "STACK_API_TOKEN"
CORE_TOKEN = "core-token-0f3a9c"
RUNNER_TOKEN = "runner-token-5c8d17"
AGENT_TOKEN = "agent-token-7b21e4"
AUDIENCE_SECRET = "agent-audience-key-3d90a1"


def give_tokens(instance: Path) -> None:
    """Store the tokens of core and of the agent in `instance`'s secret store,
    as their first `stack up` does."""
    store = TomlSecretStore(Path(instance) / ".stack" / "secrets.toml")
    store.set("core", TOKEN_NAME, CORE_TOKEN)
    store.set("core", "BOT_RUNNER_API_TOKEN", RUNNER_TOKEN)
    store.set("agent", TOKEN_NAME, AGENT_TOKEN)
    store.set("agent", AUDIENCE_KEY, AUDIENCE_SECRET)


def signed(*people: str) -> str:
    """`people` as the agent's runtime signs them for a command it starts now."""
    return sign(people, AUDIENCE_SECRET, now=time.time())
