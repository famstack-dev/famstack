"""Stacky's profile says how a question about a document is asked.

`stack memory source ask` answers the question it gets. A list of search words
gives it another question, and its answer then carries a page and a link for
something nobody asked. The tests read the example and the rules in the profile,
because the wording is the behavior.
"""

from __future__ import annotations

import re

from .paths import STACKY

COMMAND = "memory source ask"


def _rules() -> list[str]:
    return (STACKY / "AGENTS.md").read_text(encoding="utf-8").splitlines()


def _rule(*words: str) -> str:
    return next(rule for rule in _rules() if all(word in rule for word in words))


def test_the_example_passes_a_whole_question():
    asked = re.search(rf'{COMMAND} <its id> "([^"<]+)"', "\n".join(_rules()))

    assert asked, "the profile shows no question to a document"
    assert asked[1].endswith("?") and len(asked[1].split()) > 5
    assert "never" in _rule("search words", "question")


def test_a_document_is_asked_once_for_each_question():
    assert "once" in _rule("one document", "one question")
    assert "other words" in _rule("I found no answer to that")


def test_a_document_the_wider_search_finds_is_asked_too():
    """Given the search without a kind, then a document goes on to the question.
    Only a mail or a note is read as its card."""
    assert COMMAND in _rule("wider word", "a document")
    assert "memory card <id>" in _rule("a mail or a note")


def test_a_question_about_terms_goes_to_the_memory_before_any_other_command():
    """A web search does not know the family's own contract."""
    terms = _rule("before any other command")

    assert "memory find" in terms
    assert _rules().index(terms) < _rules().index(_rule("before any search of the internet"))
    assert "not for terms" in _rule("a command of mine whose help answers")


def test_a_document_that_does_not_answer_ends_the_search_in_it():
    assert "I stop" in _rule("I found no answer to that")


def test_the_price_of_a_travel_card_is_a_question_about_terms():
    """A price sounds like news, and the web search then answers from strangers."""
    terms = next(rule for rule in _rules() if rule.startswith("  terms:"))

    assert "a price" in terms and "travel card" in terms and "subscription" in terms
    assert "no terms" in _rule("something current no other command")


def test_no_answer_is_told_as_what_the_reading_found():
    """One reading can miss an answer. That the document does not say it is then more than anybody knows.
    The rule does not repeat the English sentence, because the agent then answers a German question with it."""
    said = _rule("I found no answer to that").split("->")[1]

    assert "same sentence in their language" in said and "<title>" in said
    assert "does not say" not in said and "I found" not in said
