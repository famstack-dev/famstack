"""The Agent's contract: what a person sees and hears, also when something goes wrong.

Each case of the developer guide's failure table (`docs/README.md`) is a
test here. The edge cases are numbered in the test names (`e1` to `e17`,
`f2`, `f3`).
The tests build the Agent as a channel does, with `build_agent`, from fake
ports. The fakes are a scripted model and a command runner with fixed
answers. A speaker and a channel record, and a context source can be down. They wait
on events the fakes set, never on a count of loop turns.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Sequence

import pytest
from .paths import STACKY  # sets up the import path for famstack's `stack`
from stack.ai.language import written_in

from stacklets.agent.familiar.agent import Settings, build_agent  # noqa: E402
from stacklets.agent.familiar.kernel import LANGUAGES, Message, Plugin, Ports, TurnFailed  # noqa: E402
from stacklets.agent.familiar.model import Done, Reply, TextDelta, ToolCall, Usage, profile_for  # noqa: E402
from stacklets.agent.familiar.presence.fillers import PhraseBook  # noqa: E402
from stacklets.agent.familiar.sessions import Conversation  # noqa: E402

COMMANDS = (("stack memory list show|create ...", "Show and change the lists"),
            ("stack memory find <words>", "Find cards"))
DOCS = ("### stack memory find\n\nFind cards by their words, the newest first.",)
DM = "!dm-ann:example"
KITCHEN = "!kitchen:example"
# The model puts milk on the groceries list.
ADD_MILK = ("change_list", {"action": "add", "list": "groceries", "items": ["milk"]})
FAMILY = ("ann", "bob", "cara")
# The opener of a long wait: "One moment."
ONE_MOMENT = PhraseBook.load().matching("en", kind="any", wait="long")[0].text
WAIT = 2.0  # seconds a test waits for an event before it fails


# ── Fake ports ────────────────────────────────────────────────────────────

class ScriptedModel:
    """The `Model` port, answering each request with the next step of its script.

    A step is one of these:

    - the answer's text;
    - `"$ <command line>"`, a call to `stack`;
    - `(name, fields)`, a call to a typed tool;
    - an exception to raise;
    - an `asyncio.Event` to wait for before the next step.

    A request after the last step fails the test. A probe answers as
    the engine does: the prompt's tokens from its size, cached in whole
    blocks of 4,096. `gate` holds back probes: all of them, or with
    `gate_history` only those that carry a conversation's history (a
    warm-up's).
    """

    model = "Qwen3.6-35B-A3B"
    profile = profile_for("Qwen3.6-35B-A3B")

    def __init__(self, *steps, gate: asyncio.Event | None = None, gate_history: bool = False):
        self.steps = list(steps)
        self.requests: list[list[dict]] = []
        self.tool_lists: list[list[dict]] = []  # the tools each request offered
        self.probes: list[list[dict]] = []
        self.gate, self.gate_history = gate, gate_history
        self.probing = asyncio.Event()  # set when a held-back probe waits
        self._asked = asyncio.Condition()

    async def asked(self, count: int) -> None:
        """Wait until the model has had `count` requests."""
        async with self._asked:
            await self._asked.wait_for(lambda: len(self.requests) >= count)

    async def _next(self, messages: list[dict]) -> Reply:
        async with self._asked:
            self.requests.append(messages)
            self._asked.notify_all()
        assert self.steps, "the model's script ran out"
        step = self.steps.pop(0)
        while isinstance(step, asyncio.Event):
            await step.wait()
            assert self.steps, "the model's script ran out"
            step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, tuple):
            name, fields = step
            arguments = json.dumps(fields, ensure_ascii=False)
            call = ToolCall(id=f"c{len(self.requests)}", name=name, raw_arguments=arguments,
                            arguments=fields)
            return Reply("", (call,), "tool_calls", Usage(), {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": call.id, "type": "function",
                                "function": {"name": name, "arguments": arguments}}]})
        if step.startswith("$ "):
            arguments = json.dumps({"command": step[2:]})
            call = ToolCall(id=f"c{len(self.requests)}", name="stack", raw_arguments=arguments,
                            arguments={"command": step[2:]})
            return Reply("", (call,), "tool_calls", Usage(), {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": call.id, "type": "function",
                                "function": {"name": "stack", "arguments": arguments}}]})
        return Reply(step, (), "stop", Usage(), {"role": "assistant", "content": step})

    async def stream(self, messages, tools):
        self.tool_lists.append(tools)
        reply = await self._next(messages)
        if reply.text:
            yield TextDelta(reply.text)
        yield Done(reply)

    async def reply(self, messages, tools, *, max_tokens=None) -> Reply:
        return await self._next(messages)

    async def probe(self, messages, tools) -> Reply:
        self.probes.append(messages)
        if self.gate and (not self.gate_history or len(messages) > 2):
            self.probing.set()
            await self.gate.wait()
        tokens = int((len(json.dumps(messages)) + len(json.dumps(tools))) / 3.5)
        return Reply("", (), "length", Usage(prompt_tokens=tokens,
                                             cached_tokens=tokens // 4096 * 4096), {})


class Runner:
    """The `CommandRunner` port: fixed answers by the start of the command line."""

    def __init__(self, **answers):
        self.answers = {start.replace("_", " "): answer for start, answer in answers.items()}
        self.lines: list[str] = []
        # The people each line went out for.
        self.audiences: list[tuple[str, ...]] = []

    async def run(self, argv: list[str], *, person: str = "",
                  audience: Sequence[str] = ()) -> tuple[str, int]:
        line = " ".join(argv)
        self.lines.append(line)
        self.audiences.append(tuple(audience))
        for start, answer in self.answers.items():
            if line.startswith(start):
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        return "ok", 0


class NoLists:
    """The `Lists` port of a bot whose lists service is down."""

    async def change(self, request, *, person: str, audience: Sequence[str]) -> dict:
        raise OSError("the lists do not answer")


class WorkingLists:
    """The `Lists` port of a bot whose lists service adds every item."""

    async def change(self, request, *, person: str, audience: Sequence[str]) -> dict:
        return {"action": "add", "said": f"added {'; '.join(request['items'])} to Groceries",
                "after": [{"list": "groceries", "changed": True}]}


class Speaker:
    """The `Speaker` port: records what is said, or fails."""

    def __init__(self, fails: bool = False):
        self.said: list[tuple[str, str]] = []
        self.fails = fails
        self._heard = asyncio.Condition()

    async def heard(self, count: int) -> None:
        """Wait until `count` utterances were said."""
        async with self._heard:
            await self._heard.wait_for(lambda: len(self.said) >= count)

    async def say(self, text: str, language: str) -> None:
        if self.fails:
            raise RuntimeError("ai say: no audio device")
        async with self._heard:
            self.said.append((text, language))
            self._heard.notify_all()


class Context:
    """The `ContextSource` port: shared facts and list titles, or down."""

    def __init__(self, *facts: str, down: bool = False):
        self.facts, self.down = list(facts), down

    async def shared_context(self):
        if self.down:
            raise OSError("the cards API does not answer")
        return self.facts

    async def message_context(self, message):
        return []

    async def list_titles(self, message):
        return {} if self.down else {"groceries": "Groceries"}

    async def greeting(self, message):
        return f"Say in one sentence what you can do in the room {message.room_name}."


class Channel:
    """The `Channel` port: it records each delivery and names the events it sent.

    It resolves a message as it is, and records it. It records the fixed
    lines and the failures of background turns too.
    """

    def __init__(self):
        self.delivered: list[tuple[Message, object]] = []
        self.lines: list[tuple[Message, str]] = []
        self.failures: list[tuple[Message, Exception]] = []
        self.resolved: list[Message] = []

    async def deliver(self, message, result) -> list[str]:
        self.delivered.append((message, result))
        return [f"$sent-{len(self.delivered)}"]

    async def say(self, message, line) -> None:
        self.lines.append((message, line))

    async def failed(self, message, error) -> None:
        self.failures.append((message, error))

    async def sent_by_agent(self, room: str, event_id: str) -> bool:
        return event_id.startswith("$sent-")

    async def resolve(self, message, *, new_thread):
        self.resolved.append(message)
        return message


@pytest.fixture
def logged():
    """familiar's log, whatever another test did to its propagation."""
    records: list[logging.LogRecord] = []

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(record)

    agent_log = logging.getLogger("agent")
    handler, level = Keep(level=logging.DEBUG), agent_log.level
    agent_log.addHandler(handler)
    agent_log.setLevel(logging.DEBUG)
    yield lambda: "\n".join(f"{r.name} {r.getMessage()}" for r in records)
    agent_log.removeHandler(handler)
    agent_log.setLevel(level)


def _agent(tmp_path, model, *, runner=None, lists=None, speaker=None, context=None, channel=None,
           extra=(), **settings):
    ports = Ports(model=model, commands=runner or Runner(), lists=lists or NoLists(), speaker=speaker,
                  context=context or Context("Ann (ann), Bob (bob) and Cara (cara) use this server."),
                  channel=channel or Channel(), detect_language=written_in)
    fields = {"name": "Stacky", "tool": "stack", "namespace": "famstack", "commands": COMMANDS, "command_docs": DOCS, **settings}
    return build_agent(Settings(records=tmp_path, profile=STACKY, **fields), ports, plugins=extra)


def _from_ann(text: str, *, room: str = DM, audience=("ann",), **fields) -> Message:
    return Message(room=room, sender="@ann:example", text=text, audience=audience, **fields)


def _said_in(tmp_path, key: str) -> list[str]:
    """What people said in the conversation, as the model sees it."""
    talk = Conversation.open(tmp_path / "conversations", key, "famstack")
    return [m["content"] for m in talk.messages if m["role"] == "user"]


def _turns(tmp_path) -> list[dict]:
    path = tmp_path / "turns.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# ── Answer or stay quiet ──────────────────────────────────────────────────

async def test_e1_a_message_not_for_the_bot_changes_nothing(tmp_path):
    """Given a group room and a message that does not name the bot, then nothing is said.

    No turn is recorded, and the conversation stays the same.
    """
    model, channel = ScriptedModel(), Channel()
    agent = _agent(tmp_path, model, channel=channel)

    result = await agent.answer(_from_ann("who has the car keys?", room=KITCHEN, audience=FAMILY))

    assert result is None
    assert model.requests == [] and channel.delivered == [] and channel.resolved == []
    assert _turns(tmp_path) == []
    assert not Conversation.exists(tmp_path / "conversations", KITCHEN)


async def test_d2_an_open_question_takes_the_answer_without_the_name(tmp_path):
    """Given the bot asked Ann a question in a group room, then her answer is for the bot.

    This is also true when the answer does not name the bot.
    """
    model = ScriptedModel("Which list, Ann?", "Milk is on it.")
    agent = _agent(tmp_path, model)

    await agent.answer(_from_ann("add milk", room=KITCHEN, audience=FAMILY, named=True))
    result = await agent.answer(_from_ann("the groceries list", room=KITCHEN, audience=FAMILY))

    assert result is not None and result.text == "Milk is on it."


async def test_d1_a_read_in_a_group_room_shows_only_what_its_people_may_read(tmp_path):
    """Given a group room of Ann, Bob and Cara, then a search of the shared memory is for all three."""
    runner = Runner(memory_find=("note-1  note  2026-10-30  Report card", 0))
    agent = _agent(tmp_path, ScriptedModel("$ memory find report card", "One card."), runner=runner)

    await agent.answer(_from_ann("find the report card", room=KITCHEN, audience=FAMILY, named=True))

    assert runner.lines == ["memory find report card"]
    assert runner.audiences == [FAMILY]


# ── The cache: never waiting for it ───────────────────────────────────────

async def test_e2_a_message_during_calibration_is_answered_at_once_and_waits_long(tmp_path):
    """Given calibration still probing the model, then a message is answered without waiting for it.

    In a voice room, voice mode first says "One moment.". The engine is busy.
    """
    busy = asyncio.Event()
    model, speaker = ScriptedModel("Hello Ann.", gate=busy), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker)
    starting = asyncio.create_task(agent.start())
    await asyncio.wait_for(model.probing.wait(), WAIT)

    result = await asyncio.wait_for(agent.answer(_from_ann("hello there", voice_room=True)), WAIT)
    await asyncio.wait_for(speaker.heard(1), WAIT)
    busy.set()
    await starting

    assert result.text == "Hello Ann."
    assert speaker.said[0] == (ONE_MOMENT, "en")


async def test_e2_a_message_during_a_warm_up_is_answered_at_once_and_waits_long(tmp_path):
    """Given the warm-up after a start reads another long conversation, then a message is answered at once.

    Voice mode treats the wait as a long one, because the warm-up keeps the engine busy.
    """
    await _agent(tmp_path, ScriptedModel("Morning.")).answer(
        _from_ann("good morning " + "word " * 3000, room=KITCHEN, audience=FAMILY, named=True))
    busy = asyncio.Event()
    model, speaker = ScriptedModel("Hello Ann.", gate=busy, gate_history=True), Speaker()
    agent = _agent(tmp_path, model, speaker=speaker)
    starting = asyncio.create_task(agent.start())
    await asyncio.wait_for(model.probing.wait(), WAIT)

    result = await asyncio.wait_for(agent.answer(_from_ann("hello there", voice_room=True)), WAIT)
    await asyncio.wait_for(speaker.heard(1), WAIT)
    busy.set()
    await starting

    assert result.text == "Hello Ann."
    assert speaker.said[0] == (ONE_MOMENT, "en")


async def test_resting_state_no_message_no_model_call_after_the_start(tmp_path):
    """Given no message, when the agent has started and tidies, then nothing is said.

    No model call runs after the calibration and the warm-up of the start.
    """
    model, speaker, channel = ScriptedModel(), Speaker(), Channel()
    agent = _agent(tmp_path, model, speaker=speaker, channel=channel)

    await agent.start()
    probes = len(model.probes)
    await agent.tidy()
    await agent.tidy()

    assert len(model.probes) == probes and model.requests == []
    assert speaker.said == [] and channel.delivered == []


# ── One turn per conversation, records after delivery ─────────────────────

async def test_e3_a_second_message_waits_for_the_running_turn(tmp_path):
    """Given a turn running in a conversation, then a second message in it waits.

    The second message is answered after the first. Two turns never run at once.
    """
    first_done = asyncio.Event()
    model = ScriptedModel(first_done, "First answer.", "Second answer.")
    agent = _agent(tmp_path, model)

    first = asyncio.create_task(agent.answer(_from_ann("what's on today?")))
    await asyncio.wait_for(model.asked(1), WAIT)
    second = asyncio.create_task(agent.answer(_from_ann("and tomorrow?")))
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(asyncio.shield(model.asked(2)), 0.3)
    first_done.set()

    assert (await first).text == "First answer."
    assert (await second).text == "Second answer."
    assert _said_in(tmp_path, DM)[-2].startswith("Ann: what's on today?")


async def test_d2_the_record_names_the_events_the_channel_sent(tmp_path):
    """Given a turn answered, then its record names the events the channel sent.

    A reaction to the answer finds its turn, because the record names its events.
    """
    agent = _agent(tmp_path, ScriptedModel("Milk and eggs."))

    await agent.answer(_from_ann("what's on the groceries list?", event_id="$ask"))

    [turn] = _turns(tmp_path)
    assert (turn["event"], turn["sent"]) == ("$ask", ["$sent-1"])


async def test_d7_a_replayed_message_is_added_once(tmp_path):
    """Given the channel gives a message again after a restart, then its conversation holds it once."""
    agent = _agent(tmp_path, ScriptedModel("Milk.", "Milk."))

    await agent.answer(_from_ann("what's on the groceries list?", event_id="$ask"))
    await agent.answer(_from_ann("what's on the groceries list?", event_id="$ask"))

    assert len([m for m in _said_in(tmp_path, DM) if "groceries list?" in m]) == 1


# ── The model server fails ────────────────────────────────────────────────

async def test_e4_a_reply_broken_off_twice_fails_the_turn_and_keeps_the_message(tmp_path):
    """Given the model server breaks off a reply twice, then the turn fails.

    The second break happens on the plain retry. The channel posts its error
    line. The person's message stays in the conversation. The record marks
    the turn as failed.
    """
    broken = RuntimeError("500 incomplete_tool_call")
    model = ScriptedModel(broken, broken)
    agent = _agent(tmp_path, model)

    with pytest.raises(TurnFailed):
        await agent.answer(_from_ann("what's on the groceries list?"))

    assert len(model.requests) == 2  # the reply, then once more: never a third time
    assert _said_in(tmp_path, DM)[-1].startswith("Ann: what's on the groceries list?")
    assert _turns(tmp_path)[-1]["failed"] is True


async def test_e4_a_reply_broken_off_once_is_asked_for_again(tmp_path):
    """Given the model server breaks off a reply once, then the turn asks once more."""
    model = ScriptedModel(RuntimeError("500 incomplete_tool_call"), "Milk.")
    agent = _agent(tmp_path, model)

    assert (await agent.answer(_from_ann("what's on the groceries list?"))).text == "Milk."
    assert len(model.requests) == 2


async def test_d3_a_turn_that_fails_after_a_change_delivers_the_change(tmp_path):
    """Given a change worked and the model server then fails twice, then the runtime tells the change.

    No model confirms the change. A speaker says the runtime's sentence. The
    channel delivers it, and the record keeps it. The turn fails with it.
    """
    class Heard(Plugin):
        name = "heard"

        def __init__(self):
            self.sentences = []

        async def told(self, sentence, turn):
            self.sentences.append(sentence)

    broken, channel = RuntimeError("500"), Channel()
    model = ScriptedModel(ADD_MILK, broken, broken)
    heard = Heard()
    agent = _agent(tmp_path, model, channel=channel, extra=(heard,),
                   lists=WorkingLists())

    with pytest.raises(TurnFailed) as failure:
        await agent.answer(_from_ann("add milk to the groceries list"))

    assert len(model.requests) == 3  # the command, then the reply and its one retry
    assert failure.value.partial.told == ["Milk is on the Groceries list."]
    assert channel.delivered[-1][1].told == ["Milk is on the Groceries list."]
    assert heard.sentences == ["Milk is on the Groceries list."]
    assert _turns(tmp_path)[-1]["changes"][0]["ok"] is True


async def test_e5_a_model_server_that_does_not_answer_fails_the_turn_in_time(tmp_path):
    """Given the model server does not answer, then the turn fails within the bounded time.

    The person's message stays in the conversation.
    """
    never = asyncio.Event()
    model = ScriptedModel(never, never)
    agent = _agent(tmp_path, model, model_timeout_seconds=0.2)

    started = time.monotonic()
    with pytest.raises(TurnFailed):
        await asyncio.wait_for(agent.answer(_from_ann("what's on the groceries list?")), WAIT)

    assert time.monotonic() - started < WAIT
    assert len(model.requests) == 2
    assert _said_in(tmp_path, DM)[-1].startswith("Ann: what's on the groceries list?")


async def test_f3_a_turn_that_hangs_after_a_change_delivers_it_before_the_channel_gives_up(
        tmp_path):
    """Given a change worked and the model then does not answer, then the turn fails at its deadline.

    The deadline comes before the channel's own timeout cancels the turn.
    The change's sentence is delivered, and the record marks the turn as
    failed. The times are the Matrix bot's ratio, scaled down: 300 s per
    model call, a 480 s turn, and 600 s for the bot runner.
    """
    never, channel = asyncio.Event(), Channel()
    model = ScriptedModel(ADD_MILK, never, never)
    agent = _agent(tmp_path, model, channel=channel, model_timeout_seconds=0.3,
                   turn_seconds=0.45, lists=WorkingLists())

    with pytest.raises(TurnFailed):
        await asyncio.wait_for(agent.answer(_from_ann("add milk to the groceries list")), 0.6)

    assert channel.delivered[-1][1].told == ["Milk is on the Groceries list."]
    assert _turns(tmp_path)[-1]["failed"] is True


# ── Commands fail ─────────────────────────────────────────────────────────

async def test_e6_a_change_the_lists_service_cannot_make_is_the_answer(tmp_path):
    """Given the lists service is unreachable, then the change's failure sentence is the answer.

    The model asks for a change and then claims that it worked. Its text is dropped.
    """
    model = ScriptedModel(ADD_MILK, "Milk is on the list now!")
    agent = _agent(tmp_path, model, lists=NoLists())

    result = await agent.answer(_from_ann("add milk to the groceries list"))

    assert result.text.startswith("I could not put milk on the Groceries list.")
    assert "now!" not in result.text and result.told == []


async def test_e7_a_failed_read_is_the_models_to_handle(tmp_path):
    """Given a read command fails, then the model's answer is the answer."""
    model = ScriptedModel("$ memory find car keys", "I could not look that up just now.")
    agent = _agent(tmp_path, model, runner=Runner(memory_find=("no card matches", 1)))

    result = await agent.answer(_from_ann("where are the car keys?"))

    assert result.text == "I could not look that up just now."
    assert result.failed == []


@pytest.mark.skip(reason="E8 is its own item: the model claims a list state without running "
                         "a command ('Milk is already on the list.')")
async def test_e8_a_claim_without_a_command():
    """Given the model answers "milk is already on the list" without running a
    command, then: open, its own item."""


async def test_e17_a_told_sentence_starts_with_a_capital_letter(tmp_path):
    """Given the model writes the item in lower case, then the runtime's sentence starts with a capital.

    This applies when the change works.
    """
    model = ScriptedModel(ADD_MILK, "")
    agent = _agent(tmp_path, model, lists=WorkingLists())

    result = await agent.answer(_from_ann("add milk to the groceries list"))

    assert result.told == ["Milk is on the Groceries list."]


# ── Speaking fails ────────────────────────────────────────────────────────

async def test_e9_a_failing_speaker_leaves_the_answer_in_the_result(tmp_path, logged):
    """Given the speaker fails, then the result has the answer and the turn does not fail.

    The log records the failure.
    """
    agent = _agent(tmp_path, ScriptedModel("Milk and eggs."), speaker=Speaker(fails=True))

    result = await agent.answer(_from_ann("what's on the groceries list?", voice_room=True))
    for _ in range(100):  # the speaker runs beside the turn. Give it its moment.
        if "speaking failed" in logged():
            break
        await asyncio.sleep(0.01)

    assert result.text == "Milk and eggs."
    assert "speaking failed" in logged()


@pytest.mark.skip(reason="E10 is the adapter's: a Matrix voice message is made by the bot, not the "
                         "Agent; tests/test_agent_voice_replies.py::TestASpokenMessageIsAnswered"
                         "WithAVoiceMessage::test_a_voice_message_that_cannot_be_made_leaves_"
                         "the_text_and_says_so")
async def test_e10_a_voice_message_that_cannot_be_made():
    """Given a spoken message without a voice reply, then the text stays in the room with one line about it.

    The voice reply could not be synthesized. The adapter's tests check this.
    """


# ── The context source, compaction, plugins ───────────────────────────────

async def test_e11_a_context_source_down_at_start_is_filled_in_later(tmp_path):
    """Given the context source is down at start, then the start waits only briefly.

    The agent answers without the shared context, but with the command docs.
    When the source answers, the next tidy puts its facts in the prompt.
    """
    context = Context("Ann (ann), Bob (bob) and Cara (cara) use this server.", down=True)
    model = ScriptedModel("Hello.", "Hello again.")
    agent = _agent(tmp_path, model, context=context, context_wait_seconds=0.1)

    await asyncio.wait_for(agent.start(), WAIT)
    await agent.answer(_from_ann("hello there"))
    without = model.requests[-1][0]["content"]
    context.down = False
    await agent.tidy()
    await agent.answer(_from_ann("hello again"))
    with_facts = model.requests[-1][0]["content"]

    assert "Ann (ann), Bob (bob)" not in without and "Find cards by their words" in without
    assert "Ann (ann), Bob (bob)" in with_facts and "Find cards by their words" in with_facts


async def test_f2_the_late_calibration_warms_the_recent_conversations_again(tmp_path):
    """Given a tidy calibrates with the shared context, then a recent conversation is warmed again.

    The context source was down at start. The recent conversation was warmed
    with the prompt of that time. The new warm-up uses the new prompt.
    """
    await _agent(tmp_path, ScriptedModel("Morning.")).answer(
        _from_ann("good morning " + "word " * 300, room=KITCHEN, audience=FAMILY, named=True))
    context = Context("Ann (ann), Bob (bob) and Cara (cara) use this server.", down=True)
    model = ScriptedModel()
    agent = _agent(tmp_path, model, context=context, context_wait_seconds=0.1)
    await agent.start()
    warmed_at_start = len([p for p in model.probes if len(p) > 2])

    context.down = False
    await agent.tidy()

    assert len([p for p in model.probes if len(p) > 2]) == warmed_at_start + 1
    talk = Conversation.open(tmp_path / "conversations", KITCHEN, "famstack")
    assert agent.cache.ready(talk).uncached(talk) == 0


async def test_f2_a_late_calibration_that_fails_is_tried_again(tmp_path):
    """Given the context source was down at start, then a tidy calibrates after a failed one.

    The first tidy after the source answers cannot calibrate. The next tidy calibrates.
    """
    class BusyOnce(ScriptedModel):
        """The engine: busy for the next probe once `busy` is set."""
        busy = False

        async def probe(self, messages, tools):
            if self.busy:
                self.busy = False
                raise RuntimeError("the engine is busy")
            return await super().probe(messages, tools)

    context = Context("Ann (ann), Bob (bob) and Cara (cara) use this server.", down=True)
    model = BusyOnce("Hello.")
    agent = _agent(tmp_path, model, context=context, context_wait_seconds=0.1)
    await agent.start()
    context.down = False
    model.busy = True

    await agent.tidy()
    assert "Ann (ann), Bob (bob)" not in agent.cache.prompt.system
    await agent.tidy()
    await agent.answer(_from_ann("hello"))

    assert "Ann (ann), Bob (bob)" in agent.cache.prompt.system


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes to a read-only file")
async def test_e12_a_compaction_that_fails_leaves_the_history_as_it_was(tmp_path, logged):
    """Given a conversation over its limit and a file that cannot be written.
    When the agent tidies, then the failure is logged and the history stays as it
    was. Once the file can be written again, the next turn is answered."""
    agent = _agent(tmp_path, ScriptedModel(*[f"Answer {n}." for n in range(11)]),
                   history_budget_tokens=200, history_limit_tokens=300)
    for n in range(10):
        await agent.answer(_from_ann(f"question {n} " + "word " * 20))
    (path,) = (tmp_path / "conversations").glob("*.jsonl")
    written = path.read_bytes()

    path.chmod(0o444)
    await agent.tidy()
    path.chmod(0o644)

    assert "compacting !dm-ann:example failed" in logged()
    assert path.read_bytes() == written
    result = await agent.answer(_from_ann("one more question"))
    assert result.text == "Answer 10."


async def test_e13_a_failing_plugin_does_not_fail_the_turn(tmp_path, logged):
    """Given a plugin raises in a hook, then the failure is logged and the turn goes
    on without that plugin's effect."""
    class Broken(Plugin):
        name = "broken"

        async def agent_start(self, turn):
            raise RuntimeError("boom")

    agent = _agent(tmp_path, ScriptedModel("Milk."), extra=(Broken(),))

    result = await agent.answer(_from_ann("what's on the groceries list?"))

    assert result.text == "Milk."
    assert "broken" in logged()


# ── Language and the call cap ─────────────────────────────────────────────

async def test_e14_a_turn_at_its_call_cap_answers_in_its_language_and_is_spoken(tmp_path):
    """Given the model asks for commands until the call cap, then the cap answer is in the turn's language.

    A speaker says the cap answer like any other answer.
    """
    speaker = Speaker()
    agent = _agent(tmp_path, ScriptedModel(*["$ memory find candles"] * 8), speaker=speaker)

    result = await agent.answer(_from_ann("Where are the candles? I can't find them anywhere.",
                                          voice_room=True))

    cap = LANGUAGES.text("cap", "en")
    assert result.text == cap and result.spoken
    await asyncio.wait_for(speaker.heard(2), WAIT)
    assert " ".join(text for text, _ in speaker.said) == cap  # the first sentence goes alone


async def test_e15_a_short_message_gets_the_default_language(tmp_path):
    """Given a message too short to tell its language, then the turn takes the bot's default language.

    Every plugin hears a German turn. The model is told to answer in German.
    """
    class Recorder(Plugin):
        name = "recorder"

        def __init__(self):
            self.languages = []

        async def agent_start(self, turn):
            self.languages.append(turn.language)

    model, recorder = ScriptedModel("$ memory find x", "Ja."), Recorder()
    agent = _agent(tmp_path, model, language="de", extra=(recorder,))

    await agent.answer(_from_ann("und?"))

    assert recorder.languages == ["de"]
    tool_result = model.requests[-1][-1]
    assert tool_result["role"] == "tool" and tool_result["content"].endswith("in German.)")


# ── Reminders are a tool with fields ──────────────────────────────────────
#
# A model writes `remind "trash" tomorrow 8:00` against a command's grammar.
# It fills in an ISO time as a field without trouble. Each reminder also has
# its spoken entry, because the tests give the agent a speaker.

TOMORROW_8 = {"action": "add", "text": "trash", "at": "2026-11-03T08:00"}


def _changes(runner: Runner) -> list[str]:
    """The lines that set or remove something. The runtime reads the list before the model runs."""
    return [line for line in runner.lines if not line.startswith("core schedule list")]


def _reminded(runner: Runner) -> tuple[str, str]:
    """A speaking bot's reminder: its message entry and its spoken entry, named `<name>`."""
    message, spoken = _changes(runner)
    name = message.split()[3]
    assert name.startswith("remind-") and spoken.split()[3] == f"{name}-say"
    return message.replace(name, "<name>"), spoken.replace(f"{name}-say", "<name>-say")


async def test_a_reminder_set_with_fields_is_scheduled_and_told(tmp_path):
    """Given a call to `remind` with an ISO time, then the reminder is scheduled as `remind at` makes it.

    Ann asks for a reminder tomorrow at 8. The model calls `remind` with the
    time as an ISO field. The reminder and its spoken entry are scheduled,
    and the runtime tells its sentence.
    """
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(("remind", TOMORROW_8), ""), runner=runner, speaker=Speaker(),
                   language="en")

    result = await agent.answer(_from_ann("Remind me tomorrow at 8 to take out the trash"))

    message, spoken = _reminded(runner)
    assert message == ("core schedule add <name> at 2026-11-03 08:00 --title trash --by ann "
                       f"--for ann -- messages send {DM} trash --as agent --mention ann")
    assert spoken == ("core schedule add <name>-say at 2026-11-03 08:00 --title Reminder: trash "
                      "--by ann --for ann -- ai say --language en Reminder: trash")
    assert result.told == ["The reminder is set."]


@pytest.mark.parametrize("fields, when", [
    ({"in_minutes": 4}, "in 4m"),
    ({"at": "2026-11-03T17:00", "repeat": "daily"}, "daily 17:00"),
    ({"at": "2026-11-03T17:00", "repeat": "weekly"}, "weekly tue 17:00"),
], ids=["timer", "daily", "weekly"])
async def test_a_reminders_time_fields_make_the_schedulers_time(tmp_path, fields, when):
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(("remind", {"action": "add", "text": "Tea",
                                                       **fields}), ""), runner=runner, speaker=Speaker())

    await agent.answer(_from_ann("remind me"))

    message, _ = _reminded(runner)
    assert message.startswith(f"core schedule add <name> {when} --title Tea ")


async def test_a_reminder_for_someone_else_mentions_them(tmp_path):
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(("remind", {**TOMORROW_8, "for": "bob"}), ""),
                   runner=runner, speaker=Speaker())

    await agent.answer(_from_ann("remind Bob of the trash tomorrow at 8"))

    message, _ = _reminded(runner)
    assert "--by ann --for bob" in message and message.endswith("--mention bob")


# What `core schedule list --for ann` prints: two reminders with their spoken
# entries, and an entry the admin made for Ann.
ANNS_SCHEDULE = """The scheduler last checked 12 s ago.
dates-ann          Dates                              admin for ann        daily 07:00        last ok       next tomorrow, Wednesday, 07:00, in the morning
remind-ann-3f9a1c  Put the bin out                    ann for ann          at 2026-11-04 07:30 last -        next tomorrow, Wednesday, 07:30, in the morning
remind-ann-3f9a1c-say Reminder: Put the bin out          ann for ann          at 2026-11-04 07:30 last -        next tomorrow, Wednesday, 07:30, in the morning
remind-ann-a41c07  Pills                              ann for ann          daily 18:15        last ok       next today, Tuesday, 18:15, in the evening
remind-ann-a41c07-say Reminder: Pills                    ann for ann          daily 18:15        last ok       next today, Tuesday, 18:15, in the evening
"""


async def test_a_person_reads_their_reminders_each_once(tmp_path):
    """Given two reminders for Ann, then the model reads those two when she asks.

    It reads neither their spoken entries nor another scheduled command. Nothing
    is told as a change."""
    runner = Runner(core_schedule_list=(ANNS_SCHEDULE, 0))   # she set both herself
    model = ScriptedModel(("remind", {"action": "list"}), "The bin at 7:30, the pills at 18:15.")
    agent = _agent(tmp_path, model, runner=runner)

    result = await agent.answer(_from_ann("which reminders do I have?"))

    assert runner.lines[-2:] == ["core schedule list --for ann", "core schedule list --by ann"]
    read = model.requests[-1][-1]["content"]
    assert [line.split()[0] for line in read.splitlines() if line.startswith(("remind-", "dates"))] == [
        "remind-ann-3f9a1c", "remind-ann-a41c07"]
    assert result.text == "The bin at 7:30, the pills at 18:15."
    assert result.told == [] and result.failed == []


@pytest.mark.parametrize("asked_for", [{}, {"for": "Ann"}])
async def test_a_reminder_set_for_someone_else_is_found_by_who_set_it(tmp_path, asked_for):
    """Given a reminder that Ann set for Bob, then her list names it below her own.

    The model leaves the person out or names Ann, who asks.
    She can cancel it, and "all my reminders" can leave it alone."""
    for_bob = "remind-bob-77b0de  Trash    ann for bob   at 2026-11-04 17:00 last -        next tomorrow, Wednesday, 17:00, in the afternoon"
    runner = Runner(**{"core_schedule_list_--for": (ANNS_SCHEDULE, 0),
                       "core_schedule_list_--by": (f"{ANNS_SCHEDULE}{for_bob}\n", 0)})
    model = ScriptedModel(("remind", {"action": "list", **asked_for}), "")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("cancel the trash reminder"))

    own, others = model.requests[-1][-1]["content"].split("for other people")
    assert "remind-ann-3f9a1c" in own and "remind-bob-77b0de" not in own
    assert "remind-bob-77b0de" in others and "remind-ann-" not in others


@pytest.mark.parametrize("language", ["de", "en"])
async def test_a_list_that_could_not_be_read_is_not_told_as_a_failed_change(tmp_path, language):
    """Given a refused list call for two people, then the model's answer stands."""
    model = ScriptedModel(("remind", {"action": "list", "for": "bart, bob"}),
                          ("remind", {"action": "list", "for": "bob"}), "Bob has none.")
    runner = Runner(core_schedule_list=("Nothing scheduled.", 0))
    agent = _agent(tmp_path, model, runner=runner, language=language)

    result = await agent.answer(_from_ann("which reminders do Bart and Bob have?"))

    assert "Error: `for` takes one person" in model.requests[1][-1]["content"]
    assert result.text == "Bob has none."
    assert result.failed == [] and result.told == []


async def test_the_reminders_of_someone_else_are_read_by_their_name(tmp_path):
    runner = Runner(core_schedule_list=("The scheduler last checked 12 s ago.\nNothing scheduled.", 0))
    model = ScriptedModel(("remind", {"action": "list", "for": "Bob"}), "Bob has none.")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("which reminders does Bob have?"))

    assert runner.lines[-1] == "core schedule list --for bob"
    assert "No reminders for bob." in model.requests[-1][-1]["content"]


async def test_reminders_that_cannot_be_read_are_not_reported_as_none(tmp_path):
    runner = Runner(core_schedule_list=("core is not running", 1))
    model = ScriptedModel(("remind", {"action": "list"}), "I could not read them.")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("which reminders do I have?"))

    read = model.requests[-1][-1]["content"]
    assert "Error: core is not running (exit 1)" in read and "No reminders" not in read


@pytest.mark.parametrize("failure, told", [(("core is not running", 1), "Error: core is not running (exit 1)"),
                                           (ConnectionRefusedError("no core API"), "Error: no core API")])
async def test_a_message_about_a_reminder_is_answered_when_the_scheduler_is_down(tmp_path, failure, told):
    """The model reads the error before its first call, not a list without reminders."""
    model = ScriptedModel("I could not read them.")
    agent = _agent(tmp_path, model, runner=Runner(core_schedule_list=failure))

    result = await agent.answer(_from_ann("which reminders do I have?"))

    read = model.requests[0][-1]["content"]
    assert told in read and "No reminders" not in read
    assert result.text == "I could not read them."


async def test_removing_a_reminder_by_its_name_removes_both_entries(tmp_path):
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(
        ("remind", {"action": "remove", "name": "remind-bob-3f9a1c"}), ""), runner=runner)

    result = await agent.answer(_from_ann("forget Bob's reminder"))

    assert _changes(runner) == ["core schedule remove remind-bob-3f9a1c",
                                "core schedule remove remind-bob-3f9a1c-say"]
    assert result.told == ["The reminder is removed."]


UNREADABLE = pytest.mark.parametrize("fields, field", [
    ({"action": "add", "text": "trash", "at": "tomorrow 8"}, "`at`"),
    ({"action": "add", "text": "trash", "at": "2026-11-03"}, "`at`"),
    ({"action": "add", "text": "trash", "at": "08:00"}, "`at`"),
    ({"action": "add", "text": "trash"}, "`at`"),
    ({"action": "add", "text": "trash", "in_minutes": "a few"}, "`in_minutes`"),
    ({"action": "add", "text": "trash", "at": "2026-11-03T08:00", "repeat": "monthly"},
     "`repeat`"),
], ids=["time in words", "a day without its time", "a time without its day", "no time",
        "minutes in words", "an unknown repeat"])


@UNREADABLE
async def test_a_field_that_cannot_be_read_names_itself_and_the_model_repairs_it(
        tmp_path, fields, field):
    """Given a field the runtime cannot read, then nothing is scheduled.

    The model reads one line that names the field and gives an example. Its
    repaired call in the next round sets the reminder. The runtime tells it
    once, and the turn does not fail.
    """
    runner = Runner()
    model = ScriptedModel(("remind", fields), ("remind", TOMORROW_8), "")
    agent = _agent(tmp_path, model, runner=runner, speaker=Speaker(), language="en")

    result = await agent.answer(_from_ann("Remind me tomorrow at 8 to take out the trash"))

    error = model.requests[1][-1]["content"].split("\n\n")[0]
    assert error.startswith(f"Error: {field}") or f"give {field}" in error
    assert "e.g." in error and "\n" not in error
    assert len(_changes(runner)) == 2  # the repaired call's two entries, nothing before them
    assert result.told == ["The reminder is set."] and result.failed == []


@UNREADABLE
async def test_a_reminder_whose_fields_cannot_be_read_is_not_claimed(tmp_path, fields, field):
    """Given the model claims the reminder after a call that could not be
    read, then the failure is the answer and the claim appears nowhere."""
    model = ScriptedModel(("remind", fields), "Sure, I'll remind you!")
    agent = _agent(tmp_path, model, language="en")

    result = await agent.answer(_from_ann("Remind me tomorrow at 8 to take out the trash"))

    assert result.text.startswith("I could not set the reminder.")
    assert field in result.text and "remind you" not in result.text


class _RefusesEight(Runner):
    """The scheduler, refusing a reminder at 08:00: the time has passed."""

    async def run(self, argv, *, person="", audience=()):
        self.lines.append(" ".join(argv))
        if argv[:3] == ["core", "schedule", "add"] and "at 2026-11-03 08:00" in argv:
            return "2026-11-03 08:00 has passed already.", 1
        return "Added", 0


async def test_a_refused_reminder_is_not_repaired_by_one_at_another_time(tmp_path):
    """A reminder is known by its time too.

    The pills at 20:00 do not replace the pills at 08:00. Thus the runtime
    tells the refused one.
    """
    model = ScriptedModel(
        ("remind", {"action": "add", "text": "pills", "at": "2026-11-03T08:00"}),
        ("remind", {"action": "add", "text": "pills", "at": "2026-11-03T20:00"}), "Finished.")
    agent = _agent(tmp_path, model, runner=_RefusesEight(), language="en")

    result = await agent.answer(_from_ann("Remind me of my pills at 8 and at 20:00"))

    assert result.told == ["The reminder is set."]
    assert [f.sentence for f in result.failed] == ["I could not set the reminder."]


@pytest.mark.parametrize("first", [
    ("remind", {"action": "add", "at": "2026-11-03T08:00"}),
    'stack remind "trash" tomorrow 8:00',
], ids=["a call without its text", "the text form written as the reply"])
async def test_a_loose_reminder_that_failed_is_repaired_by_the_next_that_works(tmp_path, first):
    """A failed reminder that names no time is repaired by the reminder the
    model sets next: the person hears it is set, and nothing failed."""
    model = ScriptedModel(first, ("remind", TOMORROW_8), "")
    agent = _agent(tmp_path, model, language="en")

    result = await agent.answer(_from_ann("Remind me tomorrow at 8 to take out the trash"))

    assert result.told == ["The reminder is set."]
    assert result.failed == [] and result.text == "The reminder is set."


async def test_a_loose_reminder_is_not_repaired_by_one_for_something_else(tmp_path):
    model = ScriptedModel('stack remind "trash" tomorrow 8:00',
                          ("remind", {"action": "add", "text": "doctor", "at": "2026-11-03T10:00"}),
                          "")
    agent = _agent(tmp_path, model, language="en")

    result = await agent.answer(_from_ann("Remind me of the trash and the doctor"))

    assert [f.sentence for f in result.failed] == ["I could not set the reminder."]


async def test_a_person_types_remind_with_its_own_grammar(tmp_path):
    """The model has a tool for reminders, and a person has `!remind`.

    The help lists `!remind`. A wrong one answers with its grammar.
    """
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(), runner=runner)

    help_ = await agent.answer(_from_ann("!"))
    wrong = await agent.answer(_from_ann("!remind tomorrow 8 trash"))

    assert "remind in 10m|at YYYY-MM-DD HH:MM" in help_.text
    assert "start with the time, then the text: remind in 10m" in wrong.text
    assert "remind tool" not in wrong.text and runner.lines == []


async def test_a_reminder_without_its_text_names_the_field(tmp_path):
    model = ScriptedModel(("remind", {"action": "add", "at": "2026-11-03T08:00"}), "")
    agent = _agent(tmp_path, model)

    await agent.answer(_from_ann("remind me tomorrow at 8"))

    assert model.requests[1][-1]["content"].startswith(
        'Error: `text` is missing: what to remind of, e.g. "text": "Müll rausbringen".')


async def test_a_daily_reminder_may_give_its_time_alone(tmp_path):
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(
        ("remind", {"action": "add", "text": "pills", "at": "8:00", "repeat": "daily"}), ""),
        runner=runner, speaker=Speaker())

    await agent.answer(_from_ann("remind me of my pills every day at 8"))

    message, _ = _reminded(runner)
    assert message.startswith("core schedule add <name> daily 08:00 --title pills ")


async def test_a_reminders_fields_reach_the_scheduler_as_written(tmp_path):
    """The fields are scheduled as they are: a text with an option's name or a
    line break in it stays the text."""
    runner = Runner()
    agent = _agent(tmp_path, ScriptedModel(("remind", {
        "action": "add", "text": "Pizza --for Bart\nout of the oven", "in_minutes": 5,
        "for": "Bob"}), ""), runner=runner, speaker=Speaker(), language="en")

    await agent.answer(_from_ann("Remind Bob of the pizza"))

    message, _ = _reminded(runner)
    assert message == ("core schedule add <name> in 5m --title Pizza --for Bart\nout of the oven "
                       "--by ann --for bob -- messages send "
                       f"{DM} Pizza --for Bart\nout of the oven --as agent --mention bob")


async def test_a_reminder_for_two_words_asks_for_one_person(tmp_path):
    runner = Runner()
    model = ScriptedModel(("remind", {**TOMORROW_8, "for": "Bob Builder"}), "")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("remind Bob Builder of the trash"))

    assert _changes(runner) == []
    assert model.requests[1][-1]["content"].startswith('Error: `for` takes one person')


async def test_the_model_is_offered_the_remind_tool_not_the_remind_line(tmp_path):
    """There is one way to set a reminder, not two.

    The tool list has the same bytes in each turn, because the engine then
    serves it from its cache.
    """
    model = ScriptedModel("Hello.", "Hello.")
    agent = _agent(tmp_path, model)

    await agent.answer(_from_ann("hello"))
    await agent.answer(_from_ann("hello again"))

    first, second = model.tool_lists
    assert [t["function"]["name"] for t in first] == ["stack", "remind", "change_list"]
    assert "remind" not in first[0]["function"]["description"]
    assert json.dumps(first) == json.dumps(second)


# ── A restart during a turn ───────────────────────────────────────────────

async def test_e16_a_restart_during_a_turn_keeps_the_message_and_posts_no_half_answer(tmp_path):
    """Given familiar restarts while a turn waits for the model, then the message stays in the conversation.

    Nothing was delivered. The restarted agent answers the next message normally.
    """
    never, channel = asyncio.Event(), Channel()
    model = ScriptedModel(never)
    first = _agent(tmp_path, model, channel=channel)
    running = asyncio.create_task(first.answer(_from_ann("what's on the groceries list?")))
    await asyncio.wait_for(model.asked(1), WAIT)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    restarted = _agent(tmp_path, ScriptedModel("Milk and eggs."))
    result = await restarted.answer(_from_ann("are you there?"))

    assert channel.delivered == []
    assert result.text == "Milk and eggs."
    said = _said_in(tmp_path, DM)
    assert said[-2].startswith("Ann: what's on the groceries list?")
    assert said[-1].startswith("Ann: are you there?")


# ── A call of several lines runs whole or not at all ──────────────────────

STARTED = ('memory list create toiletries --title "Toiletries"\n'
           'camping gear for the summer --title "Camping"\n'
           'picnic --title "Picnic"')


async def test_a_call_whose_lines_are_not_all_commands_runs_none_and_says_how(tmp_path):
    """A model can write the first line of a call as a whole command, and the
    others only as what follows it. Run line by line, such a call is half
    done. Nothing runs, and the model reads which lines are no commands
    and how each line must start."""
    runner = Runner()
    model = ScriptedModel(f"$ {STARTED}", "")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("start three lists"))

    assert runner.lines == []
    result = model.requests[1][-1]["content"]
    assert result.startswith("Error: nothing ran. 2 lines are no command: "
                             "`camping gear for the summer --title \"Camping\"`, "
                             "`picnic --title \"Picnic\"`.")
    assert "Start every line with the command, e.g. " \
        "`memory list create --title <title>`." in result


async def test_a_call_of_whole_commands_runs_every_line(tmp_path):
    runner = Runner()
    model = ScriptedModel('$ memory list create toiletries --title Toiletries\n'
                          'memory list create camping --title Camping', "")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("start three lists"))

    assert len(runner.lines) == 2


async def test_a_refused_call_the_model_then_claims_is_told_as_failed(tmp_path):
    """The model's "started" is not the answer, because nothing ran."""
    model = ScriptedModel(f"$ {STARTED}", "All three are started!")
    agent = _agent(tmp_path, model)

    result = await agent.answer(_from_ann("start three lists"))

    assert result.text == "That did not work."


async def test_a_refused_call_repaired_with_whole_commands_is_not_told(tmp_path):
    runner = Runner()
    model = ScriptedModel(f"$ {STARTED}",
                          '$ memory list create toiletries --title Toiletries\n'
                          'memory list create camping --title Camping', "Done.")
    agent = _agent(tmp_path, model, runner=runner)

    result = await agent.answer(_from_ann("start three lists"))

    assert result.failed == [] and result.answer == "Done."
    assert len(runner.lines) == 2


async def test_a_refused_call_sent_again_ends_the_turn(tmp_path):
    model = ScriptedModel(f"$ {STARTED}", f"$ {STARTED}", f"$ {STARTED}", "Done.")
    agent = _agent(tmp_path, model)

    result = await agent.answer(_from_ann("start three lists"))

    assert result.calls == 2 and result.text.startswith("That did not work.")


async def test_a_line_with_an_open_quote_stops_the_whole_call(tmp_path):
    runner = Runner()
    model = ScriptedModel('$ memory list create bad --title Bad\n'
                          'memory list create "camping gear --title Camping', "")
    agent = _agent(tmp_path, model, runner=runner)

    await agent.answer(_from_ann("start three lists"))

    assert runner.lines == []
    assert "`memory list create --title <title>`" in \
        model.requests[1][-1]["content"]
