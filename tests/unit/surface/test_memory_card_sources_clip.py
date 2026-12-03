"""A note's card page clips a long quote under Sources and offers "Show all".

A note shows its text, then `## Sources` with the message as sent. A long
message would repeat the whole text below the card's own, so the page
wraps it as a clipped quote with a "Show all" button that its script
turns on. A short quote, and a card with no text of its own (the quote is
all it has), show in full. Without the script nothing is clipped.

Driven through the tools server's FastAPI app (the Browser DSL) over
memory's test instance, a real curator over a bare repository.
"""

from __future__ import annotations

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .conftest import tools_server
from .dsl import Browser

CARDS_PORT = tools_server("access").CARDS_PORT

LONG_ID, SHORT_ID, BARE_ID, REPLY_ID = ("note-c1c1c1c1c1", "note-c2c2c2c2c2", "note-c3c3c3c3c3",
                                        "note-c4c4c4c4c4")
LONG_QUOTE = " ".join(["The grill needs charcoal, lighter fluid and a new brush."] * 11)  # about 600 characters
SHORT_QUOTE = "Buy charcoal."


def _note(card_id: str, slug: str, text: str, quote: str) -> dict[str, str]:
    body = f"{text}\n\n" if text else ""
    return {f"family/notes/2026/12/{slug}.md": (
        f"---\ntype: note\ncard_id: {card_id}\ntitle: {slug}\ndate: \"2026-12-01\"\n---\n\n"
        f"# {slug}\n\n{body}## Sources\n\n> {quote}\n")}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("sources-clip"), VAULT) as running:
        running.edited_in_forgejo(
            {**_note(LONG_ID, "long", "Grill list, tidied.", LONG_QUOTE),
             **_note(SHORT_ID, "short", "Grill list, tidied.", SHORT_QUOTE),
             **_note(BARE_ID, "bare", "", LONG_QUOTE),
             **_note(REPLY_ID, "reply", "Mail, tidied.", f"Hi\n> > {LONG_QUOTE}\n> thanks, see below")},
            by="homer", subject="capture: Notes", committer="archivist-bot")
        yield running


def card(memory, monkeypatch, card_id: str, *, language: str = "en"):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    browser = Browser(tools_server("server").app, listener=CARDS_PORT, host="127.0.0.1:42002",
                      language=language)
    page = browser.opens(f"/card/{card_id}")
    assert page.status == 200, page
    return page


def test_a_long_quote_under_sources_is_clipped_with_show_all(memory, monkeypatch):
    """Given a note whose quote runs to about 600 characters, when its
    page opens, then the quote is a clipped one that offers "Show all"."""
    page = card(memory, monkeypatch, LONG_ID)
    assert page.attributes("quoteclip", "data-more") == ["Show all"]
    assert page.attributes("quoteclip", "data-less") == ["Show less"]


def test_the_words_follow_the_language(memory, monkeypatch):
    page = card(memory, monkeypatch, LONG_ID, language="de")
    assert page.attributes("quoteclip", "data-more") == ["Alle anzeigen"]
    assert page.attributes("quoteclip", "data-less") == ["Weniger anzeigen"]


def test_a_short_quote_shows_in_full(memory, monkeypatch):
    assert card(memory, monkeypatch, SHORT_ID).attributes("quoteclip", "data-more") == []


def test_a_card_with_no_text_of_its_own_shows_its_quote_in_full(memory, monkeypatch):
    assert card(memory, monkeypatch, BARE_ID).attributes("quoteclip", "data-more") == []


def test_a_quote_that_holds_a_quoted_reply_is_wrapped_whole(memory, monkeypatch):
    """Given a message with a quoted earlier mail inside it, when its page
    opens, then one clipped quote holds all of it, "thanks, see below"
    included, and the markup stays balanced."""
    page = card(memory, monkeypatch, REPLY_ID)
    assert page.attributes("quoteclip", "data-more") == ["Show all"]
    assert "thanks, see below" in page.within("class", "quoteclip").text
    assert page.body.count("<blockquote") == page.body.count("</blockquote>")
    assert page.body.count("<div") == page.body.count("</div>")
