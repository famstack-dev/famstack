"""A list command sent with the fields of the `remind` tool runs nothing and shows its form.

Qwen3.5-9B sends `{"action": "add", "text": "<items>"}` under the name of a
list command. These tests script such a call on the model server. They read
the command that reaches the stack API and the answer the model gets.
"""

from __future__ import annotations

import pytest

from .test_agent_own_runtime import (  # noqa: F401
    _reminding,
    agent,
    skills_dir,
    stack_api,
    vault,
)

ITEMS = "Vanilla ice cream, strained tomatoes, dishwasher tabs"
RETRY = ["memory", "list", "add", "groceries", "Vanilla ice cream", "strained tomatoes"]


def _form(verb: str) -> str:
    return f'{{"args": ["memory", "list", "{verb}", "groceries", "Milk", "Greek yogurt"]}}'


def _read_by_the_model(model_server) -> str:
    """The tool result in the request that followed the first call."""
    return model_server.requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize(("tool", "arguments", "verb"), [
    pytest.param("stack memory list add", {"action": "add", "text": ITEMS}, "add", id="add"),
    pytest.param("stack memory list tick", {"action": "tick", "text": ITEMS}, "tick", id="tick"),
    pytest.param("stack memory list add", {"action": "add", "text": "School play", "due": "2026-12-24"},
                 "add", id="with an option"),
    pytest.param("stack memory list", {"action": "tick", "text": ITEMS}, "tick",
                 id="the verb only in the field"),
    pytest.param("stack", {"command": "memory list add", "action": "add", "text": ITEMS}, "add",
                 id="the command as a field"),
])
async def test_the_call_runs_nothing_and_shows_the_form(agent, model_server, stack_api,  # noqa: F811
                                                        tool, arguments, verb):
    model_server.calls((tool, arguments)).answers("Which list?")

    await agent.hears("marge", f"We need {ITEMS}.")

    assert stack_api.lines == []
    result = _read_by_the_model(model_server)
    assert result.startswith("Error: nothing ran.")
    assert _form(verb) in result


async def test_the_form_sent_next_runs_and_the_failure_is_not_told(agent, model_server, stack_api):  # noqa: F811
    model_server.calls(("stack memory list add", {"action": "add", "text": ITEMS})) \
        .calls(("stack", {"args": RETRY})).answers("They are on the list.")

    answer = await agent.hears("marge", f"We need {ITEMS}.")

    assert stack_api.lines == [[*RETRY, "--as", "marge"]]
    assert answer.text == "They are on the list."


async def test_a_reminder_with_these_fields_is_still_set(agent, model_server, stack_api):  # noqa: F811
    _reminding(agent, stack_api)
    model_server.calls(("remind", {"action": "add", "text": "Get the cake out", "in_minutes": 4})) \
        .answers("I will remind you.")

    await agent.hears("marge", "Remind me in 4 minutes to get the cake out")

    assert stack_api.lines[0][:3] == ["core", "schedule", "add"]


@pytest.mark.parametrize(("tool", "arguments", "ran"), [
    pytest.param("stack memory list add", {"list": "groceries", "text": "Milk"},
                 ["memory", "list", "add"], id="a list command with only a text"),
    pytest.param("stack memory capture", {"action": "add", "text": "The tent is in the basement"},
                 ["memory", "capture"], id="another command with both fields"),
])
async def test_any_other_call_reaches_the_stack_as_before(agent, model_server, stack_api,  # noqa: F811
                                                          tool, arguments, ran):
    model_server.calls((tool, arguments)).answers("Which one?")

    await agent.hears("marge", "Note this.")

    assert [line[:len(ran)] for line in stack_api.lines] == [ran]
