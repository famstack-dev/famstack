"""Give the agent the memory's token only while it may change the family's lists.

The template in stacklet.toml renders every secret that exists. The agent
ticks list items at the memory itself, past the host API. This is the place
where its command table (`stack.agent.commands`) still decides: without the
row `memory list`, the token is empty and the memory refuses the agent. The
same token reads the cards for the prompt. The agent then answers without
the family's facts. The memory cannot tell a tick from a read by the token.
"""

from __future__ import annotations

from collections.abc import Collection

from stack.agent.commands import BUILT_IN

_LISTS = ("memory", "list")


def render(config: dict, env: dict, *, granted: Collection[tuple[str, ...]] = tuple(words for words, _ in BUILT_IN),
           ) -> dict:
    """`env` for the agent's container. `granted` are the leading words of the commands it may run."""
    return env if _LISTS in granted else {**env, "MEMORY_AGENT_TOKEN": ""}
