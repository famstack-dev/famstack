"""The bench reads the command of a call, however the model wrote the call.

A scripted model makes the call, and the agent keeps it in its conversation.
The command goes to a stand-in for the stack API. A test compares the line
with the command that arrived there, because the agent decides what a form
means.
"""

from __future__ import annotations

import shlex

import pytest

from .test_agent_own_runtime import StackServer
from .tool_calls import tool_calls


@pytest.fixture
def stack_api(bot):
    server = StackServer()
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


@pytest.fixture
def lines_of(bot, model_server, stack_api):
    """The lines of one call of `tool` with these arguments."""
    async def lines_of(tool: str, arguments: dict) -> list[str]:
        model_server.calls((tool, arguments)).answers("Gut.")
        event = await bot.types("Was gibt es Neues?")
        return [call["line"] for call in tool_calls(bot, event)]
    return lines_of


FIND = "memory find Zoo"


@pytest.mark.parametrize("tool, arguments, line", [
    pytest.param("stack", {"args": ["memory", "find", "Zoo"]}, FIND, id="words"),
    pytest.param("stack", {"args": '["memory", "find", "Zoo"]'}, FIND, id="words as a text"),
    pytest.param("stack", {"args": "memory find Zoo"}, FIND, id="a line in args"),
    pytest.param("stack", {"command": "memory find Zoo"}, FIND, id="a line in command"),
    pytest.param("stack", {"command": "stack memory find Zoo"}, FIND, id="a line with the tool's name"),
    pytest.param("stack", {"memory": "find Zoo"}, FIND, id="the command's first word as a field"),
    pytest.param("stack memory find", {"args": ["Zoo"]}, FIND, id="the command as the tool's name"),
    pytest.param("stack", {"words": ["memory", "find", "Zoo"]}, FIND, id="words in a placeholder's field"),
    pytest.param("stack", {"words": "Zoo", "memory": "find"}, FIND, id="a placeholder before the command"),
    pytest.param("stack", {"args": ["memory", "find", "Zoo"], "type": "email"}, f"{FIND} --type email",
                 id="an option as a field"),
    pytest.param("stack memory list show", {"name": "groceries"}, "memory list show groceries",
                 id="a placeholder after the tool's name"),
])
async def test_each_form_of_a_command_is_the_line_that_ran(lines_of, stack_api, tool, arguments, line):
    assert await lines_of(tool, arguments) == [line]
    assert [shlex.join(ran) for ran in stack_api.lines] == [line]


async def test_a_call_of_several_commands_has_a_line_for_each(lines_of, stack_api):
    lines = await lines_of("stack", {"command": "memory find Zoo\nmemory list show"})

    assert lines == ["memory find Zoo", "memory list show"]
    assert [shlex.join(ran) for ran in stack_api.lines] == lines


@pytest.mark.parametrize("arguments, line", [
    ({"args": {"web": "ask Zoo"}}, shlex.join(["stack", "args={'web': 'ask Zoo'}"])),
    ({"args": 5}, "5"),
    ({"args": None}, ""),
    ({"args": True}, ""),
    ({}, "")])
async def test_a_call_that_makes_no_command_is_still_a_call(lines_of, arguments, line):
    """A case can rule a command out, and then the attempt counts too."""
    assert await lines_of("stack", arguments) == [line]


async def test_another_tool_is_its_name_and_its_fields(lines_of):
    lines = await lines_of("change_list", {"action": "tick", "list": "groceries"})

    assert lines == ["change_list action=tick list=groceries"]


@pytest.mark.parametrize("name", ["", " "])
async def test_a_call_without_a_tools_name_is_still_a_call(lines_of, name):
    """A malformed reply gives a line and does not stop the run of the bench."""
    assert len(await lines_of(name, {"web": "ask Zoo"})) == 1
