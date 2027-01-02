"""Stacky adds and moves list items with `change_list`, as requests to the lists API.

The bot is loaded as the bot runner loads it. A scripted model makes the calls, and the lists API of
memory's test instance answers them. A test reads the family's lists as Forgejo holds them. It also
reads the model's input and the turn's record.
"""

from __future__ import annotations

import re

import pytest

from .home import running_home
from .home_seed import list_page
from .test_agent_list_tool import (  # noqa: F401
    DATES,
    FROZEN,
    GROCERIES,
    SEED,
    SOON,
    _asks,
    _open,
    _read_back,
    _ticked,
    home,
    homeserver,
    memory,
    stacky,
)


def _call(action: str, *items: str, **fields) -> tuple[str, dict]:
    return "change_list", {"action": action, "items": list(items), **fields}


def _record(turn: dict) -> list[tuple[str, bool]]:
    return [(change["line"], change["ok"]) for change in turn["changes"]]


@pytest.fixture
def groceries(memory):  # noqa: F811
    """Groceries with two sections. The yogurt is ticked."""
    page = list_page("groceries", "Groceries", sections={"Obst": ["Äpfel"], "Kühlregal": ["Milch", "Joghurt natur"]})
    memory.edited_in_forgejo({GROCERIES: page.replace("- [ ] Joghurt natur", "- [x] Joghurt natur ✅ 2026-12-31")
                              .replace("\ntitle:", "\nsections: [Obst, Kühlregal]\ntitle:")})
    return GROCERIES


async def test_an_added_item_that_is_ticked_is_open_again_and_in_the_receipt(
        stacky, memory, model_server, homeserver, groceries):  # noqa: F811
    turn = await _asks(stacky, model_server, _call("add", "Joghurt", list="groceries"))

    assert _open(memory) == ["Äpfel", "Milch", "Joghurt natur"] and _ticked(memory) == []
    assert "added Joghurt natur to Groceries (by homer)" in _read_back(model_server)
    assert "✓ Joghurt steht auf der Liste Groceries." in homeserver.sent[-1]["body"]
    assert _record(turn) == [("memory list add groceries Joghurt", True)]
    assert "homer <homer@simpson>" in memory.authors()


async def test_items_added_without_a_list_are_each_added_once(stacky, memory, model_server):  # noqa: F811
    """The unknown item holds none back, because each item is a request of its own."""
    memory.edited_in_forgejo({GROCERIES: list_page("groceries", "Groceries", "Brot").replace(
        "- [ ] Brot", "- [x] Brot ✅ 2026-12-31\n- [x] Salz ✅ 2026-12-31")})

    turn = await _asks(stacky, model_server, _call("add", "Brot", "Kerzen", "Salz"))

    assert _open(memory) == ["Brot", "Salz"] and len(memory.new_commits()) == 3, "the edit in Forgejo and two adds"
    assert _record(turn) == [("memory list add Brot", True), ("memory list add Salz", True),
                             ("memory list add Kerzen", False)]


async def test_an_item_that_is_on_the_list_already_is_no_failure(stacky, memory, model_server):  # noqa: F811
    turn = await _asks(stacky, model_server, _call("add", "Milch", list="groceries"))

    assert "'Milch' is already on Groceries" in _read_back(model_server)
    assert _record(turn) == [("memory list add groceries Milch", True)] and memory.new_commits() == []


async def test_a_move_is_one_commit_and_told_once(stacky, memory, model_server, homeserver):  # noqa: F811
    turn = await _asks(stacky, model_server, _call("move", "Pizza Teig", list="groceries", to="Tiefkühl"))

    assert _open(memory, FROZEN) == ["Eis", "Pizza Teig"] and "Pizza Teig" not in _open(memory)
    assert len(memory.new_commits()) == 1
    assert _read_back(model_server).count("moved Pizza Teig from Groceries to Tiefkühl") == 1
    assert _record(turn) == [("memory list move groceries 'Pizza Teig' --to 'Tiefkühl'", True)]


@pytest.mark.parametrize("field", ["section", "to"])
async def test_an_item_moves_to_a_section_of_its_list(stacky, memory, model_server, groceries, field):  # noqa: F811
    await _asks(stacky, model_server, _call("move", "Äpfel", list="groceries", **{field: "kühlregal"}))

    assert _open(memory) == ["Milch", "Äpfel"]


@pytest.mark.parametrize("call, named", [
    pytest.param(_call("move", "Milch", list="groceries", to="Tiefkull"), ["tiefkuhl", "Kühlregal"], id="a misspelt list"),
    pytest.param(_call("move", "Milch", list="groceries", section="Dairy"), ["Kühlregal"], id="a missing section"),
    pytest.param(_call("add", "Brot", list="groceries", section="Dairy"), ["Kühlregal"], id="a missing section to add in"),
    pytest.param(_call("add", "Brot", list="grocery"), ["groceries"], id="an add to a list that is not there"),
    pytest.param(_call("add", "Kerzen"), ["groceries"], id="an item that no list has had"),
])
async def test_a_place_that_is_not_there_is_refused_with_the_choices_and_no_option(
        stacky, memory, model_server, groceries, call, named):  # noqa: F811
    """A model that reads `--to` writes it into `items`."""
    turn = await _asks(stacky, model_server, call)

    answer = _read_back(model_server)
    assert all(name in answer for name in named) and not re.search("--(to|section|due)", answer)
    assert [ok for _, ok in _record(turn)] == [False] and len(memory.new_commits()) == 1, "the edit in Forgejo"


async def test_an_add_with_a_person_or_a_day_is_still_made(stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _call("add", "Torte", list="groceries", **{"for": ["bart"]}),
                _call("add", "Kino", list="calendar", due=SOON))

    assert any("Torte" in item and "bart" in item for item in _open(memory))
    assert f"Kino 📅 {SOON}" in _open(memory, DATES)


async def test_an_add_that_the_memory_refuses_is_told_and_the_claim_is_not(tmp_path, model_server):
    """No command stands in for the service."""
    async with running_home(tmp_path, SEED, model_url=model_server.url, agent_token="outdated") as refused:
        turn = await _asks(refused.bot, model_server, _call("add", "Brot", list="groceries"))

        assert [ok for _, ok in _record(turn)] == [False] and refused.memory.new_commits() == []
        assert "Erledigt." not in refused.homeserver.sent[-1]["body"]
