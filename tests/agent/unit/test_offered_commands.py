"""The commands Stacky is offered come from the list that `stack up agent` writes.

Each test runs the agent's start hook on a throwaway instance. It builds the
adapter on the login folder that holds the list and sends one message. Then
it reads the `stack` tool that the model got with the message. The model
sees each command's usage line and help in the tool's description.
"""

from __future__ import annotations

import pytest

from .command_list import start_agent
from .matrix_bot import Bot
from .paths import load_bot

# The lines Stacky is offered, in their order. There is no `docs show`.
# `ai say` is in the list too. With a speaker, the engine speaks through its
# own `aloud` instead. When nothing speaks, the list leaves `ai say` out. The
# model sees it in neither case.
TODAYS_LINES = [
    "stack memory find <words> [--type <type>] [--since YYYY-MM-DD]",
    "stack memory card <id> [<id> ...]",
    "stack memory look <id> [<n>]",
    'stack memory source ask <id> "<question>"',
    "stack memory links <id> [--depth 2]",
    "stack memory history",
    "stack memory list show|create|set|reset ...",
    'stack memory capture "<text>"',
    "stack core schedule list|remove <name>",
]

# The bot's own commands, which the engine and the adapter add to the stack's.
OWN = {"voice", "aloud"}


def _stack_tool(model_server) -> str:
    """The description of the `stack` tool in the first request."""
    return next(t["function"]["description"] for t in model_server.requests[0]["tools"]
                if t["function"]["name"] == "stack")


def _offered(model_server) -> list[str]:
    """The command lines of the `stack` tool in the first request, in order."""
    return [line.strip() for line in _stack_tool(model_server).splitlines()
            if line.startswith("  stack ")]


def _usages(offered: list[str]) -> list[str]:
    """The usage lines of the stack's commands, without their help and
    without the bot's own commands (`voice`, `aloud`)."""
    return [next(u for u in (*TODAYS_LINES, line) if line.startswith(u))
            for line in offered if line.split()[1] not in OWN]


async def _first_request(bot, model_server) -> list[str]:
    model_server.answers("Hallo Homer.")
    await bot.types("Hallo")
    return _offered(model_server)


async def test_a_stack_with_memory_and_speech_offers_todays_lines(bot, model_server):
    offered = await _first_request(bot, model_server)

    assert _usages(offered) == TODAYS_LINES
    assert not any("docs show" in line for line in offered)
    assert any(line.startswith("stack aloud ") for line in offered)


async def test_each_line_carries_the_help_of_its_command(bot, model_server):
    offered = await _first_request(bot, model_server)

    find = next(line for line in offered if line.startswith("stack memory find"))
    assert find.removeprefix(TODAYS_LINES[0]).strip(), "the line has no help text"


async def test_a_question_about_a_document_is_offered_with_what_it_gives(bot, model_server):
    offered = await _first_request(bot, model_server)

    ask = next(line for line in offered if line.startswith("stack memory source ask <id>"))
    assert "document" in ask and "pages" in ask


@pytest.mark.parametrize("bot", [{"speech": False}], indirect=True)
async def test_a_stack_without_speech_offers_no_ai_say_and_speaks_nothing(bot, model_server):
    offered = await _first_request(bot, model_server)

    assert _usages(offered) == TODAYS_LINES
    # Without a speaker the engine offers no way to speak.
    assert not any(line.startswith("stack aloud ") for line in offered)
    assert "speaking" not in _stack_tool(model_server)


def test_a_missing_list_stops_the_agent_and_names_the_file(tmp_path, homeserver):
    session = tmp_path / "data" / "agent" / "bot"

    with pytest.raises(RuntimeError, match="allowed-commands.json.*stack up agent"):
        Bot(load_bot(), homeserver, tmp_path, session_dir=session)


@pytest.mark.parametrize("written", ["", "{not json", "[]", '[{"usage": 3}]', '{"usage": "x"}'])
def test_a_damaged_list_stops_the_agent_and_names_the_file(tmp_path, homeserver, written):
    session = start_agent(tmp_path)
    (session / "allowed-commands.json").write_text(written)

    with pytest.raises(RuntimeError, match="allowed-commands.json.*stack up agent"):
        Bot(load_bot(), homeserver, tmp_path, session_dir=session)

