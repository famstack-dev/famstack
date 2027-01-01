"""Every case of the bench runs on one fixed day, whatever the real clock says.

A dated case once passed or failed with the weekday of the run. These tests
read the day in the home's calendar and in the message that the model gets.
They also read it in the printed report.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from tests.agent.unit.paths import MODEL

from .test_bench_selftest import _bench, _cases, _result, _run, model  # noqa: F401

DATED = """
    [[case]]
    id = "dentist"
    dates = [["10:00 Reifenwechsel", "{tomorrow}", "homer"]]
    turn = [{ as = "homer", say = "Was ist {in3_weekday}?", answer = ["Nichts"] }]
    """
SHOW = ("stack", {"args": ["memory", "list", "show", "dates"]})


def _seen(model, cases: str, results, *args: str) -> tuple[str, str, str]:  # noqa: F811
    """What one run of `DATED` gave: the message to the model, the calendar it read, the print."""
    model.calls(SHOW).answers("Nichts.")
    printed = _run(model, "--cases", cases, "--results", str(results), *args)
    messages = model.requests[-1]["messages"]
    [asked] = [m["content"] for m in messages if m["role"] == "user"]
    [calendar] = [m["content"] for m in messages if m["role"] == "tool"]
    return json.dumps(asked, ensure_ascii=False), calendar, printed


def test_two_runs_at_different_times_see_the_same_day(model, tmp_path):  # noqa: F811
    """Given two runs at different real times, then the home and the turn are the same.

    The real year is in neither, because nothing in them comes from the real clock.
    """
    cases = _cases(tmp_path / "cases", DATED)

    asked, calendar, printed = _seen(model, cases, tmp_path / "one")
    again = _seen(model, cases, tmp_path / "two")

    assert (asked, calendar) == again[:2]
    assert "Sent Wednesday, 2035-01-03 09:00 (UTC)" in asked
    assert "Was ist Samstag?" in asked and "Thu 2035-01-04 (tomorrow)" in asked
    assert "Reifenwechsel" in calendar and "tomorrow" in calendar
    assert str(datetime.now(timezone.utc).year) not in asked + calendar
    assert "Wednesday, 2035-01-03" in printed
    assert _result(tmp_path / "one")["today"] == "2035-01-03"


def test_the_day_of_the_option_is_used(model, tmp_path):  # noqa: F811
    asked, calendar, printed = _seen(model, _cases(tmp_path / "cases", DATED), tmp_path / "now",
                                     "--today", "2027-01-08")

    assert "Fri 2027-01-08 (today), Sat 2027-01-09 (tomorrow)" in asked
    assert "Was ist Montag?" in asked and "tomorrow" in calendar
    assert "Friday, 2027-01-08" in printed


def test_an_answer_to_stackys_question_counts_on_the_fixed_day(model, tmp_path):  # noqa: F811
    """Given a question of Stacky in the family room, then the next message needs no name.

    The time between the two is counted on the clock of the messages.
    """
    cases = _cases(tmp_path / "cases", """
        [[case]]
        id = "which"
        [[case.turn]]
        as = "homer"
        room = "family"
        say = "Stacky, was fehlt?"
        answer = ["[?]"]
        [[case.turn]]
        as = "homer"
        room = "family"
        say = "Die Einkaufsliste"
        after_asked = true
        answer = ["Nichts"]
        """)
    model.answers("Welche Liste?").answers("Nichts.")

    _run(model, "--cases", cases)

    assert [turn["score"] for turn in _result(tmp_path / "cases" / "results")["turns"]] == [
        ["right"], ["right"]]


@pytest.mark.parametrize("today", ["tomorrow", "2027-02-30", ""])
def test_a_day_that_is_none_is_refused(tmp_path, today):
    done = _bench("lists", "--url", "http://127.0.0.1:1/v1", "--model", MODEL,
                  "--results", str(tmp_path), "--today", today)

    assert done.returncode == 2 and "--today" in done.stderr
    assert list(tmp_path.iterdir()) == []
