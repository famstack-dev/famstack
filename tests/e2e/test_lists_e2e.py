"""The agent changes list items with its `change_list` tool, across the containers.

The scripted model calls the tool. The core API runs the command, and the
curator writes the list to Forgejo. A test reads the list there, and the
agent's answer in Homer's direct room. Which call a real model makes is not
tested here.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.e2e.conftest import FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO

PIZZA_KAESE, PIZZA_TEIG = "Pizza Käse", "Pizza Teig"
SOON = (date.today() + timedelta(days=10)).isoformat()


@pytest.fixture
def groceries(agent, test_stack, scope) -> str:
    """The name of a groceries list with two open items that both start with "Pizza"."""
    name = scope.tag("groceries")
    _list_command(test_stack, "create", name, "--title", f"Groceries {scope.uid}", "--as", "homer")
    scope.on_cleanup.append(lambda _: _list_command(
        test_stack, "delete", name, "--yes", "--as", "homer"))
    _list_command(test_stack, "add", name, PIZZA_KAESE, PIZZA_TEIG, "--as", "homer")
    return name


def _list_command(test_stack, *args: str) -> dict:
    """The answer of `./stack memory list <args>`, which must work."""
    answer = test_stack.run("memory", "list", *args, "--json")
    assert "error" not in answer and answer.get("ok", True), answer
    return answer


def _file(code, test_stack, name: str) -> str:
    """The text of the list's file as Forgejo holds it."""
    path = _list_command(test_stack, "show", name)["path"]
    file = code.get_file(FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO, path)
    assert file, f"Forgejo has no {path}"
    return file["content"]


def _items(text: str, box: str) -> list[str]:
    """The items of a list's file with `box`: "x" for ticked, " " for open."""
    start = f"- [{box}] "
    return [line.removeprefix(start).split(" ✅")[0] for line in text.splitlines()
            if line.startswith(start)]


async def test_a_name_that_fits_two_items_ticks_nothing_until_one_is_named(
        agent_room, openai, code, test_stack, groceries):
    """Given a list with "Pizza Käse" and "Pizza Teig".
    When the model ticks "Pizza".
    Then nothing is ticked, and the room reads a question that names both.
    When the model then ticks "Pizza Teig".
    Then only that item is ticked, and the room reads the receipt under the answer."""
    openai.agent_calls(("change_list", {"action": "tick", "list": groceries, "items": ["Pizza"]}))

    await agent_room.homer_writes("Stacky, Pizza gekauft")

    await agent_room.agent_answers_with(PIZZA_KAESE, PIZZA_TEIG)
    text = _file(code, test_stack, groceries)
    assert (_items(text, "x"), _items(text, " ")) == ([], [PIZZA_KAESE, PIZZA_TEIG])

    openai.agent_calls(("change_list", {"action": "tick", "list": groceries, "items": [PIZZA_TEIG]}))
    openai.agent_says("Erledigt.")

    await agent_room.homer_writes("Pizza Teig")

    answer = await agent_room.agent_answers_with("Erledigt.")
    receipt = [line for line in answer.splitlines() if line.startswith("✓ ")]
    assert len(receipt) == 1 and PIZZA_TEIG in receipt[0], answer
    text = _file(code, test_stack, groceries)
    assert (_items(text, "x"), _items(text, " ")) == ([PIZZA_TEIG], [PIZZA_KAESE])


async def test_a_calendar_question_leaves_the_calendar_as_it_is(
        agent_room, openai, code, test_stack, scope):
    """Given a date in the family calendar.
    When the model answers a question with `stack memory list show calendar`.
    Then the model reads the date, and the calendar's file is unchanged."""
    dentist = f"Zahnarzt {scope.uid}"
    _list_command(test_stack, "add", "calendar", dentist, "--due", SOON, "--as", "homer")
    scope.on_cleanup.append(lambda _: _list_command(
        test_stack, "remove", "calendar", dentist, "--as", "homer"))
    before = _file(code, test_stack, "calendar")
    openai.agent_calls(("stack", {"command": "stack memory list show calendar"}))
    openai.agent_says("Der Zahnarzt.")

    await agent_room.homer_writes("Stacky, was steht im Kalender?")
    await agent_room.agent_answers("Der Zahnarzt.")

    result = openai.agent_requests[-1]["messages"][-1]
    assert result["role"] == "tool" and dentist in result["content"]
    assert _file(code, test_stack, "calendar") == before


async def test_a_typed_remove_of_all_items_removes_nothing(
        agent_room, openai, code, test_stack, groceries):
    """Given a list with two open items.
    When Homer types `!memory list remove <list> --all`.
    Then the room reads a refusal, and the list's file is unchanged.
    A removed item is gone. Because of this, each one has to be named."""
    before = _file(code, test_stack, groceries)

    await agent_room.homer_writes(f"!memory list remove {groceries} --all")

    await agent_room.agent_answers_with("remove")
    assert _file(code, test_stack, groceries) == before
    assert openai.agent_requests == []
