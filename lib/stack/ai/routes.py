"""The AI's routes: how the AI runs, `[ai] provider` in stack.toml.

    from stack.ai.routes import AI_MANAGED, ai_off

    stck._set_cfg("ai", "provider", AI_MANAGED)
    ai_off(stck.config)      # False

The ai stacklet's setup form asks for the route
(`stacklets/ai/hooks/on_configure.py`). The installer, the setup page and
`stack ai switch` write it.
"""

from __future__ import annotations

# AI_MANAGED is famstack's oMLX, which the stack installs and runs on this Mac.
# AI_EXTERNAL is your own AI server, at an address the stack does not manage.
# AI_OFF is the choice of no AI for now. An empty `[ai]` is no choice yet and
# keeps the address it always had.
AI_MANAGED, AI_EXTERNAL, AI_OFF = "managed", "external", "none"

# The address your own AI server's form proposes: the oMLX app's own, the
# most common AI server of one's own on a Mac.
OWN_SERVER_ADDRESS = "http://localhost:8000/v1"


def ai_off(config: dict) -> bool:
    """Whether `[ai]` says the stack runs without an AI (`AI_OFF`).

        ai_off({"ai": {"provider": "none"}})    # True
        ai_off({})                              # False: no route chosen yet
    """
    return config.get("ai", {}).get("provider") == AI_OFF
