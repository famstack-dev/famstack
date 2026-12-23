"""The personality plugin: how the agent sounds.

The persona is a short text in the system prompt. It is the same in every
room. The engine therefore serves it from its cache, and it costs nothing
per turn after the first. The model writes every answer in that voice. No
second model rewrites it, because a rewrite can lose a fact and costs a
model call per answer.

The bot adds the plugin to its plugins, like any other:

    personality = Personality(persona_text)
    personality.system_section()   # "## How I sound\\n\\nI'm warm and brief ..."
"""

from __future__ import annotations

from typing_extensions import override

from ..kernel import Plugin

__all__ = ["Personality"]


class Personality(Plugin):
    """The persona in the prompt.

        Personality(persona_text)
    """

    name = "personality"

    def __init__(self, persona: str):
        self.persona = persona.strip()

    @override
    def system_section(self) -> str:
        return f"## How I sound\n\n{self.persona}" if self.persona else ""
