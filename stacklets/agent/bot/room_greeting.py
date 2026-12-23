"""What the agent is asked to write when it joins a room: the greeting instruction.

A newly joined room gets one message from the agent. `greeting_for` writes
the instruction for it: the room's topic, if the vault knows one, and the
household's language. `MemoryContext.greeting` gives it to the engine
(`bot.memory_context`).

    greeting_for("Kitchen", Path("/data/memory/brain"))
    # the join greeting for the kitchen's topic (`join_greeting`), then " Write it in German."
"""

from __future__ import annotations

import os
from pathlib import Path

from brief import topic_for_room_label
from join_greeting import greeting_prompt
from stack.ai.language import language_name

__all__ = ["greeting_for"]


def greeting_for(room_name: str, vault: Path) -> str:
    """The greeting instruction for the room named `room_name`, in the house language.

    Reads the room's topic from `vault`. Without `LANGUAGE`, it asks for
    the family's language.
    """
    language = language_name(os.environ.get("LANGUAGE", "")) or "the family's language"
    return greeting_prompt(topic_for_room_label(room_name, vault)) + f" Write it in {language}."
