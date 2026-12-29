"""The design `list_api` answers with data, and its lists change as the answer says.

A test calls the design's tools as the agent does, and reads the lists as the
judge does.
"""

from __future__ import annotations

import json

import pytest

from bench.designs.list_api import Design
from stacklets.agent.familiar import Turn

SEED = {"groceries": {"Obst": ["Bananen"], "Kühlregal": ["Milch", "Pizza Käse", "Pizza Teig"]},
        "garden": {}}
TURN = Turn(person="homer", room="!homer:home.test", language="de")


@pytest.fixture
def design():
    return Design(SEED)


async def _call(design, name: str, **fields):
    tool = next(tool for tool in design.typed_tools if tool.name == name)
    result = await tool.run(fields, TURN)
    return json.loads(result.text), result


def _ticked(design) -> list[str]:
    return [name for name, item in design.lists()["groceries"].items() if item["ticked"]]


@pytest.mark.parametrize("named, item", [
    ("g4", "Pizza Teig"), ("pizza  teig", "Pizza Teig"), ("Teig", "Pizza Teig"), ("Bananne", "Bananen")])
async def test_an_id_a_part_and_a_typo_find_the_one_item(design, named, item):
    answer, result = await _call(design, "change_list", action="tick", items=[named])

    assert _ticked(design) == [item] and answer["done"] == [item]
    assert [line for line, _ in result.parts] == [f"memory list tick groceries '{item}'"
                                                  if " " in item else f"memory list tick groceries {item}"]


async def test_a_name_that_fits_several_items_changes_none_and_names_them(design):
    """It is no failure for the runtime to tell, because the model asks which one is meant."""
    answer, result = await _call(design, "change_list", action="tick", items=["Pizza", "Milch"])

    assert _ticked(design) == ["Milch"]
    assert [item["name"] for item in answer["ambiguous"]["Pizza"]] == ["Pizza Käse", "Pizza Teig"]
    assert not result.error


async def test_an_item_that_is_not_there_is_a_failed_change(design):
    answer, result = await _call(design, "change_list", action="tick", items=["Seife"])

    assert _ticked(design) == [] and answer["not_found"] == ["Seife"]
    assert result.error and [part.items for _, part in result.parts] == [("Seife",)]


@pytest.mark.parametrize("fields", [
    {"action": "buy", "items": ["Milch"]},
    {"action": "tick", "list": "shoes", "items": ["Milch"]},
    {"action": "tick"},
    {"action": "tick", "all": "false"},
    {"action": "add", "items": ["Brot"]},
    {"action": "add", "list": "groceries", "items": [" "]},
    {"action": "add", "list": "groceries", "items": ["Brot"], "section": "Backwaren"},
    {"action": "move", "items": ["Milch"]},
])
async def test_a_call_that_does_not_fit_changes_nothing_and_fails(design, fields):
    before = design.lists()

    _, result = await _call(design, "change_list", **fields)

    assert design.lists() == before
    assert result.error and [part.error for _, part in result.parts] == [True]


async def test_all_leaves_the_excepted_items_open(design):
    await _call(design, "change_list", action="tick", list="groceries", all=True, **{"except": ["Milch"]})

    assert _ticked(design) == ["Bananen", "Pizza Käse", "Pizza Teig"]


async def test_adding_a_ticked_item_puts_it_back_in_its_section(design):
    await _call(design, "change_list", action="tick", items=["Milch"])
    answer, _ = await _call(design, "change_list", action="add", list="groceries", items=["Milch"])

    assert _ticked(design) == [] and answer["reopened"] == [{"item": "Milch", "section": "Kühlregal"}]


async def test_an_item_moves_to_a_new_section_and_to_another_list(design):
    await _call(design, "change_list", action="move", items=["Milch"], to_section="Tiefkühl", new_section=True)
    await _call(design, "change_list", action="move", items=["Bananen"], to_list="garden")

    lists = design.lists()
    assert lists["groceries"]["Milch"]["section"] == "Tiefkühl"
    assert "Bananen" in lists["garden"] and "Bananen" not in lists["groceries"]


async def test_untick_and_remove(design):
    await _call(design, "change_list", action="tick", items='["Milch"]')
    assert _ticked(design) == ["Milch"]
    await _call(design, "change_list", action="untick", items=["Milch"])
    await _call(design, "change_list", action="remove", items=["Bananen"])

    assert _ticked(design) == [] and "Bananen" not in design.lists()["groceries"]


async def test_show_answers_with_the_list_and_refuses_an_unknown_one(design):
    whole, _ = await _call(design, "show_list", list="groceries")
    every, _ = await _call(design, "show_list")
    _, unknown = await _call(design, "show_list", list="shoes")

    assert [s["section"] for s in whole["sections"]] == ["Obst", "Kühlregal"]
    assert [shown["list"] for shown in every["lists"]] == ["groceries", "garden"]
    assert unknown.error


async def test_items_without_a_section_are_on_a_list_without_sections():
    design = Design({"todos": {"": ["Keller aufräumen"]}})
    answer, _ = await _call(design, "change_list", action="add", list="todos", items=["Rasen mähen"])

    assert [item["section"] for item in design.lists()["todos"].values()] == ["", ""]
    assert "without_section" not in answer
