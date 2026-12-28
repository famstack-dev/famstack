"""A calendar entry stays one entry when the model splits it into words.

Qwen writes `"9:30", "Elterngespräch", "in", "der", "Schule"` or `"Wandertag",
"für", "Bart"` in some calls, where the calendar needs one text. These tests script such a call on the
model server and read the command that reaches the stack API. The reply and
the command go over real HTTP and a real socket.
"""

from __future__ import annotations

import json
import shlex

import pytest

from .test_agent_own_runtime import agent, skills_dir, stack_api, vault  # noqa: F401

CALENDAR = ["memory", "list", "add", "calendar"]
ENTRY = "9:30 Elterngespräch in der Schule"
DAY = ["--due", "2026-12-28"]
# The runner names the person who asked on every change.
BY_MARGE = ["--as", "marge"]


async def _ran(agent, model_server, stack_api, arguments: dict, tool: str = "stack") -> list[list[str]]:  # noqa: F811
    """The commands that reached the stack API for one call with these arguments."""
    model_server.calls((tool, arguments)).answers("Done.")
    await agent.hears("marge", "Am Montag um 9:30 Elterngespräch in der Schule, trag das ein.")
    return stack_api.lines


@pytest.mark.parametrize("words", [
    pytest.param(["9:30", "Elterngespräch in der Schule"], id="the time and the title"),
    pytest.param(["9:30", "Elterngespräch", "in", "der", "Schule"], id="every word"),
    pytest.param([ENTRY], id="already one entry"),
])
async def test_a_split_entry_reaches_the_calendar_as_one(agent, model_server, stack_api, words):  # noqa: F811
    ran = await _ran(agent, model_server, stack_api, {"args": [*CALENDAR, *words, *DAY]})

    assert ran == [[*CALENDAR, ENTRY, *DAY, *BY_MARGE]]


@pytest.mark.parametrize(("tool", "arguments"), [
    pytest.param("stack", {"args": json.dumps([*CALENDAR, *ENTRY.split(), *DAY])}, id="the list as a text"),
    pytest.param("stack", {"command": shlex.join([*CALENDAR, *ENTRY.split(), *DAY])}, id="a command line"),
    pytest.param("stack memory list add", {"args": ["calendar", *ENTRY.split(), *DAY]},
                 id="the command as the tool's name"),
])
async def test_each_form_of_the_call_keeps_the_entry_whole(agent, model_server, stack_api,  # noqa: F811
                                                           tool, arguments):
    ran = await _ran(agent, model_server, stack_api, arguments, tool)

    assert ran == [[*CALENDAR, ENTRY, *DAY, *BY_MARGE]]


async def test_an_entry_after_the_options_is_whole_too(agent, model_server, stack_api):  # noqa: F811
    ran = await _ran(agent, model_server, stack_api, {"args": [*CALENDAR, *DAY, *ENTRY.split()]})

    assert ran == [[*CALENDAR, *DAY, ENTRY, *BY_MARGE]]


@pytest.mark.parametrize(("words", "whole"), [
    pytest.param(["Wandertag", "für", "Bart", *DAY], ["Wandertag für Bart", *DAY], id="a title without a time"),
    pytest.param(["Zoo", "Zahnarzt", *DAY], ["Zoo Zahnarzt", *DAY], id="calendar entries without a time"),
    pytest.param([*DAY, "Wandertag", "für", "Bart"], [*DAY, "Wandertag für Bart"], id="after the options"),
    pytest.param(["Wandertag", "Bart", *DAY, "mit", "Lisa"], ["Wandertag Bart", *DAY, "mit Lisa"],
                 id="before and after the options"),
    pytest.param(["Wandertag", "Bart", "--due=2026-12-28", "mit", "Lisa"],
                 ["Wandertag Bart", "--due=2026-12-28", "mit Lisa"], id="an option that holds its value"),
    pytest.param(["Wandertag", "Bart", "--section", "Schule und Hort", *DAY],
                 ["Wandertag Bart", "--section", "Schule und Hort", *DAY], id="an option's value with spaces"),
    pytest.param(["--private", "Wandertag", "für", "Bart", *DAY], ["--private", "Wandertag für Bart", *DAY],
                 id="after an option without a value"),
])
async def test_a_title_without_a_time_is_one_entry(agent, model_server, stack_api, words, whole):  # noqa: F811
    ran = await _ran(agent, model_server, stack_api, {"args": [*CALENDAR, *words]})

    assert ran == [[*CALENDAR, *whole, *BY_MARGE]]


@pytest.mark.parametrize("words", [
    pytest.param(["memory", "list", "add", "groceries", "Milch", "Eier", "Butter"], id="items of another list"),
    pytest.param(["memory", "list", "add", "groceries", "9:30", "Milch"], id="a time on another list"),
    pytest.param([*CALENDAR, "Zoo", *DAY], id="one word"),
    pytest.param([*CALENDAR, "Zoo", "Elterngespräch in der Schule", *DAY], id="a quoted entry without a time"),
    pytest.param([*CALENDAR, "Zahnarzt", "9:30", *DAY], id="a time after the title"),
    pytest.param([*CALENDAR, "9:30 Zahnarzt", "17:00 Turnen", *DAY], id="two whole entries"),
    pytest.param([*CALENDAR, "9:30", "Zahnarzt", "17:00", "Turnen", *DAY], id="two times"),
    pytest.param(["memory", "list", "remove", "calendar", "9:30", "Zahnarzt"], id="a removal"),
])
async def test_any_other_call_runs_as_written(agent, model_server, stack_api, words):  # noqa: F811
    assert await _ran(agent, model_server, stack_api, {"args": words}) == [[*words, *BY_MARGE]]


async def test_an_unclosed_quote_still_fails(agent, model_server, stack_api):  # noqa: F811
    line = 'memory list add calendar 9:30 "Elterngespräch in der Schule'

    assert await _ran(agent, model_server, stack_api, {"command": line}) == []
