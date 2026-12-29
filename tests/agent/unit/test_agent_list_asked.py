"""Stacky's `change_list` call does the change the person asked for, on the items they named.

A scripted model makes the wrong calls that real models made. The bot, the
host API and the family's memory are the real ones. A test reads the lists as
Forgejo holds them.

- Bought or done is a tick. A remove or an add in its place changes nothing.
- A tick of an item the person did not name changes nothing, when they named another.
- A tick of one of several items that fit the person's word changes nothing.
- An item that only looks like a word of the message is never taken for a named one.
- One call puts one entry on the calendar, because a call has one day.
- The corrected call runs, and the family reads no failure.
- A plain add, remove or tick runs as before.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from .home import running_home
from .home_seed import list_page
from .test_agent_list_tool import (  # noqa: F401  (homeserver, memory and stacky are fixtures)
    DATES,
    GROCERIES,
    SEED,
    SOON,
    _asks,
    _open,
    _read_back,
    _ticked,
    homeserver,
    memory,
    stacky,
)

LATER = (date.fromisoformat(SOON) + timedelta(days=5)).isoformat()


PANTRY = "family/lists/pantry.md"
# Items that share the start of a word with others, or with "streich", "bitte" and "Liste".
LOOK_ALIKES = ("Hafermilch", "Milchreis", "Cocktailtomaten", "Tomatenmark", "Äpfel", "Apfelsaft",
               "Toilettenpapier", "Streichkäse", "Bitterschokolade", "Listerine")


@pytest.fixture
async def home(tmp_path, model_server):
    """The home of the list tool's tests, with a list of look-alikes in its memory."""
    seed = {**SEED, PANTRY: list_page("pantry", "Pantry", *LOOK_ALIKES)}
    async with running_home(tmp_path, seed, model_url=model_server.url) as home:
        yield home


def _call(action: str, *items: str, **fields) -> tuple[str, dict]:
    return "change_list", {"action": action, "list": "groceries", "items": list(items), **fields}


def _date(what: str, due: str) -> tuple[str, dict]:
    return _call("add", what, list="calendar", due=due)


def _told_failures(turn: dict) -> list[dict]:
    return [c for c in turn["changes"] if not c["ok"] and not c.get("repaired")]


# ── Bought is a tick ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "Stacky, hak bitte Milch und Pizza Teig ab.",
    "Stacky, Milch und Pizza Teig hab ich.",
    "Milch und Pizza Teig haben wir schon!",
    "Milch und Pizza Teig sind im Wagen",
    "Milch und Pizza Teig gekauft",
    "Stacky, I've got the Milch and the Pizza Teig.",
    "Milch and Pizza Teig are done",
])
@pytest.mark.parametrize("wrong", ["remove", "add"])
async def test_a_wrong_action_for_bought_items_changes_nothing_and_the_tick_runs(
        stacky, memory, model_server, homeserver, wrong, text):  # noqa: F811
    turn = await _asks(stacky, model_server, _call(wrong, "Milch", "Pizza Teig"),
                       _call("tick", "Milch", "Pizza Teig"), text=text)

    assert _ticked(memory) == ["Pizza Teig", "Milch"]
    assert _open(memory) == ["Pizza Käse", "Lisa's Tofu"]
    assert len(memory.new_commits()) == 1 and _told_failures(turn) == []
    assert [c["ok"] for c in turn["changes"]] == [False, True]
    assert homeserver.sent[-1]["body"].startswith("Erledigt.")


async def test_the_refusal_names_the_action_that_was_asked_for(
        stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _call("remove", "Milch"), text="Milch gekauft")

    assert memory.new_commits() == [] and '"action": "tick"' in _read_back(model_server)


async def test_an_unclear_bought_item_is_asked_for_and_not_added(
        stacky, memory, model_server, homeserver):  # noqa: F811
    model_server.calls(_call("add", "Pizza")).calls(_call("tick", "Pizza"))
    await stacky.types("Pizza ist im Wagen")

    said = homeserver.sent[-1]["body"]
    assert "Pizza Käse oder Pizza Teig" in said and "Error" not in said
    assert memory.new_commits() == []


# ── Only what the person named ────────────────────────────────────────────

@pytest.mark.parametrize("action, text", [("tick", "Pizza gekauft"), ("remove", "Streich die Pizza")])
async def test_an_item_nobody_named_stays_when_the_named_ones_are_left_out(
        stacky, memory, model_server, action, text):  # noqa: F811
    await _asks(stacky, model_server, _call(action, "Milch"), text=text)

    assert memory.new_commits() == []
    assert "Pizza Käse" in _read_back(model_server) and "Pizza Teig" in _read_back(model_server)


async def test_after_an_item_nobody_named_only_the_question_is_told(
        stacky, memory, model_server, homeserver):  # noqa: F811
    model_server.calls(_call("tick", "Milch")).calls(_call("tick", "Pizza"))
    await stacky.types("Pizza gekauft")

    said = homeserver.sent[-1]["body"]
    assert "Pizza Käse oder Pizza Teig" in said and "Error" not in said
    assert _ticked(memory) == []


@pytest.mark.parametrize("text, items", [
    pytest.param("Pizza Teig und den Bohnenquark gekauft", ["Pizza Teig", "Lisa's Tofu"], id="another word for it"),
    pytest.param("beide", ["Pizza Käse", "Pizza Teig"], id="an answer that names none"),
    pytest.param("Alles gekauft außer Milch", ["Pizza Käse", "Pizza Teig", "Lisa's Tofu"], id="all but one"),
    pytest.param("Milch gab es nicht, den Bohnenquark hab ich.", ["Lisa's Tofu"], id="one not bought"),
])
async def test_a_tick_that_fits_the_message_in_other_words_runs(
        stacky, memory, model_server, text, items):  # noqa: F811
    await _asks(stacky, model_server, _call("tick", *items), text=text)

    assert sorted(_ticked(memory)) == sorted(items)


@pytest.mark.parametrize("action, text", [("tick", "Pizza gekauft"), ("remove", "Streich die Pizza")])
async def test_one_of_two_items_that_fit_is_not_picked_for_the_person(
        stacky, memory, model_server, homeserver, action, text):  # noqa: F811
    model_server.calls(_call(action, "Pizza Käse")).calls(_call(action, "Pizza"))
    await stacky.types(text)

    said = homeserver.sent[-1]["body"]
    assert "Pizza Käse oder Pizza Teig" in said and "Error" not in said
    assert memory.new_commits() == []


async def test_the_item_said_in_full_is_not_swapped_for_a_longer_one(
        stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _call("add", "Milch", list="pantry"), text="setz Milch auf die Liste")
    await _asks(stacky, model_server, _call("tick", "Hafermilch", list="pantry"), text="Milch gekauft")

    assert _ticked(memory, PANTRY) == [] and "open: Milch." in _read_back(model_server)


@pytest.mark.parametrize("action, item, text", [
    ("tick", "Hafermilch", "Milch gekauft"),
    ("tick", "Cocktailtomaten", "Tomaten gekauft"),
    ("tick", "Äpfel", "Apfel ist im Wagen"),
    ("remove", "Toilettenpapier", "Streich das Klopapier"),
    ("tick", "Toilettenpapier", "Hak bitte das Klopapier ab"),
    ("remove", "Toilettenpapier", "Streich Klopapier von der Liste"),
])
async def test_a_look_alike_of_the_message_does_not_stop_the_right_change(
        stacky, memory, model_server, action, item, text):  # noqa: F811
    turn = await _asks(stacky, model_server, _call(action, item, list="pantry"), text=text)

    assert [c["ok"] for c in turn["changes"]] == [True]
    assert _open(memory, PANTRY) == [i for i in LOOK_ALIKES if i != item]
    assert _ticked(memory, PANTRY) == ([item] if action == "tick" else [])


# ── One day, one entry ────────────────────────────────────────────────────

async def test_several_dates_in_one_call_change_nothing_and_a_call_each_is_right(
        stacky, memory, model_server, homeserver):  # noqa: F811
    turn = await _asks(stacky, model_server,
                       _call("add", "Schulbeginn", "Wandertag", list="calendar", due=SOON),
                       _date("Schulbeginn", SOON), _date("Wandertag", LATER),
                       text="Trag ein: erst Schulbeginn, fünf Tage danach Wandertag")

    assert [i for i in _open(memory, DATES) if "Zahnarzt" not in i] == [
        f"Schulbeginn 📅 {SOON}", f"Wandertag 📅 {LATER}"]
    assert _told_failures(turn) == [] and homeserver.sent[-1]["body"].startswith("Erledigt.")


# ── What stays as it was ──────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "setz Brot auf die Liste", "Milch hab ich, wir brauchen noch Brot", "Ich hab kein Brot gekauft",
    "Es muss noch Brot gekauft werden", "I bought milk, add Brot", "Brot"])
async def test_an_add_that_was_asked_for_adds(stacky, memory, model_server, text):  # noqa: F811
    await _asks(stacky, model_server, _call("add", "Brot"), text=text)

    assert "Brot" in _open(memory)


@pytest.mark.parametrize("item, text", [
    ("Eier", "Brot gekauft, Eier auf die Liste"),
    ("Bananen", "Milch hab ich. Bananen bitte auf die Liste."),
    ("Butter", "Brot hab ich geholt, Butter ist alle"),
    ("Milch", "Die Milch, die ich gestern gekauft habe, ist schon leer"),
    ("Pizza Sauce", "Milch gekauft. Und Pizza Sauce bitte."),
    ("Eggs", "I bought bread, eggs on the list please"),
])
async def test_an_add_next_to_something_bought_adds(stacky, memory, model_server, item, text):  # noqa: F811
    turn = await _asks(stacky, model_server, _call("add", item), text=text)

    assert [c["ok"] for c in turn["changes"]] == [True] and item in _open(memory)


async def test_an_add_without_a_list_next_to_something_bought_runs_once_the_list_is_named(
        stacky, memory, model_server):  # noqa: F811
    turn = await _asks(stacky, model_server, ("change_list", {"action": "add", "items": ["Eier"]}),
                       _call("add", "Eier"), text="Brot gekauft. Und Eier bitte.")

    assert "Eier" in _open(memory) and _told_failures(turn) == []


async def test_a_remove_that_was_asked_for_removes(stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _call("remove", "Milch"), text="streich Milch von der Liste")

    assert "Milch" not in memory.text(GROCERIES)


async def test_a_date_somebody_has_is_added(stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _date("Kino", SOON), text="Kinokarten gekauft, in zehn Tagen")

    assert f"Kino 📅 {SOON}" in _open(memory, DATES)
