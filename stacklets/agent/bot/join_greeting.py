"""The greeting: what the agent is asked to write when it joins a room.

    greeting_for("camping")   # introduce yourself, say what 'camping' is about, in German
    greeting_for("")          # a room without a topic: say what you can do

Someone who just added the agent to a room looks at it and wonders what it
is for. Silence there reads as a broken bot. The agent therefore takes one
turn. Its answer is the greeting.

The greeting is generated, because each room's topic is different and its
cards already describe it. The agent reads them with its memory commands,
as for any other answer. The greeting points at lists and never recites
them, because it stays in the timeline and a copied list is soon wrong.

`MemoryContext.greeting` finds the room's topic and gives the instruction
to the engine (`bot.memory_context`).
"""

from __future__ import annotations

import os

from stack.ai.language import language_name

__all__ = ["greeting_for", "greeting_prompt"]

# Framed as an instruction to the agent, because the turn loop gets it and
# the room does not. Only the agent's reply is visible to the family.
_PREAMBLE = (
    "[You have just been invited into this room and have joined it. "
    "No one has spoken to you yet.]\n\n"
)

# Shared across both greetings. The rule "look first, then write once" is
# needed. Without it, the model posts "let me check what this room is
# about" as a message of its own. After that it repeats itself. In a room
# with nothing to look up, it never speaks again.
_STYLE = (
    "\n\nLook anything up BEFORE you write, and then send exactly one "
    "message. Do not announce what you are about to do, and do not "
    "narrate your own tool use. Keep it to a few lines. No headings, no "
    "bullet list longer than two items. Do not end with an offer of "
    "further help or a sign-off. Sound like a person joining a "
    "conversation, not a manual."
)

_TOPIC_GREETING = (
    "Introduce yourself in one short line, then say what this room's "
    "topic '{topic}' is about, in your own words, from its page in the "
    "vault. If its lists have open items, say how many and name one or "
    "two, then say you can add items, tick them off, or change them."
)

_PLAIN_GREETING = (
    "This room has no topic page, so do not describe one and do not go "
    "looking for it. Introduce yourself in one short line and say "
    "plainly what you can do: answer questions from the family's own "
    "notes and documents, and keep the family's lists."
)


def greeting_for(topic: str) -> str:
    """The greeting instruction for a room about `topic` ("" for none), in the house language.

    Without `LANGUAGE`, it asks for the family's language.
    """
    language = language_name(os.environ.get("LANGUAGE", "")) or "the family's language"
    return greeting_prompt(topic) + f" Write it in {language}."


def greeting_prompt(topic: str = "") -> str:
    """The turn the agent takes on joining a room.

    `topic` is the vault slug the room maps to, or "" for a DM or any
    other room that has no topic page. The two need different instructions,
    because the model cannot describe a topic that does not exist. It says
    "let me check what this room is about" and then stops. That is a worse
    first impression than no greeting.
    """
    body = _TOPIC_GREETING.format(topic=topic) if topic else _PLAIN_GREETING
    return _PREAMBLE + body + _STYLE
