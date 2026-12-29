"""What a change did is told by the runtime, never by the model (`familiar.toolbox.changes`).

The runtime knows whether a command worked. The model's text only claims
it. On the test machine it claimed a list add that had failed.

These cases run whole turns through the loop with a scripted model and a
scripted stack, voice on and off. A success is told right after its
command and opens the answer. A failure the model did not repair is the
answer, with the command's reason. Then the model's text appears nowhere.

A failure it repaired is not told. An unknown command that fails is told as a
change. One that works is not in the receipt, because it can be a read.
A failing read is the model's to handle.
"""

from __future__ import annotations

import asyncio
import json
import shlex
from pathlib import Path

import pytest

from .paths import FAMILIAR, FAMSTACK as _REPO  # noqa: E402,F401

from stacklets.agent.familiar.kernel import Plugins, Turn  # noqa: E402
from stacklets.agent.familiar.loop import run_turn  # noqa: E402
from stacklets.agent.familiar.model import Done, Reply, TextDelta, ToolCall, Usage  # noqa: E402
from stacklets.agent.familiar.presence.status_lines import StatusLines  # noqa: E402
from stacklets.agent.familiar.presence.voice_mode import VoiceMode  # noqa: E402
from stacklets.agent.familiar.sessions import Conversation, Prompt  # noqa: E402
from stacklets.agent.familiar.toolbox import Tools  # noqa: E402
from stacklets.agent.familiar.toolbox.changes import Reporter  # noqa: E402
from stacklets.agent.familiar.toolbox.skills import Skills  # noqa: E402

# An extension with command data of its own (hue). The kettle has none.
EXTENSIONS = Path(__file__).parent / "fixtures" / "extensions"
LINES = StatusLines.discover([EXTENSIONS], FAMILIAR / "status", tool="stack")
NAMES = {"groceries": "Shopping"}
PROMPT = Prompt(tools=(), system="You are Stacky.")
COMMANDS = [("stack memory list show|add|tick|remove ...", "the lists"),
            ("stack memory find <words>", "find cards"), ("stack kettle boil", "the kettle")]


class Model:
    """Answers each call with the next scripted reply: text, or command lines, one
    tool call each ("$ memory list add groceries Coffee\n$ memory find Coffee"). A
    line "? <name> <JSON>" is a call to a tool of that name, the arguments optional."""

    model = "scripted"

    def __init__(self, *replies: str):
        self.replies = list(replies)

    def _next(self) -> Reply:
        step = self.replies.pop(0)
        if step.startswith(("$ ", "? ")) and not isinstance(step, Written):
            calls = tuple(_call(f"c{len(self.replies)}-{n}", line)
                          for n, line in enumerate(step.split("\n")))
            return Reply("", calls, "tool_calls", Usage(),
                         {"role": "assistant", "content": "", "tool_calls": [
                             {"id": call.id, "type": "function",
                              "function": {"name": call.name, "arguments": call.raw_arguments}}
                             for call in calls]})
        return Reply(step, (), "stop", Usage(), {"role": "assistant", "content": step})

    async def reply(self, messages, tools) -> Reply:
        return self._next()

    async def stream(self, messages, tools):
        reply = self._next()
        if reply.text:
            yield TextDelta(reply.text)
        yield Done(reply)


class Written(str):
    """A reply's text as the model wrote it, even when it starts with "$ "."""


def _call(id_: str, line: str) -> ToolCall:
    if line.startswith("? "):
        name, _, fields = line[2:].partition(" ")
        return ToolCall(id=id_, name=name, raw_arguments=fields or "{}",
                        arguments=json.loads(fields or "{}"))
    arguments = {"command": line[2:]}
    return ToolCall(id=id_, name="stack", raw_arguments=json.dumps(arguments),
                    arguments=arguments)


class _Slow:
    """The model, a little slower: the filler is said before its first reply."""

    def __init__(self, model):
        self._model, self.model = model, model.model

    async def reply(self, messages, tools):
        await asyncio.sleep(0.01)
        return await self._model.reply(messages, tools)

    async def stream(self, messages, tools):
        await asyncio.sleep(0.01)
        async for event in self._model.stream(messages, tools):
            yield event


class Stack:
    """The core API: each command line answered by the first rule it starts with.

    A line is kept as the bot's client sends it: with the command's own
    option naming `person` (`--as marge`), as `StackAPI` adds it."""

    def __init__(self, **rules: tuple[str, int]):
        self.rules = {key.replace("_", " "): answer for key, answer in rules.items()}
        self.lines: list[str] = []

    def sent(self, argv: list[str], person: str) -> str:
        """The line as it goes out for `person`, and kept in `lines`."""
        actor = LINES.table.parse(shlex.join(argv)).actor if person else ""
        line = " ".join([*argv, actor, person] if actor else argv)
        self.lines.append(line)
        return line

    async def run(self, argv: list[str], *, person="", audience=()) -> tuple[str, int]:
        line = self.sent(argv, person)
        for start, answer in self.rules.items():
            if line.startswith(start):
                return answer
        return "ok", 0


class Speaker:
    def __init__(self):
        self.said: list[str] = []

    async def __call__(self, text: str, language: str) -> None:
        self.said.append(text)


async def _turn(model: Model, stack: Stack, *, voice: bool, message="Put coffee on the shopping list.",
                language="en", talk: Conversation | None = None, typed=()):
    talk = talk or Conversation(None)
    talk.say("Marge", message)
    if voice:  # the filler is asked for before the model answers
        model = _Slow(model)
    speaker = Speaker()
    # The filler at once, no status line: what follows it is the answer.
    plugins = Plugins([VoiceMode(say=speaker, lines=LINES, filler_after=0.0,
                                 status_after_turn=999.0)]) if voice else Plugins()
    tools = Tools(stack, commands=COMMANDS, skills=Skills([]), table=LINES.table, typed=typed)
    turn = Turn(person="marge", room="!kitchen:simpson", language=language, message=message,
                voice_room=voice, list_titles=NAMES)
    outcome = await run_turn(model, tools, PROMPT, talk, turn, plugins=plugins,
                             reporter=Reporter(LINES.table))
    await asyncio.sleep(0.05)  # the speaker drains
    return outcome, speaker.said[1:] if voice else [], talk


ADD = "$ memory list add groceries Coffee"
REFUSED = ("  ✗  core's card door does not answer", 1)

VOICE = pytest.mark.parametrize("voice", [False, True], ids=["voice off", "voice on"])


@VOICE
class TestTheModelConfirmsAChangeThatWorked:
    """The runtime tells only failures. A change that worked is the model's to
    confirm. On the test machine the runtime said that the reminder was
    deleted ("The reminder is removed"). The model then said it again
    every time. Its tool result had asked it not to. It was trained to confirm after a result."""

    CONFIRMED = "Coffee is on the shopping list now."

    async def test_its_answer_is_said_once_and_no_runtime_sentence(self, voice):
        outcome, said, talk = await _turn(Model(ADD, self.CONFIRMED),
                                          Stack(memory_list_add=("added Coffee", 0)), voice=voice)

        assert outcome.told == [] and outcome.answer == self.CONFIRMED
        if voice:
            assert said == [self.CONFIRMED]
        [result] = [m["content"] for m in talk.messages if m["role"] == "tool"]
        assert result == "added Coffee\n\n(Answer marge in English.)"

    async def test_a_failure_it_repaired_leaves_only_its_answer(self, voice):
        stack = Stack(memory_list_add_shopping=("✗ no list has had 'shopping'", 1),
                      memory_list_add_groceries=("added Coffee", 0))

        outcome, said, _ = await _turn(
            Model("$ memory list add shopping Coffee", ADD, self.CONFIRMED), stack, voice=voice)

        assert outcome.answer == self.CONFIRMED and outcome.failed == []
        if voice:
            assert said == [self.CONFIRMED]

    async def test_with_no_answer_of_its_own_the_runtime_confirms_it(self, voice):
        """Nothing else would confirm it: an empty answer, or a reply that only
        echoed the command."""
        outcome, said, _ = await _turn(Model(ADD, ""), Stack(), voice=voice)

        assert outcome.text == "Coffee is on the Shopping list."
        if voice:
            assert said == ["Coffee is on the Shopping list."]

    async def test_the_record_keeps_it_with_its_sentence(self, voice):
        outcome, _, _ = await _turn(Model(ADD, self.CONFIRMED), Stack(), voice=voice)

        assert outcome.changes == [{"line": "memory list add groceries Coffee", "ok": True,
                                    "sentence": "Coffee is on the Shopping list."}]

    async def test_next_to_a_failure_the_runtime_tells_both(self, voice):
        """The failure is the answer, and the model's text is dropped. The
        change that worked would then go unconfirmed. Thus the runtime tells it."""
        stack = Stack(memory_list_add_groceries_Batteries=REFUSED)

        outcome, said, _ = await _turn(
            Model(f"{ADD}\n$ memory list add groceries Batteries", "Both on it!"), stack,
            voice=voice)

        assert outcome.text == ("Coffee is on the Shopping list.\n\n"
                                "I could not put Batteries on the Shopping list.\n"
                                "✗  core's card door does not answer")
        if voice:
            assert said == ["Coffee is on the Shopping list.",
                            "I could not put Batteries on the Shopping list."]


@VOICE
class TestAChange:
    async def test_that_failed_is_the_answer_and_the_models_claim_appears_nowhere(self, voice):
        outcome, said, _ = await _turn(Model(ADD, "No problem, coffee is on it."),
                                       Stack(memory_list_add=REFUSED), voice=voice)

        body = outcome.text
        assert body == ("I could not put Coffee on the Shopping list.\n"
                        "✗  core's card door does not answer")
        assert "is on it" not in outcome.text
        if voice:
            assert said == ["I could not put Coffee on the Shopping list."]

    async def test_an_unknown_command_is_a_change_with_the_generic_sentences(self, voice):
        worked, said_ok, _ = await _turn(Model("$ kettle boil", "Hot in a minute."), Stack(),
                                         voice=voice, message="Boil some water.")
        failed, said_failed, _ = await _turn(Model("$ kettle boil", "It is hot."),
                                             Stack(kettle_boil=("no kettle", 1)), voice=voice,
                                             message="Boil some water.")

        assert worked.text == "Hot in a minute."
        assert failed.text == "That did not work.\nno kettle"
        if voice:
            assert said_failed == ["That did not work."]

    async def test_a_failing_read_is_the_models_to_handle(self, voice):
        outcome, said, _ = await _turn(
            Model("$ memory find coffee", "I can't find anything on that."),
            Stack(memory_find=("No card matches.", 1)), voice=voice,
            message="Do we have coffee?")

        assert outcome.text == "I can't find anything on that."
        if voice:
            assert said == ["I can't find anything on that."]

    async def test_a_topic_the_memory_does_not_have_is_the_models_to_answer(self, voice):
        outcome, said, _ = await _turn(
            Model("$ memory topic camping", "We have no topic for camping."),
            Stack(memory_topic=("no topic 'camping'", 1)), voice=voice,
            message="What is new on camping?")

        assert outcome.text == "We have no topic for camping."
        if voice:
            assert said == ["We have no topic for camping."]


async def test_the_turn_keeps_what_each_change_did():
    outcome, _, _ = await _turn(Model(ADD, "Good."), Stack(memory_list_add=REFUSED), voice=False)

    assert outcome.changes == [{
        "line": "memory list add groceries Coffee", "ok": False,
        "sentence": "I could not put Coffee on the Shopping list.",
        "reason": "✗  core's card door does not answer"}]


async def test_a_repaired_failure_stays_on_record_marked_repaired():
    stack = Stack(memory_list_add_shopping=("✗ no list", 1))

    outcome, _, _ = await _turn(Model("$ memory list add shopping Coffee", ADD, "Good."),
                                stack, voice=False)

    assert [(o["ok"], o.get("repaired", False)) for o in outcome.changes] == \
        [(False, True), (True, False)]


class TestTheSentences:
    def _of(self, line, ok=True, language="en"):
        return LINES.table.parse(line, NAMES).sentence(ok, language)

    def test_several_items_and_german(self):
        assert self._of("memory list add groceries Milk Eggs") == \
            "Milk and Eggs are on the Shopping list."
        assert self._of("memory list tick groceries Milk") == "Milk is ticked off."
        assert self._of("memory list remove groceries Milk", ok=False) == \
            "I could not take Milk off the Shopping list."
        assert self._of("memory list add groceries Milch Eier", language="de") == \
            "Milch und Eier stehen auf der Liste Shopping."

    def test_each_kind_of_change_has_its_own(self):
        assert self._of('memory list add calendar "10:30 Dentist" --due 2026-11-02') == \
            "10:30 Dentist is on the calendar."
        assert self._of('memory capture "Bart does not like peanuts"') == "I have noted it."
        assert self._of('remind in 10m "Pasta"') == "The reminder is set."
        assert self._of("core schedule remove remind-marge-ab12cd") == "The reminder is removed."
        assert self._of('voice "Hello"', ok=False) == "I could not send the voice message."

    def test_a_list_left_out_says_the_generic_sentence(self):
        assert self._of("memory list add Coffee --topic groceries") == "Done."

    def test_only_known_reads_are_exempt(self):
        def is_read(line):
            return LINES.table.parse(line).read
        assert is_read("memory list show groceries") and is_read("memory find coffee")
        assert is_read("skill speaking") and is_read("memory list --help")
        assert not is_read("memory list add groceries Coffee")
        assert not is_read("kettle boil")


# ── Each failure once, and a turn that stops repeating it ──────────────────

REMIND = '$ remind "trash" tomorrow 8:00'
NO_TIME = ("Error: usage: remind <when> <what>", 1)
NOT_SET = "I could not set the reminder."


@VOICE
class TestAFailureTriedAgain:
    """On the family server a reminder in a wrong format was tried four times.
    Each failure was shown with its usage text, to the cap of 8 calls."""

    async def test_with_the_same_reason_ends_the_turn_and_is_told_once(self, voice):
        outcome, said, _ = await _turn(Model(REMIND, REMIND, REMIND, "Done."),
                                       Stack(remind=NO_TIME), voice=voice,
                                       message="Remind me tomorrow at 8 to take out the trash")

        assert outcome.calls == 2
        assert outcome.text == f"{NOT_SET}\nError: usage: remind <when> <what>"
        [record] = outcome.changes
        assert (record["ok"], record["attempts"]) == (False, 2)
        if voice:
            assert said == [NOT_SET]

    async def test_then_repaired_tells_the_change_once_and_no_failure(self, voice):
        stack = Stack(**{"remind trash tomorrow 8:00": ("Error: no time in 'tomorrow 8:00'", 1),
                         "remind tomorrow trash": NO_TIME, "remind tomorrow": ("set", 0)})

        outcome, said, _ = await _turn(
            Model(REMIND, "$ remind tomorrow trash 8:00", "$ remind tomorrow 8:00 trash", "Good."), stack,
            voice=voice, message="Remind me tomorrow at 8 to take out the trash")

        assert outcome.text == "Good.\n\n✓ The reminder is set."
        assert [(c["ok"], c.get("repaired", False), c.get("attempts", 1))
                for c in outcome.changes] == [(False, True, 2), (True, False, 1)]
        if voice:
            assert said == ["Good."]


async def test_failures_on_different_items_are_each_in_the_answer_once_per_reason():
    outcome, _, _ = await _turn(Model(ADD, "$ memory list add groceries Batteries", "Good."),
                                Stack(memory_list_add=REFUSED), voice=False)

    assert outcome.text == (
        "I could not put Coffee and Batteries on the Shopping list.\n"
        "✗  core's card door does not answer")



async def test_two_different_reminders_that_fail_are_each_in_the_answer():
    """A reminder takes free text. Thus only its command names it. Two of them
    in one reply are two failures, not one failure tried twice."""
    outcome, _, _ = await _turn(
        Model('$ remind "trash" tomorrow 8:00\n$ remind "call the doctor" Friday 10:00', "Good."),
        Stack(remind=NO_TIME), voice=False, message="Remind me of the trash and the doctor")

    # Told once, as the same outcome. The record keeps two reminders, each tried once.
    assert outcome.text == f"{NOT_SET}\nError: usage: remind <when> <what>"
    assert [c.get("attempts", 1) for c in outcome.changes] == [1, 1]


class TestTwoReminders:
    """A reminder's command takes free text: its words tell one reminder from
    another, in any order."""

    MESSAGE = "Remind me of the trash and the doctor"

    async def test_a_retry_of_one_keeps_the_others_failure(self):
        stack = Stack(**{"remind trash": ("Error: no time in 'tomorrow 8:00'", 1),
                         "remind call the doctor Friday": ("Error: no time in 'Friday 10:00'", 1),
                         "remind Friday": ("Error: no time in 'Friday 10 o\'clock'", 1)})

        outcome, _, _ = await _turn(
            Model('$ remind "trash" tomorrow 8:00\n$ remind "call the doctor" Friday 10:00',
                  '$ remind Friday 10:00 "call the doctor"', "Good."),
            stack, voice=False, message=self.MESSAGE)

        assert outcome.text == (f"{NOT_SET}\nError: no time in 'tomorrow 8:00'\n\n"
                                f"{NOT_SET}\nError: no time in 'Friday 10 o'clock'")
        assert [(c["line"], c.get("attempts", 1)) for c in outcome.changes] == [
            ('remind "trash" tomorrow 8:00', 1), ('remind Friday 10:00 "call the doctor"', 2)]

    async def test_another_one_failing_the_same_way_does_not_end_the_turn(self):
        outcome, _, _ = await _turn(
            Model(REMIND, '$ remind "call the doctor" Friday 10:00', "$ remind tomorrow 8:00 trash",
                  "Good."),
            Stack(remind=NO_TIME), voice=False, message=self.MESSAGE)

        assert outcome.calls == 3  # the third repeats the first: there it ends
        assert len([c for c in outcome.changes if not c["ok"]]) == 2  # told as one

    async def test_one_that_is_set_does_not_repair_the_other(self):
        stack = Stack(**{"remind trash": ("Error: no time", 1), "remind doctor": ("set", 0)})

        outcome, _, _ = await _turn(Model(REMIND, '$ remind "doctor" Friday 10:00', "Good."),
                                    stack, voice=False, message=self.MESSAGE)

        assert outcome.text == f"The reminder is set.\n\n{NOT_SET}\nError: no time"


class TestARoundEndsTheTurnOnlyWhenItRepeatsAndNothingElse:
    """Ending the turn drops what else the round did: it ends only when every
    line the round ran repeated a failure."""

    async def test_a_call_that_could_not_run_next_to_a_repeat(self):
        outcome, _, _ = await _turn(
            Model(REMIND, f"{REMIND}\n? memory_list_add", ADD, "Good."),
            Stack(remind=NO_TIME), voice=False)

        assert outcome.calls == 4
        assert outcome.text.startswith("Coffee is on the Shopping list.")

    async def test_a_failing_read_next_to_a_repeat(self):
        outcome, _, _ = await _turn(
            Model(REMIND, f"{REMIND}\n$ memory find trash", REMIND, "Good."),
            Stack(remind=NO_TIME, memory_find=("Error: no card", 1)), voice=False)

        assert outcome.calls == 3


async def test_with_more_calls_every_result_keeps_the_reminder():
    """The model writes in the language it read last: a German card read for an
    English question needs the reminder, also next to a change."""
    _, _, talk = await _turn(
        Model(f"{ADD}\n$ memory find Coffee", "It is in the basement."),
        Stack(memory_find=("Kaffee: im Keller, zweites Regal", 0)), voice=False, language="en",
        message="Put coffee on the groceries list, and where is the old one?")

    added, found = [m["content"] for m in talk.messages if m["role"] == "tool"]
    assert added.endswith("(Answer marge in English.)")
    assert found.endswith("(Answer marge in English.)") and "already heard" not in found


async def test_a_result_of_a_read_keeps_the_language_reminder():
    _, _, talk = await _turn(Model("$ memory find kerzen", "Nichts."), Stack(), voice=False,
                             message="Haben wir Kerzen?", language="de")

    [result] = [m for m in talk.messages if m["role"] == "tool"]
    assert result["content"].endswith("(Answer marge in German.)")


# ── A reply that is only command lines ────────────────────────────────────

class TestAReplyThatIsOnlyCommandLinesIsTheCallItMeant:
    """Qwen sometimes writes the call as its answer's text instead of sending
    it. Then `stack memory list add ...` was posted as the answer, and
    nothing ran. The room's history kept the line as the agent's answer.
    The model then wrote it again in every later turn."""

    MESSAGE = "Chocolate on the shopping list"

    @pytest.mark.parametrize("text", [
        'stack memory list add shopping "Chocolate"',
        '```bash\nstack memory list add shopping "Chocolate"\n```',
        '`stack memory list add shopping "Chocolate"`',
        '$ stack memory list add shopping "Chocolate"',
    ], ids=["bare", "fenced", "backticks", "prompt"])
    async def test_it_runs_as_the_person_and_is_told_not_posted(self, text):
        stack = Stack(memory_list_add=("added Chocolate", 0))

        outcome, _, _ = await _turn(Model(Written(text), ""), stack, voice=False,
                                       message=self.MESSAGE)

        assert stack.lines == ["memory list add shopping Chocolate --as marge"]
        assert outcome.text == "Chocolate is on the Shopping list."
        assert "stack memory" not in outcome.text

    async def test_the_conversation_keeps_it_as_the_call_with_its_result(self):
        _, _, talk = await _turn(
            Model(Written('stack memory list add shopping "Chocolate"'), ""), Stack(),
            voice=False, message=self.MESSAGE)

        _, call, result, _ = talk.messages
        assert call["content"] == ""
        [sent] = call["tool_calls"]
        assert sent["function"]["name"] == "stack"
        assert json.loads(sent["function"]["arguments"]) == {
            "command": 'stack memory list add shopping "Chocolate"'}
        assert result["role"] == "tool" and result["tool_call_id"] == sent["id"]
        assert not any("stack memory" in (m.get("content") or "") for m in talk.messages
                       if m["role"] == "assistant")

    async def test_a_voice_room_hears_what_was_done_not_the_line(self):
        _, said, _ = await _turn(
            Model(Written('stack memory list add shopping "Chocolate"'), ""), Stack(),
            voice=True, message=self.MESSAGE)

        assert said == ["Chocolate is on the Shopping list."]

    async def test_two_lines_run_as_one_call_of_two_lines(self):
        stack = Stack()

        _, _, talk = await _turn(
            Model(Written("stack memory list add groceries Coffee\nstack memory find Coffee"),
                  ""), stack, voice=False)

        assert stack.lines == ["memory list add groceries Coffee --as marge",
                               "memory find Coffee"]
        assert len([m for m in talk.messages if m["role"] == "tool"]) == 1

    async def test_an_offered_command_without_a_status_entry_runs(self):
        """A stacklet's command is offered by its usage line. No stacklet ships
        a status entry for every command."""
        stack = Stack()

        await _turn(Model(Written("stack kettle boil"), ""), stack, voice=False,
                    message="Boil some water.")

        assert stack.lines == ["kettle boil"]

    async def test_an_echo_of_a_line_that_ran_in_the_turn_runs_once_and_is_not_posted(self):
        """The model ran the add, then wrote the same line as its answer."""
        stack = Stack(memory_list_add=("added Chocolate", 0))
        line = 'stack memory list add shopping "Chocolate"'

        outcome, _, talk = await _turn(
            Model('$ memory list add shopping "Chocolate"', Written(line), ""), stack,
            voice=False, message=self.MESSAGE)

        assert stack.lines == ["memory list add shopping Chocolate --as marge"]
        assert outcome.text == "Chocolate is on the Shopping list."
        assert not any("stack memory" in (m.get("content") or "") for m in talk.messages)

    async def test_an_echo_of_the_last_change_in_a_later_turn_is_not_run(self):
        """After the add, the room's history tempts the model to write it again
        for a "Thanks!". Nothing is added, and nothing is posted."""
        stack = Stack(memory_list_add=("added Chocolate", 0))
        line = 'stack memory list add shopping "Chocolate"'
        _, _, talk = await _turn(Model(Written(line), ""), stack, voice=False,
                                 message=self.MESSAGE)

        thanks, _, _ = await _turn(Model(Written(line)), stack, voice=False, message="Thanks!",
                                   talk=talk)

        assert len(stack.lines) == 1
        assert thanks.text == ""

    async def test_a_new_change_after_an_older_one_still_runs(self):
        """Only the conversation's last change counts as an echo: adding
        chocolate again after something else was added runs."""
        stack = Stack()
        _, _, talk = await _turn(
            Model(Written('stack memory list add shopping "Chocolate"'),
                  Written("stack memory list add shopping Milk"), ""),
            stack, voice=False, message=self.MESSAGE)
        stack.lines.clear()

        await _turn(Model(Written('stack memory list add shopping "Chocolate"'), ""), stack,
                    voice=False, message="Chocolate again", talk=talk)

        assert stack.lines == ["memory list add shopping Chocolate --as marge"]

    @pytest.mark.parametrize("text", [
        "```\nstack memory list add <list> <item>\nstack memory list show <list>\n```",
        'Doing that: stack memory list add shopping "Chocolate"',
        'Doing that:\nstack memory list add shopping "Chocolate"',
        "stack frobnicate the list",
    ], ids=["a usage example", "prose and a command", "prose line and a command line",
            "unknown command"])
    async def test_prose_or_an_unknown_command_stays_the_answer(self, text):
        stack = Stack()

        outcome, _, _ = await _turn(Model(Written(text)), stack, voice=False,
                                    message=self.MESSAGE)

        assert stack.lines == []
        assert outcome.text == text


# ── The same outcome is told once ─────────────────────────────────────────

class TestTheSameOutcomeIsToldOnce:
    """On the test machine a turn reached its time limit. Its answer had 14
    sentences "X is on the Groceries list.". It also had the same failure
    11 times, each with its reason. What the runtime tells is grouped: one sentence per
    command and list, one paragraph per failure reason. Every failure is still
    told."""

    CAMPING = ("✗ Groceries has no section 'Camping'", 1)
    FULL = ("✗ the store is down", 1)
    LOCKED = ("✗ Groceries is locked by marge", 1)

    async def test_fourteen_failures_with_three_reasons_are_three_paragraphs(self):
        items = {"Tent": self.CAMPING, "Pegs": self.CAMPING, "Tarp": self.CAMPING,
                 "Stove": self.CAMPING, "Gas": self.CAMPING, "Milk": self.FULL,
                 "Bread": self.FULL, "Eggs": self.FULL, "Butter": self.FULL, "Cheese": self.FULL,
                 "Apples": self.LOCKED, "Pears": self.LOCKED, "Grapes": self.LOCKED,
                 "Kiwis": self.LOCKED}
        stack = Stack(**{f"memory list add groceries {item} ": answer
                         for item, answer in items.items()})
        lines = "\n".join(f"$ memory list add groceries {item}" for item in items)

        outcome, _, _ = await _turn(Model(lines, "All on it!"), stack, voice=False)

        assert outcome.text == (
            "I could not put Tent, Pegs, Tarp, Stove and Gas on the "
            "Shopping list.\n✗ Groceries has no section 'Camping'\n\n"
            "I could not put Milk, Bread, Eggs, Butter and Cheese on the "
            "Shopping list.\n✗ the store is down\n\n"
            "I could not put Apples, Pears, Grapes and Kiwis on the "
            "Shopping list.\n✗ Groceries is locked by marge")
        assert len(outcome.changes) == 14  # the record keeps each

    async def test_fourteen_successes_told_by_the_runtime_are_one_sentence(self):
        items = ["Tent", "Pegs", "Tarp", "Stove", "Gas", "Milk", "Bread", "Eggs",
                 "Butter", "Cheese", "Apples", "Pears", "Grapes", "Kiwis"]
        lines = "\n".join(f"$ memory list add groceries {item}" for item in items)

        outcome, _, _ = await _turn(Model(lines, ""), Stack(), voice=False)

        assert outcome.text == ("Tent, Pegs, Tarp, Stove, Gas, Milk, Bread, Eggs, Butter, "
                                "Cheese, Apples, Pears, Grapes and Kiwis are on the Shopping "
                                "list.")

    async def test_changes_on_two_lists_stay_two_sentences(self):
        outcome, _, _ = await _turn(
            Model(f"{ADD}\n$ memory list add groceries Milk\n$ memory list add hardware Nails",
                  ""), Stack(), voice=False)

        assert outcome.text == ("Coffee and Milk are on the Shopping list. "
                                "Nails is on the hardware list.")

    async def test_lines_without_a_sentence_for_many_stay_apart(self):
        """A calendar entry has no sentence for several items: "Dentist and
        Parents' evening is on the calendar." would be wrong English."""
        outcome, _, _ = await _turn(
            Model("$ memory list add calendar Dentist\n$ memory list add calendar Parents-evening",
                  ""), Stack(), voice=False)

        assert outcome.text.count("calendar") == 2 and " and " not in outcome.text

    async def test_the_same_failure_without_items_is_one_paragraph(self):
        """Two reminders refused for the same reason: one paragraph, not two."""
        outcome, _, _ = await _turn(
            Model('$ remind "trash" tomorrow 8:00\n$ remind "doctor" Friday 10:00', "Good."),
            Stack(remind=NO_TIME), voice=False, message="Remind me of the trash and the doctor")

        assert outcome.text == f"{NOT_SET}\nError: usage: remind <when> <what>"

    @pytest.mark.parametrize("answer, text", [
        (("added Coffee", 0), "Coffee is on the Shopping list."),
        (REFUSED, "I could not put Coffee on the Shopping list.\n"
                  "✗  core's card door does not answer"),
    ], ids=["one change", "one failure"])
    async def test_one_change_or_one_failure_is_told_as_before(self, answer, text):
        outcome, _, _ = await _turn(Model(ADD, ""), Stack(memory_list_add=answer), voice=False)

        assert outcome.text == text


# ── A list shown in a text room ───────────────────────────────────────────

LIST = ("Groceries (family/lists/groceries.md): 3 open, 0 done\n- [ ] toilet paper\n"
        "## Milk Products\n- [ ] butter\n- [ ] gouda")


@VOICE
async def test_a_list_shown_in_a_text_room_asks_for_it_whole(voice):
    """The runtime knows the result is a list and the room is read, not heard.
    The result asks for the list whole, as the list writes it. An A/B on the
    family's model: with this note and the text room's line, the whole list
    came in 10 of 10 runs. Without them it came in 0 of 10. A voice room
    keeps its short answer."""
    _, _, talk = await _turn(Model("$ memory list show groceries", "Three things."),
                             Stack(memory_list_show=(LIST, 0)), voice=voice,
                             message="What's on the shopping list?")

    [result] = [m["content"] for m in talk.messages if m["role"] == "tool"]
    if voice:
        assert result.endswith("(Answer marge in English.)")
    else:
        assert result.startswith(LIST) and result.endswith(
            "(Answer marge in English. This chat is read, not heard: if they asked what is on "
            "this list, show it whole. Copy every item and every ## heading exactly as written "
            "above, without translating them.)")


async def test_a_change_in_a_text_room_keeps_the_plain_reminder():
    _, _, talk = await _turn(Model(ADD, "Good."), Stack(), voice=False)

    [result] = [m["content"] for m in talk.messages if m["role"] == "tool"]
    assert result.endswith("(Answer marge in English.)")
