"""Voice rooms: a room where every message is for the agent and every answer is heard.

The people in a room make it a voice room in the room's own config. The
adapter puts that on the `Message` (`Message.voice_room`).

These tests build the Agent as a channel does, with `build_agent`. They
use the fake ports of the Agent's contract tests: a scripted model, a
recording speaker and a recording channel. They state what Marge sees and
hears in two rooms. The living room is a voice room. The kitchen is an
ordinary room.
"""

from __future__ import annotations

import asyncio

import pytest
from .test_agent_contract import (
    WAIT,
    Channel,
    Runner,
    ScriptedModel,
    Speaker,
    _agent,
    _said_in,
    _turns,
    logged,  # noqa: F401  (a fixture)
)

from stacklets.agent.familiar.kernel.types import Message  # noqa: E402
from stacklets.agent.familiar.loop.turns import TEXT_ROOM, VOICE_ROOM  # noqa: E402
from stacklets.agent.familiar.presence.aloud import IN_A_VOICE_ROOM  # noqa: E402

LIVING_ROOM = "!living-room:simpson"
KITCHEN = "!kitchen:simpson"
SIMPSONS = ("homer", "marge", "bart", "lisa")


def _from_marge(text: str, *, room: str = LIVING_ROOM, **fields) -> Message:
    return Message(room=room, sender="@marge:simpson", text=text, audience=SIMPSONS,
                   voice_room=room == LIVING_ROOM, **fields)


def _texts(speaker: Speaker) -> list[str]:
    return [text for text, _ in speaker.said]


async def _settle() -> None:
    """Let the speaker's queue drain: it speaks in tasks of its own."""
    await asyncio.sleep(0.05)


# ── In a voice room: every message answered, every answer heard ───────────

async def test_a_typed_message_in_a_voice_room_is_answered_aloud_without_the_name(tmp_path):
    """Given the living room is a voice room.
    When Marge types "What's on the shopping list?" without naming Stacky.
    Then Stacky answers in the room, marked spoken. The house hears voice
    mode's filler, then the answer."""
    thinking = asyncio.Event()
    model = ScriptedModel(thinking, "Milk and eggs.")
    speaker, channel = Speaker(), Channel()
    agent = _agent(tmp_path, model, speaker=speaker, channel=channel, language="en")

    answering = asyncio.create_task(agent.answer(_from_marge("What's on the shopping list?")))
    await asyncio.wait_for(speaker.heard(1), WAIT)  # the filler, while the model thinks
    thinking.set()
    result = await asyncio.wait_for(answering, WAIT)
    await asyncio.wait_for(speaker.heard(2), WAIT)

    assert result.text == "Milk and eggs." and result.spoken
    assert [r for _, r in channel.delivered] == [result]
    [record] = _turns(tmp_path)
    assert record["filler"]["derived"]["kind"] == "lookup"  # "I'll check the shopping list."
    assert speaker.said[0][0] != "Milk and eggs."
    assert speaker.said[1:] == [("Milk and eggs.", "en")]


async def test_a_voice_message_in_a_voice_room_is_answered_aloud_and_told_so_once(tmp_path):
    """Given the living room is a voice room. When Marge sends a voice message,
    then it is answered aloud. Its context says once that the answer is
    heard. That line is the voice room's, and the spoken message adds none."""
    model, speaker = ScriptedModel("Milk and eggs."), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker, language="en")

    result = await asyncio.wait_for(
        agent.answer(_from_marge("What's on the shopping list?", spoken=True)), WAIT)
    await asyncio.wait_for(speaker.heard(1), WAIT)

    [said] = _said_in(tmp_path, LIVING_ROOM)
    assert result.spoken and ("Milk and eggs.", "en") in speaker.said
    assert VOICE_ROOM in said and "This message was spoken" not in said


async def test_the_shared_prompt_says_how_a_voice_rooms_answer_is_written(tmp_path):
    """Given a bot with a speaker. Then its shared prompt carries the section
    for voice rooms, the same for every room. Only a voice room's message
    says in its context that it comes from one."""
    model = ScriptedModel("Milk and eggs.", "Milk and eggs.")
    agent = _agent(tmp_path, model, speaker=Speaker(), language="en")

    await agent.answer(_from_marge("What's on the shopping list?"))
    await agent.answer(_from_marge("Stacky, what's on the shopping list?", room=KITCHEN,
                                   named=True))
    await _settle()

    assert "## Answers in a voice room" in agent.cache.prompt.system
    assert VOICE_ROOM in _said_in(tmp_path, LIVING_ROOM)[0]
    assert VOICE_ROOM not in _said_in(tmp_path, KITCHEN)[0]


async def test_a_thank_you_in_a_voice_room_is_answered_by_the_runtime(tmp_path):
    """Given the living room is a voice room.
    When Marge says "Thank you!".
    Then the runtime answers it aloud from the phrase book, with no model
    call. The same thank-you in the kitchen goes to the model."""
    model, speaker = ScriptedModel("Sure, Marge."), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker, language="en")

    in_voice_room = await agent.answer(_from_marge("Thank you!"))
    await asyncio.wait_for(speaker.heard(1), WAIT)
    in_kitchen = await agent.answer(_from_marge("Stacky, thank you!", room=KITCHEN, named=True))

    assert in_voice_room.answered_by == "courtesy" and in_voice_room.spoken
    assert in_kitchen.answered_by == "" and in_kitchen.text == "Sure, Marge."
    assert len(model.requests) == 1


async def test_the_turn_record_notes_whether_the_turn_came_from_a_voice_room(tmp_path):
    model = ScriptedModel("Milk and eggs.", "Milk and eggs.")
    agent = _agent(tmp_path, model, speaker=Speaker(), language="en")

    await agent.answer(_from_marge("What's on the shopping list?"))
    await agent.answer(_from_marge("Stacky, what's on the shopping list?", room=KITCHEN,
                                   named=True))
    await _settle()

    living_room, kitchen = _turns(tmp_path)
    assert living_room["voice_room"] is True and "filler" in living_room
    assert kitchen["voice_room"] is False and "filler" not in kitchen


async def test_a_voice_room_with_no_message_says_nothing(tmp_path):
    """Resting state: started and tidied, with no message, the house is silent."""
    model, speaker, channel = ScriptedModel(), Speaker(), Channel()
    agent = _agent(tmp_path, model, speaker=speaker, channel=channel)

    await agent.start()
    await agent.tidy()
    await _settle()

    assert speaker.said == [] and channel.delivered == [] and model.requests == []


# ── In any other room: as before ──────────────────────────────────────────

async def test_a_message_in_another_room_without_the_name_is_not_answered(tmp_path):
    model, speaker, channel = ScriptedModel(), Speaker(), Channel()
    agent = _agent(tmp_path, model, speaker=speaker, channel=channel)

    result = await agent.answer(_from_marge("What's on the shopping list?", room=KITCHEN))
    await _settle()

    assert result is None
    assert speaker.said == [] and channel.delivered == [] and model.requests == []


async def test_an_answer_in_another_room_is_not_spoken_by_voice_mode(tmp_path):
    """Given the kitchen is no voice room. When Marge asks Stacky by name,
    then the answer is in the chat only. There is no filler, and nothing is
    heard."""
    thinking = asyncio.Event()
    model, speaker = ScriptedModel(thinking, "Milk and eggs."), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker, language="en")

    answering = asyncio.create_task(agent.answer(
        _from_marge("Stacky, what's on the shopping list?", room=KITCHEN, named=True)))
    await asyncio.sleep(0.5)  # longer than voice mode waits before its filler
    thinking.set()
    result = await asyncio.wait_for(answering, WAIT)
    await _settle()

    assert result.text == "Milk and eggs." and not result.spoken
    assert speaker.said == []


async def test_aloud_speaks_an_answer_asked_for_in_another_room_once(tmp_path):
    """Given the kitchen is no voice room, and the bot has `aloud`. When Marge
    asks to hear the answer, then only `aloud` speaks it, once."""
    model, speaker = ScriptedModel("$ aloud", "Milk and eggs."), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker, language="en", plugins=("aloud",))

    result = await agent.answer(_from_marge("Stacky, read me the shopping list.",
                                            room=KITCHEN, named=True))
    await asyncio.wait_for(speaker.heard(1), WAIT)
    await _settle()

    assert result.spoken
    assert speaker.said == [("Milk and eggs.", "en")]


async def test_in_a_voice_room_aloud_declines_and_the_answer_is_heard_once(tmp_path):
    """Given the living room is a voice room, and the bot has `aloud`. When
    the model asks to speak (`stack aloud`, `stack ai say`), then it reads
    that every answer is spoken already. Nothing runs. The answer is heard
    once, from voice mode."""
    runner = Runner()
    model = ScriptedModel("$ aloud", "$ ai say Milk and eggs", "Milk and eggs.")
    speaker = Speaker()
    agent = _agent(tmp_path, model, runner=runner, speaker=speaker, language="en",
                   plugins=("aloud",))

    result = await agent.answer(_from_marge("Read me the shopping list."))
    await asyncio.wait_for(speaker.heard(1), WAIT)
    await _settle()

    tool_results = [m["content"] for m in model.requests[-1] if m["role"] == "tool"]
    assert result.spoken
    assert all(IN_A_VOICE_ROOM in text for text in tool_results) and len(tool_results) == 2
    assert runner.lines == []
    assert _texts(speaker).count("Milk and eggs.") == 1


# ── The old bot-wide voice mode ───────────────────────────────────────────

async def test_voice_in_the_settings_is_ignored_with_one_warning(tmp_path, logged):  # noqa: F811
    """Given a settings file that still lists `voice` in its plugins. Then the
    log says once that it is ignored. An ordinary room is not spoken."""
    model, speaker = ScriptedModel("Milk and eggs."), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker, language="en", plugins=("voice",))

    result = await agent.answer(_from_marge("Stacky, what's on the shopping list?",
                                            room=KITCHEN, named=True))
    await _settle()

    warnings = [line for line in logged().splitlines() if "'voice'" in line]
    assert len(warnings) == 1 and "voice room" in warnings[0]
    assert not result.spoken and speaker.said == []


@pytest.mark.parametrize("plugins", [(), ("aloud",)], ids=["no plugins", "aloud"])
async def test_a_voice_room_needs_no_plugin_in_the_settings(tmp_path, plugins):
    model, speaker = ScriptedModel("Milk and eggs."), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker, language="en", plugins=plugins)

    result = await agent.answer(_from_marge("What's on the shopping list?"))
    await asyncio.wait_for(speaker.heard(1), WAIT)

    assert result.spoken and ("Milk and eggs.", "en") in speaker.said


# ── In a text room: answers for the eye ───────────────────────────────────

async def test_a_text_rooms_message_says_so_and_a_voice_rooms_does_not(tmp_path):
    """On the test machine a text room got the voice room's example word for word.
    That example ("18 things, toilet paper first ... Shall I read the
    rest?") is for a voice room. A text room's message says that the room is a text room, in
    one line under 40 tokens. A list that is asked for is then shown whole,
    because of this line."""
    model = ScriptedModel("Milk and eggs.", "Milk and eggs.")
    agent = _agent(tmp_path, model, speaker=Speaker(), language="en")

    await agent.answer(_from_marge("What's on the shopping list?"))
    await agent.answer(_from_marge("Stacky, what's on the shopping list?", room=KITCHEN,
                                   named=True))
    await _settle()

    [living] = _said_in(tmp_path, LIVING_ROOM)
    [kitchen] = _said_in(tmp_path, KITCHEN)
    assert TEXT_ROOM in kitchen and VOICE_ROOM not in kitchen
    assert TEXT_ROOM not in living


async def test_the_shared_prompt_confirms_a_change_without_a_closing_question(tmp_path):
    """The voice example closed a change with the question "Sonst noch was?".
    The model then closed every change with it, in every room."""
    agent = _agent(tmp_path, ScriptedModel(), speaker=Speaker(), language="de")

    assert "Sonst noch was?" not in agent.cache.prompt.system
