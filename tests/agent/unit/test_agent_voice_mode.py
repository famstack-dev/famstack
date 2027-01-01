"""A conversation that is heard: every turn spoken in the house.

With the voice module on, the family should hear something soon after
they asked. First they hear a short filler. Then they hear what a change
did and what a long command is doing. Last they hear the answer. They
should hear everything once and in order. They should never wait for a
filler or a status line once the answer is ready.

These tests drive the module the way the loop does. They send the turn's
start, then a tool round and its result. Then they send what the runtime
told, and last the complete answer.
"""

from __future__ import annotations

import asyncio
import json
import tomllib
from types import SimpleNamespace

from .command_list import start_agent
from .paths import BOT, FAMILIAR, STACKY, load_bot, FIXTURES  # noqa: E402,F401

from . import test_agent_contract as contract  # noqa: E402

from stack.ai.language import written_in  # noqa: E402

from stacklets.agent.familiar.kernel import Turn  # noqa: E402
from stacklets.agent.familiar.presence.courtesy import Courtesy  # noqa: E402
from stacklets.agent.familiar.presence.fillers import LONG_WAIT_TOKENS, PhraseBook  # noqa: E402
from stacklets.agent.familiar.presence.status_lines import StatusLines  # noqa: E402
from stacklets.agent.familiar.toolbox import CommandTable  # noqa: E402
from stacklets.agent.familiar.presence.voice_mode import STATUS_AFTER_COMMAND, STATUS_AFTER_TURN, VoiceMode  # noqa: E402

BOOK = PhraseBook.load()


def _phrases(kind: str, language: str, topic: str = "") -> list[str]:
    return [p.text for p in BOOK.matching(language, kind=kind, topic=topic)]


PHRASES = {kind: {lang: _phrases(kind, lang) for lang in ("de", "en")}
           for kind in ("lookup", "action", "open", "thanks")}
# What a turn without a message's words hears first: the lookup phrases.
FILLERS = {"de": PHRASES["lookup"]["de"], "en": PHRASES["lookup"]["en"]}

LINES = StatusLines(CommandTable({"memory list show": {"en": "Checking the {list} list…",
                                                       "de": "Schaue auf die Liste {list}…"},
                                  "memory find": {"en": "Looking for “{rest}”…",
                                                  "de": "Suche nach „{rest}“…"},
                                  "*": {"en": "One moment", "de": "Einen Moment"}},
                                 tool="stack"))


class Speaker:
    """Stands in for `stack ai say --no-wait`: records each utterance with
    its language, and holds each one until the test lets it play."""

    def __init__(self):
        self.said: list[tuple[str, str]] = []
        self.playing = asyncio.Event()

    async def __call__(self, text: str, language: str) -> None:
        self.said.append((text, language))
        await self.playing.wait()
        self.playing.clear()

    @property
    def texts(self) -> list[str]:
        return [text for text, _ in self.said]

    async def plays_all(self) -> None:
        for _ in range(20):
            self.playing.set()
            await asyncio.sleep(0)


def _voice(speaker: Speaker, **options) -> VoiceMode:
    return VoiceMode(say=speaker, lines=LINES,
                     **{"filler_after": 0.0, "status_after_turn": 0.0,
                        "status_after_command": 0.0, **options})


def _turn(language: str = "en") -> Turn:
    return Turn(person="marge", room="!dm:simpson", language=language, voice_room=True)


def _call(name: str, arguments: dict) -> SimpleNamespace:
    return SimpleNamespace(tool_calls=[SimpleNamespace(name=name, arguments=arguments)])


async def _writes(voice: VoiceMode, turn: Turn, reply: str) -> str:
    """The final reply as the loop hands it over, complete; the chat's text."""
    answer = await voice.message_end(reply, turn)
    spoken = await voice.answer_ready(answer, turn)
    return f"🔊 {answer}" if spoken else answer


async def _until(done, seconds: float = 2.0) -> None:
    for _ in range(int(seconds / 0.005)):
        if done():
            return
        await asyncio.sleep(0.005)


async def test_a_filler_is_heard_at_once_and_then_the_answer():
    speaker, turn = Speaker(), _turn()
    voice = _voice(speaker)

    await voice.agent_start(turn)
    await _until(lambda: speaker.said)
    answer = await _writes(voice, turn, "Milk and eggs are on the list. Nothing else.")
    await speaker.plays_all()

    assert speaker.said[0] == (FILLERS["en"][0], "en")
    assert speaker.texts[1:] == ["Milk and eggs are on the list.", "Nothing else."]
    assert answer == "🔊 Milk and eggs are on the list. Nothing else."


async def test_a_long_answer_starts_with_its_first_sentence_alone():
    """The speaker makes a whole call before anything plays: 518 characters
    took 27 s on the test machine. The first sentence of an answer
    therefore goes alone. The rest follows as one call, made while it plays."""
    speaker, turn = Speaker(), _turn()
    voice = _voice(speaker)
    await voice.agent_start(turn)
    await _until(lambda: speaker.said)  # the filler plays, and the answer waits behind it

    await _writes(voice, turn, "For pancakes you need flour, eggs and milk. "
                               "Stir it all into a smooth batter. Let it rest a moment.")
    await speaker.plays_all()

    assert speaker.texts[1:] == ["For pancakes you need flour, eggs and milk.",
                                 "Stir it all into a smooth batter. Let it rest a moment."]


async def test_every_answer_is_said_in_a_language():
    """`ai say` cannot tell the language of "Gern geschehen." and read it in the
    house's voice (English on the test machine). An answer goes with its own
    language when it can be told, else with the turn's."""
    speaker, turn = Speaker(), _turn("de")
    voice = _voice(speaker, filler_after=10.0, detect_language=written_in)

    await voice.agent_start(turn)
    await _writes(voice, turn, "Gern geschehen.")
    await speaker.plays_all()
    english = _turn("de")
    await voice.agent_start(english)
    await _writes(voice, english, "The dentist is at nine tomorrow morning.")
    await speaker.plays_all()

    assert speaker.said == [("Gern geschehen.", "de"),
                            ("The dentist is at nine tomorrow morning.", "en")]


async def test_a_reminder_request_gets_an_action_filler_in_both_languages():
    """"Erinnere mich in 5 Minuten ..." got "Lass mich überlegen." on the test
    machine: a reminder request is an action, wherever its verb stands."""
    for language, message in (("de", "Stacky, erinnere mich in 5 Minuten an die Pizza"),
                              ("de", "Hey, erinnerst du Bart morgen ans Training?"),
                              ("en", "Stacky, remind me in 5 minutes to take the pizza out"),
                              ("en", "Okay, remind Bart tomorrow about football")):
        speaker = Speaker()
        voice = _voice(speaker)
        turn = Turn(person="marge", room="!dm:simpson", language=language, message=message,
                    voice_room=True)

        await voice.agent_start(turn)
        await _until(lambda: speaker.said)

        assert speaker.texts[0] in PHRASES["action"][language], message


async def test_an_answer_that_comes_quickly_needs_no_filler():
    speaker, turn = Speaker(), _turn()
    voice = _voice(speaker, filler_after=0.2)

    await voice.agent_start(turn)
    await _writes(voice, turn, "Hello Marge.")
    await asyncio.sleep(0.3)
    await speaker.plays_all()

    assert speaker.texts == ["Hello Marge."]


async def test_a_tool_round_is_said_as_its_status_line():
    speaker, turn = Speaker(), _turn("en")
    voice = _voice(speaker, filler_after=10.0)

    await voice.agent_start(turn)
    await voice.tool_execution_start(_call("stack", {"command": "memory find tent"}), turn)
    await speaker.plays_all()

    assert speaker.said == [("Looking for tent", "en")]


async def test_a_tool_round_in_a_short_turn_is_not_said():
    """Two utterances before the answer delay the answer, because both are
    heard. The dry run's answer waited 4 s for them."""
    speaker, turn = Speaker(), _turn("en")
    voice = _voice(speaker, status_after_turn=5.0)

    await voice.agent_start(turn)
    await _until(lambda: speaker.said)
    await voice.tool_execution_start(_call("stack", {"command": "memory find tent"}), turn)
    await speaker.plays_all()

    assert speaker.texts == [FILLERS["en"][0]]


async def test_what_waits_to_fill_the_silence_is_dropped_once_the_answer_starts():
    speaker, turn = Speaker(), _turn("en")
    voice = _voice(speaker)

    await voice.agent_start(turn)
    await _until(lambda: speaker.said)          # the filler plays and holds the speaker
    await voice.tool_execution_start(_call("stack", {"command": "memory find tent"}), turn)
    await _writes(voice, turn, "The tent is in the garage.")
    await speaker.plays_all()

    assert speaker.texts == [FILLERS["en"][0], "The tent is in the garage."]


async def test_the_answer_is_heard_in_order_one_utterance_at_a_time():
    """Two `ai say` calls at once played the shorter sentence first."""
    speaker, turn = Speaker(), _turn("en")
    voice = _voice(speaker)

    await voice.agent_start(turn)
    await _until(lambda: speaker.said)             # the filler plays and holds the speaker
    await _writes(voice, turn, "Milk and eggs are on the groceries list. Shall I add anything?")
    in_flight = len(speaker.said)
    await speaker.plays_all()

    assert in_flight == 1, "the answer waits until the filler played"
    assert speaker.texts == [FILLERS["en"][0], "Milk and eggs are on the groceries list.",
                             "Shall I add anything?"]


async def test_a_call_written_as_fields_is_said_as_the_line_it_runs():
    speaker, turn = Speaker(), _turn("en")
    voice = VoiceMode(say=speaker, lines=LINES,
                      line_of=lambda name, arguments: "memory find moe --type email",
                      filler_after=10.0, status_after_turn=0.0, status_after_command=0.0)

    await voice.agent_start(turn)
    await voice.tool_execution_start(
        _call("stack memory find", {"words": "moe", "type": "email"}), turn)
    await speaker.plays_all()

    assert speaker.texts == ["Looking for moe"]


async def test_the_next_turn_gets_another_filler():
    speaker = Speaker()
    voice = _voice(speaker)

    for _ in range(2):
        turn = _turn("en")
        await voice.agent_start(turn)
        await _until(lambda: len(speaker.said) % 2 == 1)
        await _writes(voice, turn, "Done.")
        await voice.agent_end(None, turn)
        await speaker.plays_all()

    assert speaker.texts == [FILLERS["en"][0], "Done.", FILLERS["en"][1], "Done."]


async def test_the_general_line_fills_only_a_wait_nothing_filled_yet():
    speaker, turn = Speaker(), _turn("en")
    voice = _voice(speaker)

    await voice.agent_start(turn)
    await _until(lambda: speaker.said)
    await voice.tool_execution_start(_call("stack", {"command": "kettle status"}), turn)
    await speaker.plays_all()

    assert speaker.texts == [FILLERS["en"][0]]


async def test_the_model_is_told_a_voice_rooms_answers_are_heard():
    section = _voice(Speaker()).system_section()

    assert "This room is a voice room" in section and "heard" in section


class TestAnswersAreWrittenForTheEar:
    """A rule alone still left lists in one answer in seven. Rules with
    example answers made answers sound right when heard."""

    def test_the_section_carries_the_rules(self):
        section = _voice(Speaker()).system_section()

        for rule in ("Start with the answer", "one to three sentences",
                     "no lists, markdown, parentheses, symbols, links or emoji",
                     "name two or three, then ask", "at most one question",
                     "either-or question",
                     "Vary your wording"):
            assert rule in section, rule

    def test_it_shows_german_and_english_answers_after_the_commands_ran(self):
        section = _voice(Speaker()).system_section()
        examples = [line for line in section.splitlines() if line.startswith("> ")]

        assert len(examples) == 8  # four exchanges, three German and one English
        assert "Soll ich den Rest vorlesen?" in section
        assert "What's on tomorrow?" in section
        assert "after the commands ran" in section


async def test_a_turn_of_another_room_hears_nothing():
    """Voice mode is a room mode. A turn whose room is no voice room gets no
    filler, no status line and no spoken answer. Its record notes no filler."""
    speaker = Speaker()
    voice = _voice(speaker)
    turn = Turn(person="marge", room="!kitchen:simpson", language="en",
                message="What's on the shopping list?")
    result = SimpleNamespace(notes={})

    await voice.agent_start(turn)
    await voice.tool_execution_start(_call("stack", {"command": "memory find tent"}), turn)
    await voice.told("Milk is on the Shopping list.", turn)
    spoken = await voice.answer_ready("Milk and eggs.", turn)
    await voice.agent_end(result, turn)
    await speaker.plays_all()

    assert speaker.said == [] and not spoken and result.notes == {}


def test_voice_in_the_settings_leaves_the_prompt_as_it_is(tmp_path):
    agent = load_bot()

    def prompt(plugins):
        return agent.AgentBot(homeserver="http://127.0.0.1:1", user_id="@stacky-bot:home.test",
                              password="test",
                              session_dir=str(start_agent(tmp_path, data=plugins[0])),
                              plugins=plugins).agent.cache.prompt.system

    without, with_voice = prompt(["status-line"]), prompt(["status-line", "voice"])

    # The bot has a speaker. Thus voice rooms work and their section is there.
    assert _voice(Speaker()).system_section().strip() in without
    assert with_voice == without


class TestABotWithoutASpeaker:
    """`Ports.speaker` is the one switch for speech: a bot without one says
    nothing aloud, and its prompt offers nothing that would."""

    def _agent(self, tmp_path, model, runner=None):
        return contract._agent(tmp_path, model, runner=runner, plugins=("personality", "aloud"),
                               language="en")

    async def test_a_reminder_is_scheduled_as_text_only(self, tmp_path):
        model = contract.ScriptedModel(
            ("remind", {"action": "add", "text": "Get the cake out", "in_minutes": 4}),
            "I'll remind you in 4 minutes.")
        runner = contract.Runner()
        agent = self._agent(tmp_path, model, runner)

        await agent.answer(contract._from_ann("Remind me in 4 minutes about the cake."))

        scheduled = [line for line in runner.lines if line.startswith("core schedule add")]
        assert len(scheduled) == 1 and " messages send " in scheduled[0]
        assert not any(" ai say " in line for line in runner.lines)

    def test_the_prompt_names_neither_aloud_nor_the_speaking_skill(self, tmp_path):
        prompt = self._agent(tmp_path, contract.ScriptedModel()).cache.prompt

        text = prompt.system + json.dumps(prompt.tools)
        assert "aloud" not in text and "speaking" not in text


# ── Fillers that fit the message and the wait ─────────────────────────────

def _asked(text: str, language: str = "en", *, uncached: int = 0,
           lists: dict[str, str] | None = None) -> Turn:
    return Turn(person="marge", room="!dm:simpson", language=language, message=text, voice_room=True,
                uncached_tokens=uncached, list_titles=lists or {})


async def _heard(voice: VoiceMode, speaker: Speaker, turn: Turn) -> list[str]:
    """What the turn says before its answer."""
    before = len(speaker.said)
    await voice.agent_start(turn)
    for _ in range(8):
        await speaker.plays_all()
        await asyncio.sleep(0.002)
    await voice.agent_end(None, turn)
    return speaker.texts[before:]


class TestTheFillerFitsTheMessage:
    async def test_a_lookup_an_action_and_an_open_question_each_get_their_own(self):
        cases = [("Wann kommt Oma?", "de", PHRASES["lookup"]["de"][0]),
                 ("Setz bitte Kerzen auf die Einkaufsliste.", "de", PHRASES["action"]["de"][0]),
                 ("Was sollen wir am Wochenende machen?", "de", PHRASES["open"]["de"][0]),
                 ("When is the dentist?", "en", PHRASES["lookup"]["en"][0]),
                 ("Remind me to call Patty at five.", "en", PHRASES["action"]["en"][0]),
                 ("Why is the sky blue?", "en", PHRASES["open"]["en"][0])]
        for text, language, expected in cases:
            speaker = Speaker()
            assert await _heard(_voice(speaker), speaker, _asked(text, language)) == [expected], \
                text

    async def test_a_greeting_and_small_talk_get_none(self):
        for text, language in (("Hallo Stacky!", "de"), ("Wie geht es dir heute?", "de"),
                               ("Good morning", "en"), ("Do you like autumn?", "en")):
            speaker = Speaker()
            assert await _heard(_voice(speaker), speaker, _asked(text, language)) == [], text

    async def test_a_topic_the_agent_has_a_tool_for_is_named(self):
        cases = [("Was steht auf der Einkaufsliste?", "de", "Ich schau auf die Einkaufsliste."),
                 ("Was steht diese Woche im Kalender?", "de", "Ich schau in den Kalender."),
                 ("What is on the groceries list?", "en", "I'll check the groceries list."),
                 ("What does the insurance letter say?", "en", "I'll find that document.")]
        for text, language, expected in cases:
            speaker = Speaker()
            turn = _asked(text, language, lists={"groceries": "Groceries"})
            assert await _heard(_voice(speaker), speaker, turn) == [expected], text

    async def test_never_the_same_phrase_twice_in_a_row_across_turns(self):
        speaker = Speaker()
        voice = _voice(speaker)
        heard = []
        for text in ("When is Grandpa coming?", "And tomorrow?", "Where is the tent?",
                     "Who is cooking today?", "When is school?", "What is there to eat?",
                     "And on Friday?"):
            heard += await _heard(voice, speaker, _asked(text))

        assert len(heard) == 7 and all(a != b for a, b in zip(heard, heard[1:])), heard

    async def test_no_phrase_says_good_question_or_still_working(self):
        texts = [p.text for p in BOOK.phrases.values()]

        assert "Gute Frage." not in texts and "Good question." not in texts
        assert not [t for t in texts if "gleich so weit" in t or "Still on it" in t]


class TestALongWait:
    """A turn whose uncached prompt is long hears "One moment." at once, then
    the phrase for its message. Nothing else fills the wait."""

    async def test_opens_with_one_moment_then_the_phrase_for_the_message(self):
        speaker = Speaker()
        turn = _asked("What's on the shopping list?", uncached=LONG_WAIT_TOKENS)

        assert await _heard(_voice(speaker, filler_after=10.0), speaker, turn) == \
            ["One moment.", "I'll check the shopping list."]

    async def test_a_greeting_gets_only_one_moment(self):
        speaker = Speaker()

        assert await _heard(_voice(speaker), speaker,
                            _asked("Hello Stacky!", uncached=LONG_WAIT_TOKENS)) == ["One moment."]

    async def test_in_german_it_is_moment_kurz(self):
        speaker = Speaker()

        assert await _heard(_voice(speaker), speaker,
                            _asked("Guten Morgen!", "de", uncached=9_000)) == ["Moment kurz."]

    async def test_a_short_wait_is_as_warm(self):
        speaker = Speaker()

        assert await _heard(_voice(speaker), speaker,
                            _asked("Hello Stacky!", uncached=LONG_WAIT_TOKENS - 1)) == []

    async def test_nothing_else_is_said_while_it_works(self):
        """German, because its phrases share a word: "Moment kurz." and
        "Moment, ich schau mal nach."."""
        speaker, turn = Speaker(), _asked("Wann kommt Oma?", "de", uncached=12_000)
        voice = _voice(speaker)

        await voice.agent_start(turn)
        for _ in range(60):
            await speaker.plays_all()
            await asyncio.sleep(0.01)
        await _writes(voice, turn, "Oma kommt am Sonntag.")
        await speaker.plays_all()

        # Not "Moment, ich schau mal nach." after "Moment kurz.": one "Moment".
        assert speaker.texts == ["Moment kurz.", "Ich schau mal.", "Oma kommt am Sonntag."]


class TestEveryChoiceIsRecorded:
    """The choice goes on the turn's record, through the turn's result."""

    async def _recorded(self, turn: Turn) -> dict:
        speaker, voice = Speaker(), _voice(Speaker())
        result = SimpleNamespace(notes={})
        await voice.agent_start(turn)
        await speaker.plays_all()
        await voice.agent_end(result, turn)
        return result.notes.get("filler")

    async def test_the_features_the_phrase_ids_and_the_selector(self):
        recorded = await self._recorded(
            _asked("What's on the shopping list?", uncached=5_000))

        assert recorded == {
            "selector": "rules-1", "phrases": ["en/opener", "en/list-check"],
            # What it saw: the message as written, not a rule's reading of it.
            "features": {"text": "What's on the shopping list?", "language": "en",
                         "uncached_tokens": 5_000, "names": [], "recent": []},
            # What the rules read it as.
            "derived": {"kind": "lookup", "topic": ["list", "shopping list"], "wait": "long"}}

    async def test_a_greeting_records_that_nothing_was_chosen(self):
        assert (await self._recorded(_asked("Hello!")))["phrases"] == []


class TestThePhraseFiles:
    def test_each_phrase_has_an_id_its_language_text_and_tags(self):
        for phrase in BOOK.phrases.values():
            assert phrase.id and phrase.text and phrase.language in ("de", "en")
            assert phrase.kind in ("lookup", "action", "open", "thanks", "any")
            assert phrase.wait in ("any", "long")
            assert phrase.topic in ("", "list", "calendar", "document")

    def test_four_to_six_phrases_per_kind_and_language(self):
        for kind in ("lookup", "action", "open", "thanks"):
            for language in ("de", "en"):
                assert 4 <= len(_phrases(kind, language)) <= 6, (kind, language)


class TestTheReviewedTable:
    """The 30 messages of the filler review, as a fixture. Each row is what
    one message hears in a warm turn, a short cold turn and a long cold
    turn. One voice module per column says them in this order."""

    TABLE = tomllib.loads((FIXTURES / "filler-table.toml")
                          .read_text(encoding="utf-8"))["row"]

    async def _column(self, uncached: int, column: str):
        """A thank-you's courtesy comes from the runtime (`familiar.presence.courtesy`): the
        whole answer, or told first; every other message hears the voice module."""
        speaker, courtesy = Speaker(), Courtesy()
        voice = _voice(speaker)
        for row in self.TABLE:
            turn = _asked(row["message"], row["language"], uncached=uncached,
                          lists={"groceries": "Groceries", "todos": "Todos"})
            said = (courtesy.reply(row["message"], row["language"])
                    or courtesy.preface(row["message"], row["language"]))
            heard = [said] if said else await _heard(voice, speaker, turn)
            assert heard == row[column], (row["message"], column)

    async def test_warm(self):
        await self._column(0, "warm")

    async def test_short_cold(self):
        await self._column(LONG_WAIT_TOKENS - 1, "warm")

    async def test_long_cold(self):
        await self._column(16_000, "long_cold")


class TestAThankYou:
    """A thank-you is the runtime's to answer (`familiar.presence.courtesy`).
    The voice module says no filler for it."""

    def test_alone_it_is_the_whole_answer_never_the_same_twice_in_a_row(self):
        courtesy = Courtesy()

        first, second = courtesy.reply("Thank you!", "en"), courtesy.reply("Thanks!", "en")

        assert first == PHRASES["thanks"]["en"][0] and second == PHRASES["thanks"]["en"][1]
        assert courtesy.reply("Thanks, and tomorrow?", "en") is None
        assert courtesy.reply("What's on tomorrow?", "en") is None

    def test_it_answers_in_the_language_of_the_turn(self):
        """A turn without a language takes the one of the thank-you."""
        courtesy = Courtesy()

        assert courtesy.reply("Stacky, danke!", "en") == PHRASES["thanks"]["en"][0]
        assert courtesy.reply("Thanks a lot!", "de") == PHRASES["thanks"]["de"][0]
        assert courtesy.reply("Stacky, danke!", "") == PHRASES["thanks"]["de"][1]

    def test_with_more_in_it_its_courtesy_is_told_first(self):
        courtesy = Courtesy()

        assert courtesy.preface("Thanks, and tomorrow?", "en") == PHRASES["thanks"]["en"][0]
        assert courtesy.preface("Thank you!", "en") is None
        assert courtesy.preface("What's on tomorrow?", "en") is None

    async def test_the_voice_module_says_the_told_courtesy_first_and_no_filler(self):
        speaker, turn = Speaker(), _asked("Thanks, and tomorrow?")
        voice = _voice(speaker)

        await voice.agent_start(turn)
        await voice.told("No problem.", turn)
        await asyncio.sleep(0.01)
        await _writes(voice, turn, "Tomorrow is brunch.")
        await speaker.plays_all()

        assert speaker.texts == ["No problem.", "Tomorrow is brunch."]


# ── A status line only for a long command in a long turn ─────────────────

class Clock:
    """A scripted clock: time moves only when the test says so."""

    def __init__(self):
        self.now = 0.0
        self._sleepers: list[tuple[float, asyncio.Future]] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        wake = asyncio.get_running_loop().create_future()
        self._sleepers.append((self.now + seconds, wake))
        await wake

    async def to(self, moment: float) -> None:
        """Move time to `moment`, waking every sleeper whose time has come."""
        self.now = moment
        for when, wake in list(self._sleepers):
            if when <= moment and not wake.done():
                wake.set_result(None)
                self._sleepers.remove((when, wake))
        for _ in range(10):
            await asyncio.sleep(0)


class Heard:
    """A speaker that plays at once and notes when each utterance was asked for."""

    def __init__(self, clock: Clock):
        self.clock, self.said = clock, []

    async def __call__(self, text: str, language: str) -> None:
        self.said.append((self.clock(), text))


class TestAStatusLineOnlyForALongCommandInALongTurn:
    """Said once the turn has waited 10 s for its answer and the command has run
    2 s. On the test machine, a status line that had started delayed a ready
    answer by 3 s."""

    def _voice(self, clock: Clock, heard: Heard) -> VoiceMode:
        return VoiceMode(say=heard, lines=LINES, clock=clock, sleep=clock.sleep)

    async def _turn(self, clock, message, *, uncached=0):
        return Turn(person="marge", room="!dm:simpson", language="en", message=message, voice_room=True,
                    started=clock(), uncached_tokens=uncached)

    def test_the_thresholds(self):
        assert (STATUS_AFTER_TURN, STATUS_AFTER_COMMAND) == (10.0, 2.0)

    async def test_a_quick_add_in_a_warm_turn_hears_none(self):
        clock = Clock()
        heard, add = Heard(clock), _call("stack", {"command": "memory list add groceries Milk"})
        voice = self._voice(clock, heard)
        turn = await self._turn(clock, "Put milk on the shopping list.")

        await voice.agent_start(turn)
        await clock.to(0.4)
        await voice.tool_execution_start(add, turn)
        await clock.to(0.8)
        voice.tool_result("stack", "added Milk", turn)
        await voice.told("Milk is on the Shopping list.", turn)
        await clock.to(2.5)
        await voice.answer_ready("Anything else?", turn)
        await clock.to(20)

        assert [text for _, text in heard.said] == [
            "Will do.", "Milk is on the Shopping list.", "Anything else?"]

    async def test_a_long_search_is_said_at_ten_seconds(self):
        clock = Clock()
        heard, search = Heard(clock), _call("stack", {"command": "memory find insurance"})
        voice = self._voice(clock, heard)
        turn = await self._turn(clock, "What does the insurance say?")

        await voice.agent_start(turn)
        await clock.to(3)
        await voice.tool_execution_start(search, turn)
        await clock.to(9.9)
        before = list(heard.said)
        await clock.to(10)

        assert "Looking for insurance" not in [text for _, text in before]
        assert heard.said[-1] == (10, "Looking for insurance")

    async def test_a_quick_add_in_a_cold_turn_hears_none(self):
        clock = Clock()
        heard, add = Heard(clock), _call("stack", {"command": "memory list add groceries Milk"})
        voice = self._voice(clock, heard)
        turn = await self._turn(clock, "Put milk on the shopping list.", uncached=17_000)

        await voice.agent_start(turn)
        await clock.to(31)
        await voice.tool_execution_start(add, turn)
        await clock.to(31.4)
        voice.tool_result("stack", "added Milk", turn)
        await voice.told("Milk is on the Shopping list.", turn)
        await clock.to(40)

        assert [text for _, text in heard.said] == [
            "One moment.", "Will do.", "Milk is on the Shopping list."]

    async def test_a_long_search_in_a_cold_turn_is_said_two_seconds_in(self):
        clock = Clock()
        heard, search = Heard(clock), _call("stack", {"command": "memory find insurance"})
        voice = self._voice(clock, heard)
        turn = await self._turn(clock, "What does the insurance say?", uncached=17_000)

        await voice.agent_start(turn)
        await clock.to(31)
        await voice.tool_execution_start(search, turn)
        await clock.to(32.9)
        assert "Looking for insurance" not in [text for _, text in heard.said]
        await clock.to(33)

        assert heard.said[-1] == (33, "Looking for insurance")
