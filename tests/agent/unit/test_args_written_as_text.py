"""A command's words run the same when the model writes their list as a text.

Qwen3.5-9B writes most calls as `{"args": "[\\"memory\\", \\"list\\"]"}`: the
value is a text that holds the JSON list the schema asks for. These tests
script such a call on the model server and read the command that reaches
the stack API. The reply and the command go over real HTTP and a real socket.
"""

from __future__ import annotations

import json

import pytest

from .test_agent_own_runtime import agent, skills_dir, stack_api, vault  # noqa: F401

TICK = ["memory", "list", "tick", "groceries", "Skyr"]
# The runner names the person who asked on every change.
BY_MARGE = ["--as", "marge"]


async def _ran(agent, model_server, stack_api, arguments: dict, tool: str = "stack") -> list[list[str]]:  # noqa: F811
    """The commands that reached the stack API for one call with these arguments."""
    model_server.calls((tool, arguments)).answers("Done.")
    await agent.hears("marge", "We have Skyr.")
    return stack_api.lines


@pytest.mark.parametrize("args", [
    pytest.param(TICK, id="a real list"),
    pytest.param(json.dumps(TICK), id="the list as a text"),
    pytest.param(f"\n {json.dumps(TICK, indent=2)}\n", id="the list as a text over several lines"),
    pytest.param(json.dumps(["stack", *TICK]), id="the list as a text with the tool's name"),
    pytest.param(f"<parameter=args>{json.dumps(TICK)}", id="the list as a text behind a leaked tag"),
    pytest.param(f"<parameter=args>\n{json.dumps(TICK)}", id="a leaked tag on its own line"),
    pytest.param("memory list tick groceries Skyr", id="a command line"),
])
async def test_each_form_of_the_words_runs_the_same_command(agent, model_server, stack_api, args):  # noqa: F811
    assert await _ran(agent, model_server, stack_api, {"args": args}) == [TICK + BY_MARGE]


async def test_an_item_of_several_words_stays_one_item(agent, model_server, stack_api):  # noqa: F811
    words = ["memory", "list", "add", "groceries", "Joghurt natur", "Äpfel"]

    assert await _ran(agent, model_server, stack_api, {"args": json.dumps(words)}) == [words + BY_MARGE]


async def test_the_words_continue_a_command_written_as_the_tools_name(agent, model_server, stack_api):  # noqa: F811
    ran = await _ran(agent, model_server, stack_api, {"args": '["groceries", "Skyr"]'},
                     tool="stack memory list tick")

    assert ran == [TICK + BY_MARGE]


@pytest.mark.parametrize(("args", "line"), [
    pytest.param('["memory", "list"', ["[memory,", "list"], id="invalid JSON"),
    pytest.param('{"memory": "list"}', ["{memory:", "list}"], id="a JSON object"),
    pytest.param('["memory", 3]', ["[memory,", "3]"], id="a list with a number"),
])
async def test_a_text_that_is_no_list_of_words_stays_a_command_line(agent, model_server, stack_api,  # noqa: F811
                                                                    args, line):
    assert await _ran(agent, model_server, stack_api, {"args": args}) == [line]
