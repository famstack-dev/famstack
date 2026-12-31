"""A slow turn moves to the background, and the bot stays free for everyone else.

The framework hands the bot one message at a time, across all rooms.
Homer asks something that takes a while. After a short wait the room reads
that the answer comes later, and the handler returns. Marge is answered
meanwhile, and Homer's answer comes when it is ready.

The first tests run the bot as the bot runner loads it. A `stack` command
holds the turn up until the test releases it. The rest build the Agent
with the fake ports of its contract tests, for what the engine promises.
`AFTER` stands in for the 15 seconds.
"""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

from stacklets.agent.familiar.kernel import LANGUAGES, Message, TurnFailed
from stacklets.agent.familiar.sessions import Conversation

from .matrix_bot import FAMILY, MARGE
from .test_agent_contract import (
    DM, FAMILY as PEOPLE, KITCHEN, WAIT, Channel, Runner, ScriptedModel, Speaker, _agent,
    _from_ann, _said_in, _turns)
from .test_agent_own_runtime import StackServer

AFTER = 0.1  # seconds until a turn counts as slow
# The same for a turn that must get something done before: a busy machine needs longer.
AFTER_SOME_WORK = 1.0
QUESTION = "Welche Versicherung zahlt ein kaputtes Handy?"
ON_IT = "Das dauert etwas länger. Ich schreibe dir, sobald ich es habe."
STILL_BUSY = "Ich bin noch bei deiner letzten Frage. Danach antworte ich hierauf."
ON_IT_EN = LANGUAGES.text("background", "en")
STILL_BUSY_EN = LANGUAGES.text("still_busy", "en")


async def _until(condition) -> None:
    """Wait until `condition()` holds, at most `WAIT` seconds."""
    async with asyncio.timeout(WAIT):
        while not condition():
            await asyncio.sleep(0.01)


# ── The bot, as the bot runner loads it ───────────────────────────────────

@pytest.fixture
def slow_find(bot):
    """The stack's API: `memory find` answers once the returned event is set."""
    release = threading.Event()

    def reply(argv: list[str]) -> str:
        if argv[:2] == ["memory", "find"]:
            release.wait(10)
        return "insurance-1  document  2026-01-02  Hausrat\n"

    server = StackServer(reply=reply)
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    bot.bot.agent.promotion.after = AFTER
    yield release
    release.set()
    server.close()


def _bodies(homeserver) -> list[str]:
    return [m["body"] for m in homeserver.sent if "body" in m]


async def test_another_room_is_answered_while_a_slow_turn_runs(bot, homeserver, model_server,
                                                               slow_find):
    """Given Homer's question runs a slow command.
    When the wait is over, then his room reads that the answer comes later.
    The bot takes the next message, and Marge is answered at once. Homer's
    answer comes when his turn ends, and each record names its own events."""
    model_server.calls(("stack", {"command": "memory find handy"}))
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    assert _bodies(homeserver) == [ON_IT]

    model_server.answers("Der Timer läuft.")
    bot.bot.agent.promotion.after = WAIT  # Marge's turn stays in the foreground
    await asyncio.wait_for(bot.types("Stacky, Timer 12 Minuten", room=FAMILY, sender=MARGE), WAIT)
    assert _bodies(homeserver) == [ON_IT, "Der Timer läuft."]

    model_server.answers("Die Hausratversicherung.")
    slow_find.set()
    await _until(lambda: len(bot.turns()) == 2)

    assert _bodies(homeserver)[2:] == ["Die Hausratversicherung."]
    marge, homer = bot.turns()
    assert (marge["person"], marge["sent"]) == ("marge", ["$sent-2"])
    assert (homer["person"], homer["sent"]) == ("homer", ["$sent-1", "$sent-3"])


async def test_a_message_in_the_busy_room_is_answered_after_the_first(bot, homeserver,
                                                                      model_server, slow_find):
    """Given Homer's first question still runs in the background.
    When he writes again, then the room reads at once that his turn comes
    next. Both questions are answered in order."""
    model_server.calls(("stack", {"command": "memory find handy"}))
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    await asyncio.wait_for(bot.types("Und was steht heute an?"), WAIT)
    assert _bodies(homeserver) == [ON_IT, STILL_BUSY]

    model_server.answers("Die Hausratversicherung.").answers("Heute steht nichts an.")
    slow_find.set()
    await _until(lambda: len(bot.turns()) == 2)

    assert _bodies(homeserver)[2:] == ["Die Hausratversicherung.", "Heute steht nichts an."]
    history = json.dumps(model_server.requests[-1]["messages"], ensure_ascii=False)
    assert ON_IT not in history and STILL_BUSY not in history


async def test_a_voice_messages_late_answer_still_quotes_what_was_heard(bot, homeserver,
                                                                        model_server, slow_find):
    """The late answer quotes the whole transcript, with the bot's name in it.
    The line that says the answer comes later quotes nothing."""
    model_server.calls(("stack", {"command": "memory find handy"})).answers("Die Hausrat.")
    await asyncio.wait_for(bot.speaks(f"Stacky, {QUESTION}"), WAIT)
    slow_find.set()
    await _until(lambda: bot.turns())

    assert _bodies(homeserver) == [ON_IT, f"> Stacky, {QUESTION}\n\nDie Hausrat."]


async def test_the_line_replaces_the_status_notice_for_good(bot, homeserver, model_server,
                                                            slow_find):
    """Given the room already reads what the bot is doing.
    Then the line that the answer comes later takes that notice's place,
    and no later round of tools writes over it."""
    for command in ("list show a", "list show b", "find handy", "find vertrag"):
        model_server.calls(("stack", {"command": f"memory {command}"}))
    model_server.answers("Die Hausrat.")
    bot.bot.agent.promotion.after = AFTER_SOME_WORK
    await asyncio.wait_for(bot.types(QUESTION), 2 * WAIT)
    slow_find.set()
    await _until(lambda: bot.turns())

    status, line, answer = homeserver.sent
    assert status["msgtype"] == "m.notice"
    assert line["m.new_content"]["body"] == ON_IT
    assert line["m.relates_to"] == {"rel_type": "m.replace", "event_id": status["event_id"]}
    assert answer["body"] == "Die Hausrat."


async def test_the_line_is_a_message_of_its_own_when_the_notice_does_not_take_it(
        bot, homeserver, model_server, slow_find):
    """Given Synapse refuses the edit that puts the line in the notice's place.
    Then the room reads the line as a new notice."""
    for command in ("list show a", "list show b", "find handy"):
        model_server.calls(("stack", {"command": f"memory {command}"}))
    homeserver.refuses, homeserver.refuses_what = 500, lambda m: "m.new_content" in m
    bot.bot.agent.promotion.after = AFTER_SOME_WORK
    await asyncio.wait_for(bot.types(QUESTION), 2 * WAIT)

    assert len(homeserver.refused) == 1
    assert _bodies(homeserver)[-1] == ON_IT


async def test_a_quick_answer_the_homeserver_refuses_is_told_as_a_failure(bot, homeserver,
                                                                          model_server):
    """Given Synapse refuses the answer of a turn in the foreground.
    Then the room reads the error notice, and the record says failed."""
    homeserver.refuses, homeserver.refuses_what = 413, lambda m: m.get("body") == "Milch."
    model_server.answers("Milch.")
    await bot.types("Was steht auf der Liste?")

    assert homeserver.sent[-1]["msgtype"] == "m.notice"
    assert bot.turns()[-1]["failed"] is True


async def test_a_turn_that_fails_in_the_background_is_told_in_the_room(bot, homeserver,
                                                                       model_server, slow_find):
    """Given no handler waits for the turn any more.
    When the model breaks off twice, then the room reads the error notice
    of a failure in the foreground. The record says failed."""
    model_server.calls(("stack", {"command": "memory find handy"})).breaks_off().breaks_off()
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    slow_find.set()
    await _until(lambda: any(m.get("m.relates_to", {}).get("key") == "❌" for m in homeserver.sent)
                 and len(_bodies(homeserver)) == 2)

    assert bot.turns()[-1]["failed"] is True
    assert homeserver.sent[-1]["msgtype"] == "m.notice"


# ── The engine, with fake ports ───────────────────────────────────────────

def _slow_agent(tmp_path, model, **ports):
    agent = _agent(tmp_path, model, language="en", **ports)
    agent.promotion.after = AFTER
    return agent


def _from_bob(text: str) -> Message:
    return Message(room=KITCHEN, sender="@bob:example", text=text, audience=PEOPLE, named=True)


async def test_a_background_turn_asks_the_model_only_when_nobody_waits(tmp_path):
    """Given Ann's turn is in the background and Bob's runs in the foreground.
    When Ann's command ends, then her next model call waits for Bob's
    answer. The engine reads one prompt at a time."""
    found, bob_answered = asyncio.Event(), asyncio.Event()

    class SlowFind(Runner):
        async def run(self, argv, **who):
            if argv[:2] != ["memory", "find"]:
                return await super().run(argv, **who)
            await found.wait()
            return "insurance-1", 0

    model = ScriptedModel("$ memory find phone", bob_answered, "The timer runs.",
                          "The household insurance.")
    channel = Channel()
    agent = _slow_agent(tmp_path, model, runner=SlowFind(), channel=channel)

    assert await agent.answer(_from_ann("Which insurance covers a broken phone?")) is None
    agent.promotion.after = WAIT  # Bob's turn stays in the foreground
    bob = asyncio.create_task(agent.answer(_from_bob("Set a timer")))
    await asyncio.wait_for(model.asked(2), WAIT)
    found.set()
    await asyncio.sleep(AFTER / 2)
    assert len(model.requests) == 2, "Ann's turn waits"

    bob_answered.set()
    assert (await asyncio.wait_for(bob, WAIT)).text == "The timer runs."
    await _until(lambda: len(channel.delivered) == 2)
    assert channel.delivered[1][1].text == "The household insurance."


async def test_a_background_turn_that_never_gets_its_turn_ends_and_says_so(tmp_path):
    """Given a foreground turn that does not end before the background turn's time is up.
    Then the background turn fails, and the channel is told."""
    found, never = asyncio.Event(), asyncio.Event()

    class SlowFind(Runner):
        async def run(self, argv, **who):
            if argv[:2] != ["memory", "find"]:
                return await super().run(argv, **who)
            await found.wait()
            return "insurance-1", 0

    model, channel = ScriptedModel("$ memory find phone", never), Channel()
    agent = _slow_agent(tmp_path, model, runner=SlowFind(), channel=channel)
    agent.promotion.seconds = 4 * AFTER
    await agent.answer(_from_ann("Which insurance covers a broken phone?"))
    agent.promotion.after = WAIT  # Bob's turn stays in the foreground
    bob = asyncio.create_task(agent.answer(_from_bob("Set a timer")))
    found.set()

    await _until(lambda: channel.failures)
    [(message, error)] = channel.failures
    assert message.room == DM and isinstance(error, TurnFailed)
    assert len(model.requests) == 2, "the retry waited too"
    bob.cancel()


async def test_a_turn_that_just_ended_is_answered_without_the_line(tmp_path):
    """A turn within the wait is answered as before: one answer, and no line."""
    channel = Channel()
    agent = _slow_agent(tmp_path, ScriptedModel("Milk."), channel=channel)
    agent.promotion.after = AFTER_SOME_WORK

    result = await agent.answer(_from_ann("What's on the list?"))
    await asyncio.sleep(AFTER_SOME_WORK + AFTER)

    assert [r for _, r in channel.delivered] == [result] and channel.lines == []


async def test_the_answer_never_comes_before_the_line_that_announces_it(tmp_path):
    """Given the turn ends while the line is still on its way to the room.
    Then the answer waits for it."""
    thinking, order = asyncio.Event(), []

    class SlowChannel(Channel):
        async def say(self, message, line):
            thinking.set()
            await asyncio.sleep(AFTER)
            order.append(line)

        async def deliver(self, message, result):
            order.append(result.text)
            return await super().deliver(message, result)

    agent = _slow_agent(tmp_path, ScriptedModel(thinking, "Milk."), channel=SlowChannel())
    await agent.answer(_from_ann("What's on the list?"))
    await _until(lambda: _turns(tmp_path))

    assert order == [ON_IT_EN, "Milk."]


async def test_the_room_stays_busy_until_its_last_waiting_message_is_answered(tmp_path):
    """Given a message that waited is itself slow.
    Then the next one is told so too, and never holds the bot. When all are
    answered, the room is an ordinary room again."""
    first, second, channel = asyncio.Event(), asyncio.Event(), Channel()
    model = ScriptedModel(first, "One.", second, "Two.", "Three.", "Four.")
    agent = _slow_agent(tmp_path, model, channel=channel)
    await agent.answer(_from_ann("first"))
    await agent.answer(_from_ann("second"))
    first.set()
    await asyncio.wait_for(model.asked(2), WAIT)

    assert await asyncio.wait_for(agent.answer(_from_ann("third")), WAIT) is None
    second.set()
    await _until(lambda: len(_turns(tmp_path)) == 3)
    await asyncio.sleep(0)

    assert [line for _, line in channel.lines] == [ON_IT_EN, STILL_BUSY_EN, STILL_BUSY_EN]
    assert [r.text for _, r in channel.delivered] == ["One.", "Two.", "Three."]
    agent.promotion.after = WAIT
    assert (await agent.answer(_from_ann("fourth"))).text == "Four."


async def test_a_message_not_for_the_bot_gets_no_line_in_a_busy_room(tmp_path):
    """Given a background turn in the kitchen.
    When Ann writes to Bob there, then nothing is said and nothing waits."""
    thinking, channel = asyncio.Event(), Channel()
    agent = _slow_agent(tmp_path, ScriptedModel(thinking, "The timer runs."), channel=channel)
    await agent.answer(_from_bob("Set a timer"))

    await agent.answer(_from_ann("Bob, are you coming?", room=KITCHEN, audience=PEOPLE))
    thinking.set()
    await _until(lambda: _turns(tmp_path))

    assert [line for _, line in channel.lines] == [ON_IT_EN]
    assert len(_said_in(tmp_path, KITCHEN)) == 1


async def test_a_thread_of_a_busy_room_is_its_own_conversation(tmp_path):
    """A message in a thread does not wait for the room, because a thread keeps its own history."""
    thinking, channel = asyncio.Event(), Channel()
    model = ScriptedModel(thinking, "Late.")
    agent = _slow_agent(tmp_path, model, channel=channel)
    await agent.answer(_from_ann("Which insurance?"))
    agent.promotion.after = WAIT

    in_thread = asyncio.create_task(agent.answer(_from_ann("And here?", thread="$root")))
    await asyncio.wait_for(model.asked(2), WAIT)

    assert [line for _, line in channel.lines] == [ON_IT_EN]
    in_thread.cancel()
    await agent.stop()


async def test_a_voice_room_hears_the_line_and_then_the_answer(tmp_path):
    """Given a voice room.
    Then the house hears that the answer comes later. After that it hears
    no status line, only the answer."""
    thinking, speaker = asyncio.Event(), Speaker()
    agent = _slow_agent(tmp_path, ScriptedModel(thinking, "$ memory find phone", "The household."),
                        speaker=speaker)
    message = Message(room=KITCHEN, sender="@ann:example", text="Which insurance covers a phone?",
                      audience=PEOPLE, voice_room=True)
    await agent.answer(message)
    await _until(lambda: (ON_IT_EN, "en") in speaker.said)
    thinking.set()
    await _until(lambda: speaker.said[-1] == ("The household.", "en"))

    said = [text for text, _ in speaker.said]
    assert said.index(ON_IT_EN) == len(said) - 2


async def test_a_background_turns_history_is_that_of_any_turn(tmp_path):
    """The conversation keeps the question, the call, its result and the answer.
    Neither fixed line is in it."""
    thinking = asyncio.Event()
    agent = _slow_agent(tmp_path, ScriptedModel(thinking, "$ memory find phone", "The household."))
    await agent.answer(_from_ann("Which insurance covers a phone?"))
    thinking.set()
    await _until(lambda: _turns(tmp_path))

    talk = Conversation.open(tmp_path / "conversations", DM, "famstack")
    assert [m["role"] for m in talk.messages] == ["user", "assistant", "tool", "assistant"]


async def test_stopping_the_agent_ends_its_background_turns(tmp_path):
    """Given a turn in the background and a message that waits for it.
    When the agent stops, then neither runs on."""
    never, channel = asyncio.Event(), Channel()
    agent = _slow_agent(tmp_path, ScriptedModel(never), channel=channel)
    await agent.answer(_from_ann("first"))
    await agent.answer(_from_ann("second"))

    await asyncio.wait_for(agent.stop(), WAIT)

    assert not agent.conversations.busy and not agent.conversations.promoted
    assert channel.delivered == [] and channel.failures == []
