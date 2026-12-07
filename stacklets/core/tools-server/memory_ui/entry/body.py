"""A card's text as its type's renderer writes it, for the card's page and a topic's entries.

    rendered(card, names, "en")                          # the markdown of a note's card page
    rendered(card, names, "en", narrative_only=True)     # without its quotes and sources

What is it?
    The one place that turns a card's stored text into the markdown a page
    draws: the type's renderer (`stack.card_render`, the same the chat
    shows) below the title and the facts line, with the stored "To read"
    heading translated for the reader.

Why does a topic's entry use it?
    An entry is a card read in full. Drawing its text with the card page's
    function gives both pages the same words, with the same unwrapped
    summary and no framed box, so they never disagree.

`card` is a mapping with `type`, `title`, `meta` (the card's fields) and
`text`: the cards API's answer, or the same keys from a topic's entry.
Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping

from memory_ui.entry.facts import narrative
from memory_ui.outside import translate_heading
from memory_ui.words import words
from stack.card_render import render
from stack.cards.sources import SOURCES_HEADING

__all__ = ["rendered"]


def rendered(card: Mapping, names: Mapping[str, str], language: str, *,
             summary_only: bool = False, narrative_only: bool = False) -> str:
    """The card's text as its type's renderer writes it (markdown), below
    the title and the facts line, which the head shows already. A diary
    entry's text is its narrative only: its sections show the rest, and a
    note's is too when its sections show (`narrative_only`).

    With `summary_only` (a note made from a file) the text stops before
    its sources: they quote the whole file, which "Full text" loads, and
    a photo's caption, which shows above. The link preview's description
    then reads the summary too, not the file."""
    fields = {**(card.get("meta") or {}), "type": card.get("type"), "title": card.get("title")}
    text = str(card.get("text") or "")
    if summary_only:
        text = text.split(f"\n{SOURCES_HEADING}\n", 1)[0]
    if card.get("type") == "diary" or narrative_only:
        text = narrative(text)
    # The note keeps "## To read" on disk (`stack.cards.to_read` reads that
    # heading): the page translates it, and draws each link as a panel.
    text = translate_heading(text, words(language)["to_read"])
    return render(fields, text, names=names, language=language).body
