"""How a note was made: the ✦ mark, its words and the way to correct it.

A note's title and text are written once, when it is filed, by the AI
from the messages it was filed from (the sources, ADR-018). The sidecar
names the prompt that did it (`made.prompt_template`). A note filed while
the AI was down has sources and no prompt template, so its text is the
messages as sent and nothing here marks it.

    ai_made(card)                         # True: the sidecar names a prompt template
    ai_hint("external", language="en")    # "Written up by your family's AI server"
    correction(card, language="en")       # ("Something wrong?", "Reply in the thread ...")

The words name the AI the stack routes to (`memory_ui.ai_route`), so a
family with its own AI server is not told famstack's AI wrote its notes.
The card page and a topic's page both take ✦'s words from here.

Why it reads the sidecar and not the text: a card is rebuilt from its
sources, never from its own words (ADR-018), so what made it is what the
sidecar says. A diary card also carries a prompt template, and its page
stays as it is: only a note's card page gets the mark. The diary's month page
marks the gist of an entry, with the same words.

Pure: no I/O. The card is the cards API's answer to `GET /card/<id>`.
"""

from __future__ import annotations

from collections.abc import Mapping
from html import escape

from memory_ui.ai_route import ROUTES
from memory_ui.words import words

__all__ = ["ai_made", "ai_hint", "correction", "from_room", "mark"]


def ai_made(card: Mapping) -> bool:
    """Whether the AI wrote this note's title and text: a note whose sidecar
    names a prompt template.

        >>> ai_made({"type": "note", "made": {"prompt_template": "7c2e91a4"}})
        True
        >>> ai_made({"type": "note", "made": {}}), ai_made({"type": "diary", "made": {"prompt_template": "x"}})
        (False, False)
    """
    return card.get("type") == "note" and bool((card.get("made") or {}).get("prompt_template"))


def ai_hint(route: str = "", *, language: str) -> str:
    """What ✦ says on hover or tap, for the AI's `route` (`ai_route.of`):
    any other route names just an AI.

        >>> ai_hint("managed", language="en")
        "Written up by famstack's AI"
        >>> ai_hint("", language="en")
        'Written up by AI'
    """
    return words(language)["ai_hint"][_known(route)]


def from_room(card: Mapping) -> bool:
    """Whether the card was filed from a chat room, so a reply in its thread
    corrects it.

        >>> from_room({"sources": [{"role": "original", "channel": "chat"}]})
        True
        >>> from_room({"sources": [{"role": "original", "channel": "cli"}]})
        False
    """
    return any(isinstance(s, Mapping) and s.get("role") == "original" and s.get("channel") == "chat"
               for s in card.get("sources") or [])


def correction(card: Mapping, *, language: str) -> tuple[str, str]:
    """The heading and the line that say how to correct a note filed from a
    room; ("", "") for any other card.

        >>> card = {"type": "note", "sources": [{"role": "original", "channel": "chat"}]}
        >>> correction(card, language="en")[1]
        'Reply in the thread of its notice in the room. famstack files the entry again.'
    """
    if card.get("type") != "note" or not from_room(card):
        return "", ""
    w = words(language)
    return w["something_wrong"], w["correct_line"]


def mark(hint: str) -> str:
    """The ✦ as HTML with `hint` as its hover text; a tap focuses it.

        >>> mark("Written up by famstack's AI")[:34]
        '<span class="ai-mark" tabindex="0"'
    """
    said = escape(hint)
    return f'<span class="ai-mark" tabindex="0" title="{said}" aria-label="{said}">✦</span>'


def _known(route: str) -> str:
    """`route` when it has words of its own, else "" (just an AI)."""
    return route if route in ROUTES else ""
