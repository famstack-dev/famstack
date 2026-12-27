"""What the agent is asked to write when it joins a room: the greeting instruction.

A newly joined room gets one message from the agent. `greeting_for` writes
the instruction for it: the room's topic, if it has one, and the
household's language. `MemoryContext.greeting` finds the topic and gives
the instruction to the engine (`bot.memory_context`).

    greeting_for("camping")
    # the join greeting for the topic (`join_greeting`), then " Write it in German."
"""

from __future__ import annotations

import os

from join_greeting import greeting_prompt
from stack.ai.language import language_name

__all__ = ["greeting_for"]


def greeting_for(topic: str) -> str:
    """The greeting instruction for a room about `topic` ("" for none), in the house language.

    Without `LANGUAGE`, it asks for the family's language.
    """
    language = language_name(os.environ.get("LANGUAGE", "")) or "the family's language"
    return greeting_prompt(topic) + f" Write it in {language}."
