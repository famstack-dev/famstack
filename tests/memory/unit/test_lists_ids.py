"""A tick and an untick by handle through the curator's lists API: exactly the items that were chosen.

Each test takes its handles from the answer to an unclear name, as a client does. It then sends them
back in `ids` and reads the list as Forgejo holds it.
"""

from __future__ import annotations

import pytest

from stack.memory import Refused
from tests.memory.unit.dsl import commit
from tests.memory.unit.instance import TOKEN, curator_serving

from .test_lists_verbs import (  # noqa: F401
    DATES,
    GROCERIES,
    PHARMACY,
    _lines,
    _Overtaken,
    _page,
    _sends,
    memory_with,
)

PIZZAS = ("Milch", "Pizza Käse", "Pizza Teig")


def _handles(memory, name: str = "Pizza", *, action: str = "tick", on: str = "groceries") -> dict[str, str]:
    """The handle of each choice that the unclear `name` has, by the choice's label."""
    answer = _sends(memory.curator, action, list=on, items=[name])
    return {choice.get("label", choice["name"]): choice["id"] for choice in answer["ambiguous"][name]}


def _states(answer: dict) -> list[tuple[str, str, str]]:
    return [(change["item"], change["was"], change["now"]) for change in answer["changes"]]


# ── The chosen items, and no other ────────────────────────────────────────

def test_the_chosen_item_alone_is_ticked(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS), _page(PHARMACY, "Pizza Teig"))

    answer = _sends(memory.curator, "tick", list="groceries", ids=[_handles(memory)["Pizza Teig"]])

    assert _lines(memory) == ["Milch", "Pizza Käse", "x Pizza Teig"] and _lines(memory, PHARMACY) == ["Pizza Teig"]
    assert answer["changes"] == [
        {"item": "Pizza Teig", "list": "groceries", "section": "", "was": "open", "now": "ticked"}]
    assert answer["said"] == "ticked off Pizza Teig on Groceries"
    assert memory.new_commits() == [commit(by="homer", saying="chore(lists): homer ticked off Pizza Teig on Groceries")]


def test_both_chosen_items_are_ticked_in_one_commit(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))

    _sends(memory.curator, "tick", list="groceries", ids=list(_handles(memory).values()))

    assert _lines(memory) == ["Milch", "x Pizza Käse", "x Pizza Teig"] and len(memory.new_commits()) == 1


def test_an_untick_opens_the_chosen_item_by_the_handle_it_had_before_the_tick(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    handles = _handles(memory)
    _sends(memory.curator, "tick", list="groceries", ids=list(handles.values()))

    answer = _sends(memory.curator, "untick", list="groceries", ids=[handles["Pizza Käse"]])

    assert _lines(memory) == ["Milch", "Pizza Käse", "x Pizza Teig"]
    assert _states(answer) == [("Pizza Käse", "ticked", "open")]


def test_one_of_two_items_with_the_same_name_is_ticked_in_its_section(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "## Kühlregal", "Milch", "## Vorrat", "Milch"))

    _sends(memory.curator, "tick", list="groceries", ids=[_handles(memory, "Milch")["Milch (Vorrat)"]])

    assert _lines(memory) == ["Milch", "x Milch"]


def test_a_chosen_date_is_ticked_on_the_calendar(memory_with):  # noqa: F811
    memory = memory_with(_page(DATES, "17:00 Turnen Bart", "18:00 Turnen Lisa", kind="calendar"))
    handles = _handles(memory, "Turnen", on="calendar")

    _sends(memory.curator, "tick", list="calendar", ids=[handles["18:00 Turnen Lisa"]])

    assert _lines(memory, DATES) == ["17:00 Turnen Bart", "x 18:00 Turnen Lisa"]


# ── The same request again ────────────────────────────────────────────────

def test_a_replay_writes_nothing_and_says_that_the_item_is_ticked(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    request = {"list": "groceries", "ids": [_handles(memory)["Pizza Teig"]]}
    _sends(memory.curator, "tick", **request)
    written = memory.text(GROCERIES)

    answer = _sends(memory.curator, "tick", **request)

    assert _states(answer) == [("Pizza Teig", "ticked", "ticked")] and answer["changes"][0]["reason"] == "already"
    assert answer["after"][0]["changed"] is False
    assert memory.text(GROCERIES) == written and len(memory.new_commits()) == 1


def test_a_handle_that_was_ticked_already_leaves_the_other_one_to_change(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    handles = _handles(memory)
    _sends(memory.curator, "tick", list="groceries", ids=[handles["Pizza Käse"]])

    answer = _sends(memory.curator, "tick", list="groceries", ids=list(handles.values()))

    assert _states(answer) == [("Pizza Käse", "ticked", "ticked"), ("Pizza Teig", "open", "ticked")]


def test_a_handle_that_is_sent_twice_is_one_item(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))

    answer = _sends(memory.curator, "tick", list="groceries", ids=[_handles(memory)["Pizza Teig"]] * 2)

    assert _states(answer) == [("Pizza Teig", "open", "ticked")]


def test_an_item_written_twice_is_ticked_twice_so_a_replay_has_nothing_to_do(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS, "Pizza Teig"))
    request = {"list": "groceries", "ids": [_handles(memory)["Pizza Teig"]]}

    _sends(memory.curator, "tick", **request)
    answer = _sends(memory.curator, "tick", **request)

    assert _lines(memory) == ["Milch", "Pizza Käse", "x Pizza Teig", "x Pizza Teig"]
    assert _states(answer) == [("Pizza Teig", "ticked", "ticked")] and len(memory.new_commits()) == 1


def test_the_open_line_is_ticked_before_an_older_ticked_one_of_the_same_item(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "x Pizza Teig", *PIZZAS))

    answer = _sends(memory.curator, "tick", list="groceries", ids=[_handles(memory)["Pizza Teig"]])

    assert _lines(memory) == ["x Pizza Teig", "Milch", "Pizza Käse", "x Pizza Teig"]
    assert _states(answer) == [("Pizza Teig", "open", "ticked")]


# ── An item that is not there any more ────────────────────────────────────

@pytest.mark.parametrize("now", [
    pytest.param(["Milch", "Pizza Käse", "Pizza Teig 2x"], id="edited"),
    pytest.param(["Milch", "Pizza Käse"], id="removed"),
    pytest.param(["Milch", "Pizza Käse", "## Kühlregal", "Pizza Teig"], id="in another section"),
])
def test_a_stale_handle_changes_nothing_also_not_the_other_chosen_item(memory_with, now):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    handles = _handles(memory)
    memory.edited_in_forgejo(_page(GROCERIES, *now))

    answer = _sends(memory.curator, "tick", list="groceries", ids=list(handles.values()))

    assert answer["not_found"] == [handles["Pizza Teig"]] and "changes" not in answer
    assert len(memory.new_commits()) == 1, "the edit in Forgejo"
    assert handles["Pizza Teig"] not in answer["said"] and "Open items: Milch; Pizza Käse" in answer["said"]


# ── A list that changed in between ────────────────────────────────────────

def test_the_second_try_ticks_the_same_handles_and_nothing_else(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    handle = _handles(memory)["Pizza Teig"]

    with curator_serving(_Overtaken(memory, "Pizza Teig Bio", *PIZZAS), TOKEN) as url:
        answer = _sends(url, "tick", list="groceries", ids=[handle])

    assert _lines(memory) == ["Pizza Teig Bio", "Milch", "Pizza Käse", "x Pizza Teig"]
    assert _states(answer) == [("Pizza Teig", "open", "ticked")]


def test_the_second_try_changes_nothing_when_a_chosen_item_is_gone(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    handles = _handles(memory)

    with curator_serving(_Overtaken(memory, "Milch", "Pizza Käse", "Pizza Teig 2x"), TOKEN) as url:
        answer = _sends(url, "tick", list="groceries", ids=list(handles.values()))

    assert answer["not_found"] == [handles["Pizza Teig"]] and "changes" not in answer
    assert _lines(memory) == ["Milch", "Pizza Käse", "Pizza Teig 2x"] and len(memory.new_commits()) == 1


def test_the_second_try_writes_nothing_when_someone_ticked_the_item_meanwhile(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *PIZZAS))
    handle = _handles(memory)["Pizza Teig"]

    with curator_serving(_Overtaken(memory, "Milch", "Pizza Käse", "x Pizza Teig"), TOKEN) as url:
        answer = _sends(url, "tick", list="groceries", ids=[handle])

    assert _states(answer) == [("Pizza Teig", "ticked", "ticked")] and len(memory.new_commits()) == 1


# ── What does not go with handles ─────────────────────────────────────────

@pytest.mark.parametrize("action, fields", [
    ("tick", {"list": "groceries", "all": True}),
    ("tick", {"list": "groceries", "all": True, "ids": []}),
    ("tick", {"list": "groceries", "all": True, "ids": [""]}),
    ("tick", {"list": "groceries", "except": ["Milch"]}),
    ("tick", {"list": "groceries", "items": ["Milch"]}),
    ("tick", {"list": "groceries", "items": ["Milch"], "ids": []}),
    ("tick", {"words": ["groceries", "Milch"]}),
    ("tick", {}),
    ("tick", {"list": " "}),
    ("tick", {"list": "groceries", "ids": []}),
    ("untick", {"list": "groceries", "ids": ["", "3fa2c1d0"]}),
    ("tick", {"list": "groceries", "ids": "3fa2c1d0"}),
    ("add", {"list": "groceries"}),
    ("add", {"list": "groceries", "items": ["Brot"]}),
    ("move", {"list": "groceries", "to_list": "pharmacy"}),
    ("remove", {"list": "groceries"}),
])
def test_a_request_that_mixes_handles_with_another_choice_is_refused(memory_with, action, fields):  # noqa: F811
    """`ids` has the handle of an open item, unless the case sets it."""
    memory = memory_with(_page(GROCERIES, *PIZZAS), _page(PHARMACY))
    handle = _handles(memory)["Pizza Teig"]

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, action, **{"ids": [handle], **fields})

    assert (refused.value.status, refused.value.reason) == (422, "bad_request") and "`ids`" in str(refused.value)
    assert "there is no field" not in str(refused.value)
    assert memory.new_commits() == []
