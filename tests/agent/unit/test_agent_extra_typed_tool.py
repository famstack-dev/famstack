"""An adapter gives Stacky typed tools of its own, next to the fixed ones or in their place.

The bot is loaded as the bot runner loads it, with the tools as
`typed_tools`. A scripted model makes the calls. A test reads what the model
server was sent and what the family reads in the chat.

- The model is offered the tool, and its prompt lines are in the first prompt.
- A tool takes the place of a fixed one that has its name or that it names.
- A read that a tool took over leaves no failure to tell.

`test_prompt_characterization` pins the prompt without such a tool.
"""

from __future__ import annotations

import pytest

from stacklets.agent.familiar import Result, TypedTool

from .matrix_bot import FAMILY

PROMPT = "KETTLE:\n  tea time -> boil: cups <n>"


def _tool(name: str, *, replaces: tuple[str, ...] = (), prompt: str = "") -> TypedTool:
    """A tool that answers with its fields and changes nothing."""
    async def run(fields, turn):
        return Result(f"{name} got {fields} from {turn.person}")

    schema = {"type": "function", "function": {
        "name": name, "description": "A test tool", "parameters": {"type": "object", "properties": {}}}}
    return TypedTool(schema, lambda fields: "memory list show", run, replaces=replaces, prompt=prompt)


def _given(*tools: TypedTool):
    return pytest.mark.parametrize("bot", [{"typed_tools": tools}], indirect=True)


def _offered(request: dict) -> list[str]:
    return [tool["function"]["name"] for tool in request["tools"]]


@_given(_tool("boil", prompt=PROMPT))
async def test_the_model_is_offered_the_tool_and_reads_its_answer(bot, model_server):
    model_server.calls(("boil", {"cups": 2})).answers("Der Tee ist fertig.")

    await bot.types("Mach Tee")

    assert _offered(model_server.requests[0]) == ["stack", "remind", "change_list", "send", "boil"]
    assert "boil got {'cups': 2} from homer" in model_server.requests[1]["messages"][-1]["content"]


@_given(_tool("boil", prompt=PROMPT))
async def test_the_prompt_lines_are_in_every_prompt_from_the_first_on(bot, model_server):
    """The requests of the start fill the engine's cache. A later prompt with
    another beginning would miss it."""
    await bot.bot.agent.start()
    at_start = len(model_server.requests)
    await bot.types("Hallo")
    await bot.types("Stacky, hallo", room=FAMILY)

    prompts = [request["messages"][0]["content"] for request in model_server.requests]
    assert at_start and len(prompts) > at_start
    assert all(PROMPT in prompt for prompt in prompts)


@pytest.mark.parametrize("bot, offered", [
    pytest.param({"typed_tools": [_tool("change_list")]}, ["stack", "remind", "send", "change_list"],
                 id="a tool of the same name"),
    pytest.param({"typed_tools": [_tool("edit_list", replaces=("change_list",))]},
                 ["stack", "remind", "send", "edit_list"], id="a tool that names it"),
], indirect=["bot"])
async def test_a_replaced_tool_is_not_offered(bot, model_server, offered):
    model_server.calls((offered[-1], {})).answers("Fertig.")

    await bot.types("Milch gekauft")

    assert _offered(model_server.requests[0]) == offered
    assert f"{offered[-1]} got" in model_server.requests[1]["messages"][-1]["content"]


@_given(_tool("show_list", replaces=("memory list show",)))
async def test_a_read_that_a_tool_took_over_leaves_no_failure_to_tell(bot, model_server, homeserver):
    """The model reads which tool to call. The family reads the model's
    answer, because nothing was to change."""
    model_server.calls(("stack", {"args": ["memory", "list", "show", "groceries"]})) \
        .calls(("show_list", {"list": "groceries"})).answers("Milch steht drauf.")

    await bot.types("Was steht auf der Liste?")

    assert "`show_list` tool" in model_server.requests[1]["messages"][-1]["content"]
    assert homeserver.sent[-1]["body"].startswith("Milch steht drauf.")
