"""A restart cuts an answer that was still on its way: the room is told to ask again.

A turn in the background has no message left to replay, because the bot
already took it off the timeline. The bot therefore keeps a marker for the
room on disk while the turn runs. The next start finds the marker, says
what happened and forgets it.

The bot runs as the bot runner loads it, against a stand-in Synapse. The second bot of a test is the same agent after a restart.
"""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

from stacklets.agent.familiar.agent.promotion import Markers

from .matrix_bot import Bot
from .paths import load_bot
from .test_agent_background import AFTER, QUESTION, _bodies, _until, slow_find  # noqa: F401
from .test_agent_contract import WAIT, Channel, ScriptedModel, _agent, _from_ann

CUT = ("Ich konnte deine Frage nicht fertig beantworten, weil ich neu gestartet bin. "
       "Frag mich bitte noch einmal.")


@pytest.fixture
def synapse(httpserver, homeserver):
    """`homeserver`, which also answers a sync and a room's history: nothing new."""
    def answers(path, body):
        httpserver.expect_request(re.compile(path)).respond_with_json(body)

    answers(r"/_matrix/client/[^/]+/sync$",
            {"next_batch": "s1", "rooms": {"join": {}, "invite": {}, "leave": {}}})
    answers(r"/_matrix/client/[^/]+/rooms/[^/]+/messages$",
            {"chunk": [], "start": "s1", "end": "s1"})
    return homeserver


async def _restarted(bot, homeserver, tmp_path) -> Bot:
    """The agent after a restart: the same folders, a new process."""
    await bot.bot.agent.stop()
    return Bot(load_bot(), homeserver, tmp_path, session_dir=bot.bot._session_dir)


async def _starts_and_stops(bot: Bot) -> None:
    """Run the bot from the end of its login until it takes messages, then stop it.

    The framework calls this step with the device that logged in. The unit
    lane has no encryption library, which the login needs.
    """
    bot.bot._running = True
    running = asyncio.create_task(
        bot.bot._sync_until_stopped(SimpleNamespace(sync=bot.bot.client.sync)))
    try:
        await _until(lambda: running.done() or bot.bot._waiting)
        await bot.bot.stop()
        await asyncio.wait_for(running, WAIT)
    finally:
        await bot.close()


async def test_a_restart_that_cut_an_answer_is_told_in_the_room_once(
        bot, synapse, model_server, slow_find, tmp_path):  # noqa: F811
    """Given Homer's question runs in the background, and another one waits for it.
    When the agent restarts, then his room reads once that he should ask
    again. The start after that says nothing."""
    model_server.calls(("stack", {"command": "memory find handy"}))
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    await asyncio.wait_for(bot.types("Und was steht heute an?"), WAIT)
    before = len(synapse.sent)

    second = await _restarted(bot, synapse, tmp_path)
    await _starts_and_stops(second)
    assert _bodies(synapse)[before:] == [CUT]

    third = await _restarted(second, synapse, tmp_path)
    await _starts_and_stops(third)
    assert _bodies(synapse)[before:] == [CUT]


async def test_a_restart_after_the_answer_says_nothing(
        bot, synapse, model_server, slow_find, tmp_path):  # noqa: F811
    """Given the background answer reached the room, then a restart has nothing to tell."""
    model_server.calls(("stack", {"command": "memory find handy"})).answers("Die Hausrat.")
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    slow_find.set()
    await _until(lambda: bot.turns())
    before = len(synapse.sent)

    await _starts_and_stops(await _restarted(bot, synapse, tmp_path))

    assert synapse.sent[before:] == []


@pytest.mark.parametrize("status", [403, 500])
async def test_a_line_the_homeserver_refuses_is_sent_at_the_next_start(
        bot, synapse, model_server, slow_find, tmp_path, status):  # noqa: F811
    """Given Synapse refuses the line, which the Matrix client does not raise.
    Then the bot still starts, and the start after that tells the room once."""
    model_server.calls(("stack", {"command": "memory find handy"}))
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    before = len(synapse.sent)

    synapse.refuses = status
    second = await _restarted(bot, synapse, tmp_path)
    await _starts_and_stops(second)
    assert [m["body"] for m in synapse.refused] == [CUT]

    synapse.refuses = 0
    third = await _restarted(second, synapse, tmp_path)
    await _starts_and_stops(third)
    assert _bodies(synapse)[before:] == [CUT]


@pytest.mark.parametrize("status", [403, 500])
async def test_a_late_answer_the_homeserver_refuses_is_told_at_the_next_start(
        bot, synapse, model_server, slow_find, tmp_path, status):  # noqa: F811
    """Given Synapse refuses the late answer, and the error notice after it.
    Then the record says failed. The next start tells the room once to ask
    again, because it read nothing after the line that promised an answer."""
    model_server.calls(("stack", {"command": "memory find handy"})).answers("Die Hausrat.")
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    before = len(synapse.sent)
    synapse.refuses = status
    slow_find.set()
    await _until(lambda: not bot.bot.agent.conversations.promoted)
    assert "Die Hausrat." in [m.get("body") for m in synapse.refused]
    assert bot.turns()[-1]["failed"] is True

    synapse.refuses = 0
    second = await _restarted(bot, synapse, tmp_path)
    await _starts_and_stops(second)
    third = await _restarted(second, synapse, tmp_path)
    await _starts_and_stops(third)
    assert _bodies(synapse)[before:] == [CUT]


async def test_a_refused_answer_the_room_read_an_error_for_is_not_told_again(
        bot, synapse, model_server, slow_find, tmp_path):  # noqa: F811
    """Given only the answer is refused, for example because it is too long.
    Then the room reads the error notice, and a restart adds nothing."""
    model_server.calls(("stack", {"command": "memory find handy"})).answers("Die Hausrat.")
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    line = len(synapse.sent)
    synapse.refuses, synapse.refuses_what = 413, lambda m: m.get("body") == "Die Hausrat."
    slow_find.set()
    await _until(lambda: not bot.bot.agent.conversations.promoted)
    assert [m["msgtype"] for m in synapse.sent[line:] if "body" in m] == ["m.notice"]
    before = len(synapse.sent)

    await _starts_and_stops(await _restarted(bot, synapse, tmp_path))

    assert synapse.sent[before:] == []


async def test_a_failure_notice_the_homeserver_refuses_is_told_at_the_next_start(
        bot, synapse, model_server, slow_find, tmp_path):  # noqa: F811
    """Given the turn fails and Synapse refuses the notice that says so, then a restart tells it."""
    model_server.calls(("stack", {"command": "memory find handy"})).breaks_off().breaks_off()
    await asyncio.wait_for(bot.types(QUESTION), WAIT)
    before = len(synapse.sent)
    synapse.refuses = 500
    slow_find.set()
    await _until(lambda: not bot.bot.agent.conversations.promoted)

    synapse.refuses = 0
    await _starts_and_stops(await _restarted(bot, synapse, tmp_path))

    assert _bodies(synapse)[before:] == [CUT]


# ── The markers, through the engine ───────────────────────────────────────

def _slow_agent(tmp_path, model, channel):
    agent = _agent(tmp_path, model, channel=channel, language="en")
    agent.promotion.after = AFTER
    return agent


async def test_the_line_goes_to_the_thread_in_the_questions_language(tmp_path):
    """The marker keeps the thread and the language, because the question is gone."""
    cut = _slow_agent(tmp_path, ScriptedModel(asyncio.Event()), Channel())
    await cut.answer(_from_ann(
        "Welche Versicherung zahlt, wenn das Handy von Bart ins Wasser gefallen ist?", thread="$root"))
    await cut.stop()

    channel = Channel()
    await _slow_agent(tmp_path, ScriptedModel(), channel).tell_cut_answers()

    [(message, line)] = channel.lines
    assert (message.thread, line) == ("$root", CUT)


async def test_the_marker_stays_until_the_last_waiting_message_is_answered(tmp_path):
    """Given the first answer is delivered and a second message still runs.
    When a restart cuts the second, then the room is told."""
    first = asyncio.Event()
    cut = _slow_agent(tmp_path, ScriptedModel(first, "One.", asyncio.Event()), delivered := Channel())
    await cut.answer(_from_ann("first"))
    await cut.answer(_from_ann("second"))
    first.set()
    await _until(lambda: delivered.delivered)
    await cut.stop()

    channel = Channel()
    await _slow_agent(tmp_path, ScriptedModel(), channel).tell_cut_answers()

    assert len(channel.lines) == 1


async def test_a_later_answer_does_not_hide_one_that_never_came(tmp_path):
    """Given the first answer is refused and the one that waited is delivered.
    Then the next start still tells the room about the first."""
    class RefusesOne(Channel):
        async def deliver(self, message, result):
            if result.text == "One.":
                raise RuntimeError("refused")
            return await super().deliver(message, result)

        async def failed(self, message, error):
            raise RuntimeError("refused")

    first, refusing = asyncio.Event(), RefusesOne()
    agent = _slow_agent(tmp_path, ScriptedModel(first, "One.", "Two."), refusing)
    await agent.answer(_from_ann("first"))
    await agent.answer(_from_ann("second"))
    first.set()
    await _until(lambda: not agent.conversations.promoted)
    assert [r.text for _, r in refusing.delivered] == ["Two."]

    channel = Channel()
    await _slow_agent(tmp_path, ScriptedModel(), channel).tell_cut_answers()
    assert len(channel.lines) == 1


async def test_a_failure_told_in_the_room_leaves_no_marker(tmp_path):
    """The room already read that the turn failed, and it is not told a second time."""
    thinking, channel = asyncio.Event(), Channel()
    broken = RuntimeError("500")
    agent = _slow_agent(tmp_path, ScriptedModel(thinking, broken, broken), channel)
    await agent.answer(_from_ann("first"))
    thinking.set()
    await _until(lambda: channel.failures and not agent.conversations.promoted)

    lines = len(channel.lines)
    await agent.tell_cut_answers()
    assert len(channel.lines) == lines


async def test_a_line_that_cannot_be_sent_is_tried_at_the_next_start(tmp_path):
    """Given the chat refuses the line, then the start goes on and the marker stays."""
    class Down(Channel):
        async def say(self, message, line):
            raise OSError("no connection")

    cut = _slow_agent(tmp_path, ScriptedModel(asyncio.Event()), Channel())
    await cut.answer(_from_ann("first"))
    await cut.stop()

    await _slow_agent(tmp_path, ScriptedModel(), Down()).tell_cut_answers()
    channel = Channel()
    await _slow_agent(tmp_path, ScriptedModel(), channel).tell_cut_answers()

    assert len(channel.lines) == 1


def test_a_damaged_marker_does_not_hide_the_others(tmp_path):
    """The start skips a file it cannot read, and finds the marker beside it."""
    markers = Markers(tmp_path)
    markers.write(_from_ann("first"), "en")
    (tmp_path / "broken.json").write_text("{")

    assert [(m.room, language) for m, language in markers.leftovers()] == [
        (_from_ann("first").room, "en")]
