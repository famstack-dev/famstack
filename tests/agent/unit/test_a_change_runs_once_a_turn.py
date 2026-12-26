"""A change that worked does not run a second time in the same turn.

Qwen3.6-35B-A3B sometimes sends a change, reads its success and sends the
same call again. The person then got two reminders. These tests script such
turns on the model server. They read the commands that reach the stack API
and the results that the model gets.
"""

from __future__ import annotations

import pytest

from .test_agent_changes import ADD, Model, Stack, _turn
from .test_agent_own_runtime import (  # noqa: F401
    _reminding,
    agent,
    skills_dir,
    stack_api,
    vault,
)

TRASH = {"action": "add", "text": "Take out the trash", "at": "2026-12-25T19:00", "for": "homer"}
ADD_MILK = {"args": ["memory", "list", "add", "groceries", "Milk"]}
MILK_ADDED = ["memory", "list", "add", "groceries", "Milk", "--as", "marge"]
FAILS = "the store is down\nstack-exit: 1\n"


def _results(model_server) -> list[str]:
    """The tool results in the last request, in order."""
    return [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "tool"]


def _reminders(stack_api) -> list[list[str]]:  # noqa: F811
    return [line for line in stack_api.lines if line[:3] == ["core", "schedule", "add"]]


async def test_a_reminder_sent_again_is_set_once(agent, model_server, stack_api):  # noqa: F811
    """When the model sends the call for a set reminder again, nothing runs.
    It reads the first result again."""
    _reminding(agent, stack_api, speak=False)
    stack_api.reply = "Added remind-homer-8753b8\n"
    model_server.calls(("remind", TRASH)).calls(("remind", TRASH)).answers("Homer gets a reminder.")

    answer = await agent.hears("marge", "Remind Homer of the trash tomorrow at 7 pm")

    assert len(_reminders(stack_api)) == 1
    first, again = _results(model_server)
    assert "remind-homer-8753b8" in again and again != first
    assert answer.text == "Homer gets a reminder."


async def test_the_same_change_in_another_form_runs_once(agent, model_server, stack_api):  # noqa: F811
    model_server.calls(("stack", ADD_MILK)) \
        .calls(("stack memory list add", {"command": 'groceries "Milk"'})).answers("Done.")

    await agent.hears("marge", "We need milk.")

    assert stack_api.lines == [MILK_ADDED]


async def test_the_same_change_twice_in_one_reply_runs_once(agent, model_server, stack_api):  # noqa: F811
    model_server.calls(("stack", ADD_MILK), ("stack", ADD_MILK)).answers("Done.")

    await agent.hears("marge", "We need milk.")

    assert stack_api.lines == [MILK_ADDED]
    assert len(_results(model_server)) == 2


async def test_a_call_of_several_lines_runs_only_the_new_ones(agent, model_server, stack_api):  # noqa: F811
    model_server.calls(("stack", ADD_MILK)).calls(
        ("stack", {"command": "memory list add groceries Milk\nmemory list add groceries Eggs"})).answers("Done.")

    await agent.hears("marge", "We need milk and eggs.")

    assert stack_api.lines == [MILK_ADDED, ["memory", "list", "add", "groceries", "Eggs", "--as", "marge"]]


@pytest.mark.parametrize("other", [
    pytest.param({"at": "2026-12-25T20:00"}, id="another time"),
    pytest.param({"for": "bart"}, id="another person"),
    pytest.param({"text": "Feed the cat"}, id="another text"),
])
async def test_a_reminder_with_other_words_is_set_too(agent, model_server, stack_api, other):  # noqa: F811
    _reminding(agent, stack_api, speak=False)
    model_server.calls(("remind", TRASH)).calls(("remind", {**TRASH, **other})).answers("Both are set.")

    await agent.hears("marge", "Two reminders, please")

    assert len(_reminders(stack_api)) == 2


@pytest.mark.parametrize("args", [
    pytest.param(["memory", "list", "add", "groceries", "Eggs"], id="another item"),
    pytest.param(["memory", "list", "add", "market", "Milk"], id="another list"),
])
async def test_a_list_change_with_other_words_runs_too(agent, model_server, stack_api, args):  # noqa: F811
    model_server.calls(("stack", ADD_MILK)).calls(("stack", {"args": args})).answers("Done.")

    await agent.hears("marge", "We need this.")

    assert stack_api.lines == [MILK_ADDED, [*args, "--as", "marge"]]


async def test_a_change_that_failed_runs_again(agent, model_server, stack_api):  # noqa: F811
    """A retry after a failure runs. Once it worked, a third call does not."""
    replies = iter([FAILS, "added Milk\n"])
    stack_api.reply = lambda argv: next(replies)
    model_server.calls(("stack", ADD_MILK)).calls(("stack", ADD_MILK)).calls(("stack", ADD_MILK)).answers("Done.")

    await agent.hears("marge", "We need milk.")

    assert stack_api.lines == [MILK_ADDED, MILK_ADDED]


@pytest.mark.parametrize("args", [
    pytest.param(["memory", "list", "show", "groceries"], id="a list"),
    pytest.param(["memory", "find", "tent"], id="a search"),
])
async def test_a_read_sent_again_runs_again(agent, model_server, stack_api, args):  # noqa: F811
    model_server.calls(("stack", {"args": args})).calls(("stack", {"args": args})).answers("Here it is.")

    await agent.hears("marge", "What is there?")

    assert [line[:len(args)] for line in stack_api.lines] == [args, args]


async def test_a_read_the_table_does_not_know_runs_again_after_a_change(agent, model_server, stack_api):  # noqa: F811
    """The second read gives the new state. The first result would say that the lamp is still on."""
    replies = iter(["lamps: on\n", "Lisa's lamp is off\n", "lamps: off\n"])
    stack_api.reply = lambda argv: next(replies)
    status, off = {"args": ["hue", "status"]}, {"args": ["hue", "off", "Lisa"]}
    model_server.calls(("stack", status)).calls(("stack", off)).calls(("stack", status)).answers("It is off.")

    await agent.hears("marge", "Turn Lisa's light off.")

    assert stack_api.lines == [["hue", "status"], ["hue", "off", "Lisa"], ["hue", "status"]]
    assert "lamps: off" in _results(model_server)[-1]


@pytest.mark.parametrize("args", [
    pytest.param(["memory", "list", "move", "groceries", "Eggs", "--to", "market"], id="a move"),
    pytest.param(["memory", "list", "create", "camping"], id="a new list"),
])
async def test_a_list_change_without_a_sentence_runs_once(agent, model_server, stack_api, args):  # noqa: F811
    model_server.calls(("stack", {"args": args})).calls(("stack", {"args": args})).answers("Done.")

    await agent.hears("marge", "Please change the lists.")

    assert stack_api.lines == [[*args, "--as", "marge"]]


async def test_the_same_change_in_a_new_message_runs(agent, model_server, stack_api):  # noqa: F811
    model_server.calls(("stack", ADD_MILK)).answers("Done.").calls(("stack", ADD_MILK)).answers("Done again.")

    await agent.hears("marge", "We need milk.")
    await agent.hears("marge", "One more milk.")

    assert stack_api.lines == [MILK_ADDED, MILK_ADDED]


async def test_the_turns_record_keeps_the_change_once():
    """Given a repeat, then the record holds the one run and the model's answer goes out."""
    stack = Stack(memory_list_add=("added", 0))

    outcome, _, _ = await _turn(Model(ADD, ADD, "Coffee is on the list."), stack, voice=False)

    assert len(stack.lines) == len(outcome.changes) == 1
    assert outcome.text == "Coffee is on the list.\n\n✓ Coffee is on the Shopping list."
