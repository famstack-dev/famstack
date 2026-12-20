"""A list change's commit subject: the words of a short answer, a count for a long one."""

from __future__ import annotations

from stack.cards.commits import commit_subject
from stack.cards.list_edit import KIND, change_subject, ticked


def test_a_short_answer_is_the_subject():
    assert change_subject("marge", "family/lists/e.md", "added Joghurt to Einkaufsliste") \
        == ("marge added Joghurt to Einkaufsliste", "")


def test_a_long_answer_is_counted_and_moves_whole_to_the_body():
    said = "ticked off " + "; ".join(f"Item number {n}" for n in range(1, 9)) + " on Einkaufsliste"

    subject, body = change_subject("marge", "family/lists/e.md", said)

    assert subject == "marge ticked off 8 items on Einkaufsliste"
    assert body == said


def test_a_move_is_counted_with_both_lists():
    said = "moved " + "; ".join(f"Item number {n}" for n in range(1, 6)) \
        + " from Einkaufsliste to Wochenmarkt"

    assert change_subject("lisa", "p.md", said)[0] == "lisa moved 5 items from Einkaufsliste to Wochenmarkt"


def test_a_tick_subject_reads_back_as_who_and_the_items():
    subject, _ = change_subject("marge", "family/lists/g.md", "ticked off Bananas; Milk on Groceries")

    assert ticked(commit_subject(KIND, subject)) == ("marge", ["Bananas", "Milk"])


def test_a_subject_of_another_change_is_no_tick():
    subject, _ = change_subject("marge", "family/lists/g.md", "reopened Milk on Groceries")

    assert ticked(commit_subject(KIND, subject)) is None
