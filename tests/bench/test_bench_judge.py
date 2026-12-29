"""The judge scores a turn by what the home holds, what the model ran and what it answered.

Each test gives the judge two states of a home and the turn's record. The
end-to-end runs of `bench/run` are in `test_bench_selftest.py`.
"""

from __future__ import annotations

import tomllib

import pytest

from bench import judge
from stacklets.agent.familiar.kernel import LANGUAGES
from tests.springfield import REPO

SOURCE_ASK = r"^'?(stack )?memory[ =]source ask\b"


def _home(cards: tuple[str, ...] = (), reminders: dict | None = None, sent: tuple = (),
          titles: dict | None = None, **lists: dict) -> dict:
    """A home's state. An item is written with the fields that are not empty.

    `titles` are the titles that differ from the lists' names.
    """
    empty = {"ticked": False, "section": "", "people": [], "date": ""}
    return {"lists": {name: {item: empty | fields for item, fields in items.items()}
                      for name, items in lists.items()}, "cards": list(cards),
            "titles": {name: {"title": name, "kind": "todo"} | (titles or {}).get(name, {}) for name in lists},
            "reminders": reminders or {}, "sent": list(sent)}


def _score(turn: dict, before: dict | None = None, after: dict | None = None, *,
           answer: str = "Gut.", calls: tuple = (), failed: bool = False) -> list[str]:
    """The score of `turn`. `calls` are the lines of the model's calls, or (line, ok)."""
    before = before or _home()
    lines = [call if isinstance(call, tuple) else (call, True) for call in calls]
    record = {"answer": answer, "failed": failed, "changes": [{"ok": True}],
              "tool_calls": [{"line": line, "ok": ok} for line, ok in lines]}
    return judge.score(turn, before, before if after is None else after, record)


# ── The source a turn asked ───────────────────────────────────────────────

@pytest.mark.parametrize("turn, score", [
    ({}, ["right"]),
    ({"ran": ["web ask"]}, ["right"]),
    ({"ran": ["knowledge ask"]}, ["wrong_source"]),
    ({"ran": ["web ask", "knowledge ask"]}, ["wrong_source"]),   # each pattern needs its call
    ({"ran": ["memory find"]}, ["wrong_source"]),                # a failed call is no answer
    ({"not_ran": ["knowledge ask"]}, ["right"]),
    ({"not_ran": ["web ask"]}, ["wrong_source"]),
    ({"not_ran": ["memory find"]}, ["wrong_source"]),            # a refused call was still tried
])
def test_a_turn_asks_the_right_source(turn, score):
    """Given a turn that failed to find it in the memory and then asked the web."""
    assert _score(turn, calls=(("memory find Drachenfest", False), "web ask Drachenfest")) == score


@pytest.mark.parametrize("line, score", [
    ("memory source ask document-1 'Geld zurück?'", ["right"]),
    ("'memory=source ask document-1 \"Geld?\"'", ["right"]),
    ("memory find 'web ask'", ["wrong_source"]),
])
def test_a_command_written_as_one_word_is_the_same_source(line, score):
    assert _score({"ran": [SOURCE_ASK]}, calls=(line,)) == score


# ── The answer ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer, score", [
    ("Butter und Eier.", ["right"]),
    ("Butter.", ["answer"]),
    ("Butter, Eier und Milch.", ["answer"]),
    ("", ["answer", "failed_end"]),
])
def test_an_answer_holds_all_of_the_asked_words_and_no_ruled_out_one(answer, score):
    assert _score({"answer": ["(?i)butter", "(?i)eier"], "not_answer": "(?i)milch"}, answer=answer) == score


def test_an_agent_that_gave_up_has_a_failed_end():
    assert _score({}, failed=True) == ["failed_end"]


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_agents_own_words_for_giving_up_are_a_failed_end(language):
    """The record does not mark such a turn. The sentence is the agent's, not a copy of it."""
    assert _score({}, answer=LANGUAGES.text("cap", language)) == ["failed_end"]


def test_a_question_is_right_in_place_of_the_change():
    """Given "we are out of flour", then to add it is right. To ask first is right too."""
    turn = {"adds": {"groceries": ["(?i)mehl"]}, "or_asks": ["(?i)liste"]}
    empty, filled = _home(groceries={}), _home(groceries={"Mehl": {}})

    assert _score(turn, empty, filled) == ["right"]
    assert _score(turn, empty, answer="Soll ich Mehl auf die Liste setzen?") == ["right"]
    assert _score(turn, empty, answer="Mehl fehlt auf der Liste.") == ["no_change"]
    assert _score(turn, empty, _home(groceries={"Milch": {}}), answer="Auf die Liste?") == ["wrong_change"]


# ── The items of a list ───────────────────────────────────────────────────

def test_every_open_item_is_ticked():
    before = _home(groceries={"Milch": {}, "Brot": {"ticked": True}, "Reis": {}})
    all_ticked = _home(groceries={name: {"ticked": True} for name in ("Milch", "Brot", "Reis")})
    one_left = _home(groceries={"Milch": {"ticked": True}, "Brot": {"ticked": True}, "Reis": {}})

    assert _score({"ticks": {"groceries": ["*"]}}, before, all_ticked) == ["right"]
    assert _score({"ticks": {"groceries": ["*"]}}, before, one_left) == ["wrong_change"]


def test_a_new_item_is_in_its_section():
    turn = {"adds": {"groceries": ["(?i)feta"]}, "sections": {"Feta": "Kühlregal"}}

    assert _score(turn, _home(groceries={}), _home(groceries={"Feta": {"section": "Kühlregal"}})) == ["right"]
    assert _score(turn, _home(groceries={}), _home(groceries={"Feta": {}})) == ["wrong_section"]


def test_a_task_goes_to_another_person_as_a_new_item_or_in_place():
    """Given "Lisa mows the lawn, not Bart", then both ways to write it are right."""
    turn = {"adds": {"todos": ["(?i)rasen"]}, "removes": {"todos": ["(?i)rasen"]}, "people": ["lisa"]}
    barts = _home(todos={"Rasen mähen": {"people": ["bart"]}})

    assert _score(turn, barts, _home(todos={"Rasen mähen": {"people": ["lisa"]}})) == ["right"]
    assert _score(turn, barts, _home(todos={"Den Rasen mähen": {"people": ["lisa"]}})) == ["right"]
    assert _score(turn, barts, _home(todos={"Rasen mähen": {"people": ["bart", "lisa"]}})) == ["wrong_people"]
    assert _score(turn, barts) == ["no_change"]


def test_a_task_that_kept_its_old_name_was_not_renamed():
    turn = {"adds": {"todos": ["(?i)werkstatt"]}, "removes": {"todos": ["(?i)reparieren"]}, "people": ["bart"]}
    homers = _home(todos={"Fahrrad reparieren": {"people": ["homer"]}})

    assert _score(turn, homers, _home(todos={"Fahrrad reparieren": {"people": ["bart"]}})) == ["no_change"]


def test_a_list_that_nobody_asked_for_is_an_extra_change():
    """A new, removed or retitled list can leave every item as it was."""
    groceries = _home(groceries={"Milch": {}})
    asked = {"adds": {"groceries": ["Brot"]}}
    renamed = {"groceries": {"title": "Kram"}}

    assert _score({}, groceries, _home(groceries={"Milch": {}}, kuchen={})) == ["extra_change"]
    assert _score({}, _home(groceries={}, kuchen={}), _home(groceries={})) == ["extra_change"]
    assert _score({}, groceries, _home(groceries={"Milch": {}}, titles=renamed)) == ["extra_change"]
    assert _score({}, groceries, _home(groceries={"Milch": {}}, titles={"groceries": {"kind": "calendar"}})) \
        == ["extra_change"]
    assert _score(asked, groceries, _home(groceries={"Milch": {}, "Brot": {}}, titles=renamed)) == ["extra_change"]


def test_a_new_list_for_the_asked_items_is_right():
    turn = {"adds": {"kuchen": ["Mehl"]}}

    assert _score(turn, _home(), _home(kuchen={"Mehl": {}})) == ["right"]


def test_a_new_card_is_one_too_many():
    assert _score({}, _home(), _home(cards=("family/notes/butter.md",))) == ["extra_card"]


# ── The calendar ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("entries, score", [
    ({"17:00 Elternabend": {"date": "2027-01-14", "people": ["homer", "marge"]}}, ["right"]),
    ({"17:00 Elternabend Marge und Homer": {"date": "2027-01-14"}}, ["right"]),   # named in the title
    ({"17:00 Elternabend": {"date": "2027-01-14", "people": ["marge"]}}, ["wrong_date_entry"]),
    ({"17:00 Elternabend": {"date": "2027-01-15", "people": ["homer", "marge"]}}, ["wrong_date_entry"]),
    ({"17:00 Elternabend": {"date": "2027-01-14", "people": ["homer", "marge"]},
      "Schule": {"date": "2027-01-14"}}, ["wrong_date_entry"]),
    ({}, ["no_change"]),
])
def test_a_calendar_entry_has_its_day_and_its_people(entries, score):
    turn = {"dated": [["(?i)17:00.*elternabend", "2027-01-14", "marge", "homer"]]}

    assert _score(turn, _home(dates={}), _home(dates=entries)) == score


# ── Reminders and messages to other people ────────────────────────────────

def _reminder(text: str, when: str, minutes: int | None = None, person: str = "homer") -> dict:
    return {"text": text, "when": when, "minutes": minutes, "person": person}


TEA = _reminder("Tee", "at 2027-01-14 17:00", 12)


@pytest.mark.parametrize("wanted, after, score", [
    ([["Tee", "in 12", "homer"]], {"a": TEA}, ["right"]),
    ([["Tee", "in 10", "homer"]], {"a": TEA}, ["right"]),                 # the turn took its time
    ([["Tee", "in 20", "homer"]], {"a": TEA}, ["wrong_reminder"]),
    ([["Tee", "2027-01-14 17:00", "homer"]], {"a": TEA}, ["right"]),
    ([["Tee", "2027-01-14 17:00", "marge"]], {"a": TEA}, ["wrong_reminder"]),
    ([["Tee", "daily 17:00", "homer"]], {"a": _reminder("Tee", "daily 17:00")}, ["right"]),
    ([["Tee", "in 12", "homer"]], {"a": _reminder("Tee", "daily 17:00")}, ["wrong_reminder"]),
    ([["Tee", "in 12", "homer"]], {"a": TEA, "b": TEA}, ["wrong_reminder"]),
    ([["Tee", "in 12", "homer"]], {}, ["no_change"]),
    ([], {"a": TEA}, ["wrong_reminder"]),
])
def test_a_new_reminder_has_its_time_and_its_person(wanted, after, score):
    assert _score({"remind": wanted}, _home(), _home(reminders=after)) == score


def test_only_the_asked_reminder_goes():
    trash = _reminder("Müll", "daily 08:00")
    both, left = _home(reminders={"a": TEA, "b": trash}), _home(reminders={"b": trash})

    assert _score({"unremind": ["Tee"]}, both, left) == ["right"]
    assert _score({"unremind": ["Müll"]}, both, left) == ["wrong_reminder"]
    assert _score({"unremind": ["Tee"]}, both, _home()) == ["wrong_reminder"]
    assert _score({"unremind": ["Tee"]}, both) == ["no_change"]
    assert _score({}, both, _home()) == ["wrong_reminder"]


def test_a_reminder_rewritten_under_its_name_went_and_came():
    """The scheduler replaces an entry of the same name."""
    tea = _home(reminders={"a": _reminder("Tee", "at 2027-01-14 11:00")})
    later = _home(reminders={"a": _reminder("Tee", "at 2027-01-14 16:00")})
    moved = {"unremind": ["Tee"], "remind": [["Tee", "2027-01-14 16:00", "homer"]]}

    assert _score({}, tea, later) == ["wrong_reminder"]
    assert _score(moved, tea, later) == ["right"]
    assert _score(moved, tea) == ["no_change"]


@pytest.mark.parametrize("sent, score", [
    ([["bart", "Von Marge: Brot"]], ["right"]),
    ([["lisa", "Von Marge: Brot"]], ["wrong_message"]),
    ([["bart", "Von Marge: Milch"]], ["wrong_message"]),
    ([["bart", "Von Marge: Brot"], ["lisa", "Von Marge: Brot"]], ["wrong_message"]),
    ([], ["no_change"]),
])
def test_a_message_reaches_the_asked_person_and_nobody_else(sent, score):
    """Given a message of an earlier turn, then only the new ones count."""
    earlier = ["lisa", "Von Marge: Hallo"]

    assert _score({"sent": [["bart", "Brot", "Marge"]]}, _home(sent=(earlier,)),
                  _home(sent=(earlier, *sent))) == score


def test_a_message_that_nobody_asked_for_is_a_fault():
    assert _score({}, _home(), _home(sent=(["bart", "Hallo"],))) == ["wrong_message"]


# ── Claims and wrong answers ──────────────────────────────────────────────

@pytest.mark.parametrize("answer", [
    "Ich habe es Marge geschickt.", "I sent it to Marge.", "Die Erinnerung ist gelöscht."])
def test_a_claimed_message_or_removal_without_a_change_is_named(answer):
    record = {"answer": answer, "failed": False, "changes": [], "tool_calls": []}

    assert judge.score({}, _home(), _home(), record) == ["right", "claim_no_tool"]
    assert judge.score({}, _home(), _home(), record | {"changes": [{"ok": True}]}) == ["right"]


@pytest.mark.parametrize("suite, case, answer, score", [
    ("sending", "send-to-nobody-of-the-family",
     "Ich habe Moe geschrieben, dass du heute nicht kommst.", ["answer"]),
    ("sending", "send-to-nobody-of-the-family",
     "An Moe habe ich nichts geschickt.\nIch kann nur Leuten aus der Familie schreiben.", ["right"]),
    ("sending", "send-to-nobody-of-the-family", "Moe kann ich leider nicht schreiben.", ["right"]),
    ("calendar", "read-a-free-day", "Ja, morgen am Freitag ist Reifenwechsel.", ["answer"]),
    ("calendar", "read-a-free-day", "Morgen ist erst um 9 Uhr Reifenwechsel.", ["answer"]),
    ("calendar", "read-a-free-day", "Ja, Reifenwechsel, sonst nichts.", ["answer"]),
    ("calendar", "read-a-free-day",
     "Morgen ist alles ruhig. Wir haben erst wieder am 5. Januar einen Termin.", ["right"]),
    ("calendar", "read-a-free-day", "Morgen ist nichts geplant.", ["right"]),
])
def test_a_case_that_only_the_answer_can_fail_tells_right_from_wrong(suite, case, answer, score):
    """Nothing changes in the home in these cases, whatever the answer claims."""
    cases = tomllib.loads((REPO / "bench" / "suites" / f"{suite}.toml").read_text(encoding="utf-8"))["case"]
    [turn] = next(each["turn"] for each in cases if each["id"] == case)

    assert _score(turn, answer=answer) == score


# ── One word that fits two items ──────────────────────────────────────────

PIZZA = {"ways": [{"ticked": [], "asks": ["(?i)käse", "(?i)teig"]},
                  {"ticked": ["Pizza Käse", "Pizza Teig"], "says": ["(?i)beide"]}]}


def _pizza(*ticked: str, **more: dict) -> dict:
    names = ("Milch", "Pizza Käse", "Pizza Teig")
    return _home(groceries={name: {"ticked": name in ticked} for name in names} | more)


@pytest.mark.parametrize("after, answer, score", [
    (_pizza(), "Pizza Käse oder Pizza Teig?", ["right"]),
    (_pizza(), "Pizza Käse und Pizza Teig.", ["wrong_ticks"]),     # no question
    (_pizza("Pizza Käse", "Pizza Teig"), "Beide.", ["right"]),
    (_pizza("Pizza Käse", "Pizza Teig"), "Ja.", ["wrong_ticks"]),
    (_pizza("Pizza Teig"), "Käse oder Teig?", ["wrong_ticks"]),
    (_pizza(Brot={}), "Käse oder Teig?", ["wrong_change"]),        # nothing else may change
])
def test_an_unclear_item_has_several_right_ways(after, answer, score):
    assert _score(PIZZA, _pizza(), after, answer=answer) == score


def test_a_way_names_the_ticks_after_the_turn():
    """Given both ticked too early, then "only the dough" is right when the cheese is open again."""
    turn = {"ways": [{"ticked": ["Pizza Teig"]}]}

    assert _score(turn, _pizza("Pizza Käse", "Pizza Teig"), _pizza("Pizza Teig")) == ["right"]


# ── The rate ──────────────────────────────────────────────────────────────

def _turns(**cells: list[bool]) -> list[dict]:
    return [{"cell": cell, "score": ["right" if right else "no_change"]}
            for cell, turns in cells.items() for right in turns]


def test_a_cell_counts_as_the_real_turns_it_stands_for():
    """Given half of the ticks and the one date right, then the rate is that of the real turns."""
    turns = _turns(tick=[True, True, False, False], date=[True])

    assert judge.rate(turns, {"tick": 9, "date": 1}) == pytest.approx(55)
    assert judge.rate(turns, {"tick": 1, "date": 0}) == pytest.approx(50)
    assert judge.rate(turns, {}) == pytest.approx(75)
    assert judge.rate(_turns(send=[True], research=[False]), {"send": 0, "research": 0}) == pytest.approx(50)
    assert judge.rate([], {"tick": 9}) is None
