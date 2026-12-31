"""A voice message is answered in text. A voice message goes only when asked for.

A spoken message is answered in the chat with what was heard quoted
above the text, as a typed one is answered with the text. No voice
message follows it: the one that did read a command's usage text aloud
for a minute, and was not useful. Someone who wants a voice
message asks for one, typed or spoken. The model sends it with the
`voice` command. It uses the voice that famstack's voice table names for
its language (`stack.ai.voice`).

The bot is built as famstack's bot runner builds it, with the
environment core renders for the bots (`SPEECH_URL`, `SPEECH_KEY`,
`SPEECH_VOICES_JSON`). It gets each message as the framework hands it
to handlers: a voice message already transcribed (`stack.bot.voice`).
Three outsiders stand in on localhost, over real HTTP: the homeserver,
the model server and the speech server.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from .matrix_bot import AGENT, DIRECT, FAMILY, HOMER, MARGE, MOE, Bot  # noqa: F401
from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, MODEL, STACKY, load_bot  # noqa: F401
from .stand_ins import SPEECH_KEY, VOICES, Homeserver, SpeechServer  # noqa: F401
from stack.ai.voice import speech_request, voice_for, voices
from .test_agent_own_runtime import StackServer

from stacklets.agent.bot.matrix_channel import quoted
from stacklets.agent.familiar.sessions import Prompt


def _agent_module():
    return load_bot()


def _asked(model_server) -> str:
    """What the model read as the person's message in the turn's first call."""
    return model_server.requests[0]["messages"][-1]["content"]


async def _eventually(done, seconds: float = 5.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if done():
            return
        await asyncio.sleep(0.01)


# ── A spoken message ──────────────────────────────────────────────────────

class TestASpokenMessageIsAnsweredInText:
    """The voice message that answered a voice message read a command's usage
    text aloud for a minute, and was not useful."""

    @pytest.mark.parametrize("heard, answer", [
        ("Setz Donuts und Duff auf die Einkaufsliste",
         "Auf der **Einkaufsliste** stehen Donuts und Duff 🍩."),
        ("What's on the groceries list?", "Milk and eggs are on the **groceries** list 🥛."),
    ])
    async def test_the_chat_shows_what_was_heard_and_the_answer_and_nothing_else(
            self, bot, homeserver, model_server, speech_server, heard, answer):
        model_server.answers(answer)

        await bot.speaks(heard)

        [text] = homeserver.sent
        assert (text["msgtype"], text["body"]) == ("m.text", f"> {heard}\n\n{answer}")
        assert speech_server.requests == [] and homeserver.uploads == []
        [turn] = bot.turns()
        assert turn["sent"] == ["$sent-1"]

    async def test_the_model_is_not_told_that_its_answer_is_heard(self, bot, model_server):
        model_server.answers("Donuts and Duff are on it.")

        await bot.speaks("Put donuts and Duff on the shopping list")

        assert "to be heard" not in _asked(model_server)
        assert "heard as well as read" not in _asked(model_server)

    async def test_something_said_in_the_house_is_spoken_there_and_not_sent_as_well(
            self, bot, homeserver, model_server, speech_server):
        """From the bedroom, "tell the living room dinner is ready": the Mac
        says it (`stack ai say`, through `aloud`), and the chat reads it."""
        stack_api = StackServer()
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", stack_api.port
        model_server.calls(("stack", {"command": "aloud"})).answers("Dinner is ready.")
        try:
            await bot.speaks("Tell the living room that dinner is ready.")
            await _eventually(lambda: stack_api.lines)  # the Mac speaks after the turn
        finally:
            stack_api.close()

        [text] = homeserver.sent
        assert text["body"].endswith("Dinner is ready.")
        assert stack_api.lines == [["ai", "say", "--no-wait", "--language", "en", "Dinner is ready."]]
        assert speech_server.requests == []

    async def test_a_refused_say_is_not_told_once_aloud_works(
            self, bot, homeserver, model_server):
        """The model tries `ai say`, reads that speaking goes through `aloud`,
        and calls that. The answer is heard. The chat shows it without the refusal."""
        stack_api = StackServer()
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", stack_api.port
        (model_server.calls(("stack", {"command": 'ai say "Das Essen ist fertig."'}))
         .calls(("stack", {"command": "aloud"})).answers("Das Essen ist fertig."))
        try:
            await bot.types("Sag bitte laut, dass das Essen fertig ist.")
            await _eventually(lambda: stack_api.lines)  # the Mac speaks after the turn
        finally:
            stack_api.close()

        [text] = homeserver.sent
        assert text["body"] == "🔊 Das Essen ist fertig."
        assert stack_api.lines == [
            ["ai", "say", "--no-wait", "--language", "de", "Das Essen ist fertig."]]

    async def test_a_refused_say_without_aloud_is_told_as_a_failure(
            self, bot, homeserver, model_server):
        """The model claims it spoke, but nothing was heard: the chat says so."""
        stack_api = StackServer()
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", stack_api.port
        (model_server.calls(("stack", {"command": 'ai say "Das Essen ist fertig."'}))
         .answers("Ich habe es laut gesagt."))
        try:
            await bot.types("Sag bitte laut, dass das Essen fertig ist.")
        finally:
            stack_api.close()

        [text] = homeserver.sent
        assert text["body"].startswith("Das konnte ich nicht laut sagen.")
        assert "Ich habe es laut gesagt." not in text["body"]
        assert stack_api.lines == []

    async def test_a_voice_message_asked_for_by_voice_is_sent_once(
            self, bot, homeserver, model_server, speech_server):
        """Asked for in a voice message, `voice` sends one, as when typed."""
        model_server.calls(POKER).answers("It is above.")

        await bot.speaks("Send me what's on today as a voice message.")

        assert [sent["msgtype"] for sent in homeserver.sent] == ["m.audio", "m.text"]
        assert [request["input"] for request in speech_server.requests] == ["Poker night is on tonight."]
        assert "Sent as a voice message." in model_server.requests[1]["messages"][-1]["content"]


# ── A typed message, and the resting state ────────────────────────────────

class TestOnlyASpokenMessageIsAnsweredBySpeech:

    async def test_a_typed_message_gets_text_only(self, bot, homeserver, model_server,
                                                  speech_server):
        model_server.answers("Milk and eggs are on the shopping list.")

        await bot.types("What's on the shopping list?")

        [text] = homeserver.sent
        assert text["body"] == "Milk and eggs are on the shopping list."
        assert speech_server.requests == []
        assert "to be heard" not in _asked(model_server)

    async def test_a_voice_message_for_someone_else_gets_nothing(self, bot, homeserver,
                                                                 model_server, speech_server):
        await bot.speaks("Marge, can you get milk on the way home?", room=FAMILY)

        assert homeserver.sent == []
        assert model_server.requests == []
        assert speech_server.requests == []


# ── A voice message asked for ─────────────────────────────────────────────

POKER = ("stack", {"command": 'voice "Poker night is on tonight."'})
GERMAN_POKER = ("stack", {"command": 'voice "Heute ist Pokerabend."'})


class TestARequestForAVoiceMessage:

    async def test_is_spoken_in_the_voice_the_table_names(self, bot, homeserver, model_server,
                                                          speech_server):
        model_server.calls(POKER).answers("The voice message is above.")

        await bot.types("Send me what's on today as a voice message")

        voice, text = homeserver.sent
        assert voice["msgtype"] == "m.audio" and homeserver.uploads == [SpeechServer.AUDIO]
        assert "org.matrix.msc3245.voice" in voice
        assert voice["info"]["mimetype"] == "audio/ogg"
        # The model confirms what the command did, and the receipt shows it.
        assert text["body"] == ("The voice message is above.\n\n"
                                "✓ The voice message is in the chat.")
        assert speech_server.requests == [speech_request(
            "Poker night is on tonight.", voice_for(voices(VOICES), "en"), response_format="opus")]
        assert speech_server.keys == [f"Bearer {SPEECH_KEY}"]
        [turn] = bot.turns()
        assert turn["sent"] == ["$sent-1", "$sent-2"]

    async def test_the_voice_message_says_how_long_it_is(self, bot, homeserver, model_server,
                                                         speech_server):
        """Element X reads a voice message only with its length in the audio
        block, because ruma requires it. With an empty block, the phone
        showed "Unsupported event" in place of the voice message."""
        model_server.calls(POKER).answers("It is above.")

        await bot.types("Send me what's on today as a voice message")

        voice, _ = homeserver.sent
        assert voice["org.matrix.msc1767.audio"] == {"duration": 1200}
        assert "org.matrix.msc3245.voice" in voice
        assert voice["info"]["mimetype"] == "audio/ogg"
        assert voice["info"]["size"] == len(SpeechServer.AUDIO)

    async def test_audio_of_unknown_length_goes_without_the_audio_block(
            self, bot, homeserver, model_server, speech_server):
        """A block without its length makes the event unreadable for Element X.
        With no block, every client reads it as a voice message."""
        speech_server.AUDIO = b"not an ogg stream"
        model_server.calls(POKER).answers("It is above.")

        await bot.types("Send me what's on today as a voice message")

        voice, _ = homeserver.sent
        assert "org.matrix.msc1767.audio" not in voice
        assert "org.matrix.msc3245.voice" in voice

    async def test_a_voice_the_server_lacks_is_spoken_in_the_house_voice(
            self, bot, homeserver, model_server, speech_server, monkeypatch):
        """`stack up ai` downloads only the house voice's model: an English
        house's server has no German one, and answers 404 for it."""
        monkeypatch.setenv("LANGUAGE", "en")
        german, english = voice_for(voices(VOICES), "de"), voice_for(voices(VOICES), "en")
        speech_server.lacks = {german.model}
        model_server.calls(GERMAN_POKER).answers("Sie ist oben.")

        await bot.types("Schick mir das als Sprachnachricht, was heute ansteht")

        voice, _ = homeserver.sent
        assert voice["msgtype"] == "m.audio" and homeserver.uploads == [SpeechServer.AUDIO]
        assert speech_server.requests == [
            speech_request("Heute ist Pokerabend.", german, response_format="opus"),
            speech_request("Heute ist Pokerabend.", english, response_format="opus")]

    async def test_one_that_cannot_be_made_is_told_as_a_failure(
            self, bot, homeserver, model_server, speech_server):
        speech_server.refuses = True
        model_server.calls(POKER).answers("It is above.")

        await bot.types("Send me what's on today as a voice message")

        [text] = homeserver.sent
        assert text["body"].startswith("I could not send the voice message.")
        assert homeserver.uploads == []

    async def test_its_help_says_it_is_sent_when_someone_asks_for_one(self, bot, model_server):
        model_server.answers("Hello.")

        await bot.types("Hello")

        tools = model_server.requests[0]["tools"][0]["function"]["description"]
        assert 'voice "<text>"' in tools and "by itself" not in tools


def _voice_line(model_server) -> str:
    """The `voice` line of the `stack` tool, as the model reads it."""
    tools = model_server.requests[0]["tools"][0]["function"]["description"]
    [line] = [line for line in tools.splitlines() if line.strip().startswith("stack voice ")]
    return line


def _voice_result(model_server) -> str:
    """What the model read back from its `voice` call."""
    return model_server.requests[1]["messages"][-1]["content"]


class TestAVoiceMessageIsNotTheHouseSpeaker:
    """Asked to say something in the house, the model sent a voice message
    and told the person that the house had heard it. The line of `voice` and
    its result both say where the message goes, and name `stack aloud` when
    the bot has it."""

    async def test_its_line_names_this_chat_only_and_aloud_for_the_house(self, bot, model_server):
        """Given a bot with `aloud`, then the `voice` line says that the house
        speaker is another command."""
        model_server.answers("Hello.")

        await bot.types("Hello")

        line = _voice_line(model_server)
        assert "this chat only" in line and "house" in line and "`stack aloud`" in line

    async def test_its_result_says_the_house_did_not_hear_it_and_names_aloud(
            self, bot, homeserver, model_server):
        """After `voice` sent the message, its result says that only the chat
        has it. It also names the command that speaks in the house."""
        model_server.calls(POKER).answers("The voice message is above.")

        await bot.types("Say in the house that poker night is on tonight")

        assert homeserver.sent[0]["msgtype"] == "m.audio"
        result = _voice_result(model_server)
        assert "this chat only" in result and "Nobody in the house heard it" in result
        assert "`stack aloud`" in result

    @pytest.mark.parametrize("bot", [{"plugins": ["personality"]}, {"speech": False}],
                             indirect=True, ids=["not in its plugins", "no speaker"])
    async def test_a_bot_without_aloud_reads_no_mention_of_it(self, bot, homeserver,
                                                              model_server):
        """Given a bot that cannot speak in the house on request, then neither
        text sends the model to a command it does not have."""
        model_server.calls(POKER).answers("The voice message is above.")

        await bot.types("Send me what's on today as a voice message")

        assert homeserver.sent[0]["msgtype"] == "m.audio"
        assert "aloud" not in _voice_line(model_server)
        result = _voice_result(model_server)
        assert "this chat only" in result and "aloud" not in result


# ── The voice module: every answer heard in the house ─────────────────────

class TestInAVoiceRoomEveryAnswerIsHeardInTheHouse:
    """Homer's direct chat with `!config voice on`: every answer is spoken on
    the Mac as the model writes it (`familiar.presence.voice_mode`), a typed
    message's too. The chat still gets the text. A spoken message gets
    no voice message, because the house has heard the answer."""

    @pytest.fixture(autouse=True)
    def voice_room(self, homeserver):
        homeserver.config[DIRECT] = {"voice": "on"}

    @pytest.fixture
    def stack_api(self, bot):
        server = StackServer()
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
        yield server
        server.close()

    async def test_a_typed_message_is_answered_aloud_and_in_the_chat(
            self, bot, homeserver, model_server, stack_api):
        model_server.answers("Milk and eggs are on the shopping list.")

        await bot.types("What's on the shopping list?")
        await _eventually(lambda: stack_api.lines)

        [text] = homeserver.sent
        assert text["body"] == "🔊 Milk and eggs are on the shopping list."
        assert stack_api.lines == [
            ["ai", "say", "--no-wait", "--language", "en", "Milk and eggs are on the shopping list."]]

    async def test_the_log_names_the_language_and_the_voice_that_spoke(
            self, bot, homeserver, model_server, stack_api):
        """A log cannot say by sound which voice spoke. Thus the speaker's line
        names the language it passed and the voice that `ai say` reports."""
        from loguru import logger
        stack_api.reply = "\n  Speaking as stacky-en...\n"
        model_server.answers("Milk and eggs.")
        lines = []
        sink = logger.add(lambda message: lines.append(str(message)), level="INFO")
        try:
            await bot.types("What's on the shopping list?")
            await _eventually(lambda: any("playing after" in line for line in lines))
        finally:
            logger.remove(sink)

        [line] = [line for line in lines if "playing after" in line]
        assert "language en" in line and "voice stacky-en" in line

    async def test_a_spoken_message_gets_no_voice_message_in_the_chat(
            self, bot, homeserver, model_server, speech_server, stack_api):
        model_server.answers("Milk and eggs.")

        await bot.speaks("What's on the shopping list?")
        await _eventually(lambda: stack_api.lines)

        assert [sent["msgtype"] for sent in homeserver.sent] == ["m.text"]
        assert speech_server.requests == []
        assert stack_api.lines == [["ai", "say", "--no-wait", "--language", "en", "Milk and eggs."]]

    async def test_the_model_is_told_its_answers_are_heard_and_has_no_second_way_to_speak(
            self, bot, model_server, stack_api):
        model_server.answers("Hello.")

        await bot.types("Hello")

        request = model_server.requests[0]
        assert "## Answers in a voice room" in request["messages"][0]["content"]
        assert "This room is a voice room" in _asked(model_server)
        assert "stack ai say" not in request["tools"][0]["function"]["description"]


    async def test_the_turn_record_keeps_the_filler_choice(self, bot, model_server, stack_api):
        model_server.answers("Milk and eggs.")

        await bot.types("What's on the shopping list?")

        turn = json.loads((bot.bot.records / "turns.jsonl").read_text().splitlines()[-1])
        assert turn["filler"]["selector"] == "rules-1"
        assert turn["filler"]["derived"]["kind"] == "lookup"
        assert turn["filler"]["derived"]["wait"] == "short"  # a new room reads only its message

    @pytest.mark.parametrize("bot", [{"language": "en"}], indirect=True)
    async def test_a_room_whose_prompt_changed_waits_long(self, bot, model_server, stack_api):
        model_server.answers("One.").answers("Two.")
        await bot.types("What's on the shopping list? " + "Exactly, please. " * 800)
        bot.bot.agent.cache.prompt = Prompt(tools=bot.bot.agent.cache.prompt.tools, system=bot.bot.agent.cache.prompt.system + "\nNew.")

        await bot.types("And what about tomorrow?")

        turn = json.loads((bot.bot.records / "turns.jsonl").read_text().splitlines()[-1])
        assert turn["filler"]["derived"]["wait"] == "long"
        assert turn["filler"]["phrases"][0] == "en/opener"

    @pytest.mark.parametrize("bot", [{"language": "en"}], indirect=True)
    async def test_a_short_german_thank_you_is_answered_in_english_in_an_english_house(
            self, bot, homeserver, model_server, stack_api):
        """ "danke!" is too short to change the household's language. The
        reply is English, and the English voice says it."""
        await bot.types("Stacky, danke!")
        await _eventually(lambda: stack_api.lines)

        assert homeserver.sent[-1]["body"] == "🔊 You're welcome."
        assert stack_api.lines == [["ai", "say", "--no-wait", "--language", "en",
                                    "You're welcome."]]

    @pytest.mark.parametrize("bot", [{"language": "en"}], indirect=True)
    async def test_a_thank_you_alone_is_answered_at_once_without_the_model(
            self, bot, homeserver, model_server, stack_api):
        await bot.types("Thank you!")
        await _eventually(lambda: stack_api.lines)

        [text] = homeserver.sent
        assert model_server.requests == []
        assert text["body"] == "🔊 You're welcome."
        assert stack_api.lines == [["ai", "say", "--no-wait", "--language", "en",
                                    "You're welcome."]]
        [path] = bot.bot.agent.conversations.folder.glob("*.jsonl")
        said = [e["message"] for e in map(json.loads, path.read_text().splitlines())
                if e.get("type") == "message" and e["message"]["role"] == "assistant"]
        assert said[-1]["content"] == [{"type": "text", "text": "You're welcome."}]

    @pytest.mark.parametrize("bot", [{"language": "en"}], indirect=True)
    async def test_a_thank_you_with_more_in_it_goes_to_the_model_which_knows_it_was_said(
            self, bot, homeserver, model_server, stack_api):
        """Its courtesy is the first sentence the runtime tells, in the chat
        and in the house. This keeps the note to the model true."""
        model_server.answers("Tomorrow is brunch.")

        await bot.types("Thanks, and what about tomorrow?")
        await _eventually(lambda: len(stack_api.lines) >= 2)

        assert "They already heard this from the runtime: You're welcome." in _asked(model_server)
        assert homeserver.sent[-1]["body"] == "🔊 You're welcome.\n\nTomorrow is brunch."
        assert [line[-1] for line in stack_api.lines] == ["You're welcome.", "Tomorrow is brunch."]


class TestTheRoomsConfigMakesAVoiceRoom:
    """`!config voice on|off` in a room, as famstack's handler takes it.

    The handler takes it before the agent. Thus no command runs, and the
    model is not asked."""

    @pytest.fixture
    def stack_api(self, bot):
        server = StackServer()
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
        yield server
        server.close()

    async def test_config_voice_on_and_off_is_acknowledged_and_runs_nothing(
            self, bot, homeserver, model_server, stack_api):
        await bot.types("!config voice on", room=FAMILY)
        on = homeserver.config.get(FAMILY)
        await bot.types("!config voice off", room=FAMILY)

        assert on == {"voice": "on"} and homeserver.config[FAMILY] == {"voice": "off"}
        acknowledged = [m["body"] for m in homeserver.sent]  # worded in the stack's language
        assert len(acknowledged) == 2
        assert acknowledged[0].startswith("✅ **voice**") and "**on**" in acknowledged[0]
        assert acknowledged[1].startswith("✅ **voice**") and "**off**" in acknowledged[1]
        assert stack_api.lines == [] and model_server.requests == []
        assert bot.turns() == []

    async def test_config_alone_lists_the_voice_option_with_its_two_values(
            self, bot, homeserver, model_server, stack_api):
        await bot.types("!config", room=FAMILY)

        [shown] = homeserver.sent
        assert "**voice**: off" in shown["body"]
        assert "off: answer when addressed" in shown["body"]
        assert "on: a voice room" in shown["body"]
        assert "**process**" not in shown["body"]  # a filing bot's option, not the agent's
        assert stack_api.lines == [] and model_server.requests == []

    async def test_then_a_message_that_names_nobody_is_answered_aloud(
            self, bot, homeserver, model_server, stack_api):
        """Marge and Homer's family room, set to voice on: Marge asks without
        the name, Stacky answers in the room and the house hears it."""
        model_server.answers("Milk and eggs.")
        await bot.types("!config voice on", room=FAMILY)

        await bot.types("What's on the shopping list?", room=FAMILY, sender=MARGE)
        await _eventually(lambda: stack_api.lines)

        assert homeserver.sent[-1]["body"] == "🔊 Milk and eggs."
        assert stack_api.lines[-1] == ["ai", "say", "--no-wait", "--language", "en",
                                       "Milk and eggs."]
        assert bot.turns()[-1]["voice_room"] is True

    async def test_a_voice_message_there_is_answered_aloud_too(
            self, bot, homeserver, model_server, speech_server, stack_api):
        model_server.answers("Milk and eggs.")
        homeserver.config[FAMILY] = {"voice": "on"}

        await bot.speaks("What's on the shopping list?", room=FAMILY)
        await _eventually(lambda: stack_api.lines)

        assert homeserver.sent[-1]["body"].endswith("🔊 Milk and eggs.")
        assert speech_server.requests == []  # the house heard it: no voice message

    async def test_without_it_a_message_that_names_nobody_is_not_answered(
            self, bot, homeserver, model_server, stack_api):
        await bot.types("What's on the shopping list?", room=FAMILY, sender=MARGE)

        assert homeserver.sent == [] and model_server.requests == [] and bot.turns() == []

    async def test_a_message_from_outside_the_family_is_not_taken_for_the_voice_room(
            self, bot, homeserver, model_server, stack_api):
        """A voice room is the family's: a message from an account on another
        server goes through activation as in any room. Unnamed it is not
        answered. Named, it is answered and not spoken."""
        model_server.answers("Milk and eggs.")
        homeserver.config[FAMILY] = {"voice": "on"}
        bot.bot.client.rooms[FAMILY].add_member(MOE, "moe", None)

        await bot.types("What's on the shopping list?", room=FAMILY, sender=MOE)
        unnamed = list(homeserver.sent)
        await bot.types("Stacky, what's on the shopping list?", room=FAMILY, sender=MOE)

        assert unnamed == []
        assert homeserver.sent[-1]["body"] == "Milk and eggs."
        assert stack_api.lines == []
        assert bot.turns()[-1]["voice_room"] is False


async def test_without_voice_mode_a_thank_you_goes_to_the_model(bot, homeserver,
                                                                      model_server):
    model_server.answers("Sure!")

    await bot.types("Thank you!")

    assert len(model_server.requests) == 1
    assert homeserver.sent[0]["body"] == "Sure!"


# ── What a change did, told by the runtime ────────────────────────────────

def _list_store(argv: list[str]) -> str:
    """The core API for list adds: a list named `shopping` does not
    exist, `groceries` does, and the store is down for `--down`."""
    if argv[:3] == ["memory", "list", "add"]:
        if "Batteries" in argv:
            return "  ✗  core's card door does not answer\nstack-exit: 1\n"
        if argv[3] == "shopping":
            return "  ✗  no list has had 'shopping' before\nstack-exit: 1\n"
        return f"added {argv[4]} to Groceries (by homer)\n"
    return "ok\n"


@pytest.mark.parametrize("voice", ["off", "on"], ids=["voice off", "voice on"])
@pytest.mark.parametrize("bot", [{"language": "en"}], indirect=True)
class TestTheRuntimeTellsAFailureAndTheModelConfirmsTheRest:
    """The bot is loaded as the bot runner loads it. The chat hears a failure
    from the runtime, never from the model. In a voice room the house hears it too. A change
    that worked is the model's to confirm."""

    @pytest.fixture(autouse=True)
    def room(self, homeserver, voice):
        homeserver.config[DIRECT] = {"voice": voice}

    @pytest.fixture
    def stack_api(self, bot):
        server = StackServer(reply=_list_store)
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
        yield server
        server.close()

    def _spoken(self, stack_api) -> list[str]:
        return [line[-1] for line in stack_api.lines if line[:2] == ["ai", "say"]]

    async def test_a_change_that_worked_is_confirmed_by_the_model_once(
            self, bot, homeserver, model_server, stack_api, voice):
        model_server.calls(("change_list", {"action": "add", "list": "groceries", "items": ["Donuts"]})) \
            .answers("Donuts are on it now.")

        await bot.types("Put donuts on the shopping list.")
        await asyncio.sleep(0.2)

        assert homeserver.sent[-1]["body"].removeprefix("🔊 ") == (
            "Donuts are on it now.\n\n✓ Donuts is on the groceries list.")
        assert not [t for t in self._spoken(stack_api) if "groceries list" in t]
        if voice == "on":
            assert self._spoken(stack_api)[-1] == "Donuts are on it now."

    async def test_a_change_that_failed_is_the_answer(self, bot, homeserver, model_server,
                                                       stack_api, voice):
        model_server.calls(("change_list", {"action": "add", "list": "groceries", "items": ["Batteries"]})) \
            .answers("No problem, batteries are on it.")

        await bot.types("Put batteries on the shopping list.")
        await asyncio.sleep(0.2)

        assert homeserver.sent[-1]["body"].removeprefix("🔊 ") == (
            "I could not put Batteries on the groceries list.\n"
            "✗  core's card door does not answer")
        assert not [s for s in homeserver.sent if "are on it" in s["body"]]
        assert not [t for t in self._spoken(stack_api) if "are on it" in t]
        if voice == "on":
            assert self._spoken(stack_api)[-1] == \
                "I could not put Batteries on the groceries list."

    async def test_a_wrong_list_name_repaired_leaves_only_the_models_answer(
            self, bot, homeserver, model_server, stack_api):
        model_server.calls(("change_list", {"action": "add", "list": "shopping", "items": ["Donuts"]})) \
            .calls(("change_list", {"action": "add", "list": "groceries", "items": ["Donuts"]})) \
            .answers("Donuts are on it now.")

        await bot.types("Put donuts on the shopping list.")
        await asyncio.sleep(0.2)

        assert homeserver.sent[-1]["body"].removeprefix("🔊 ") == (
            "Donuts are on it now.\n\n✓ Donuts is on the groceries list.")
        assert not [t for t in self._spoken(stack_api) if "could not" in t]


# ── The status line ───────────────────────────────────────────────────────

@pytest.mark.parametrize("bot", [{"language": "en", "plugins": ["status-line"]}], indirect=True)
async def test_the_status_line_reads_a_call_written_as_fields_as_the_line_it_runs(
        bot, homeserver, model_server):
    """It read every field as "name value": the room saw "Suche nach „words
    moe type email“…" while the agent searched for "moe"."""
    stack_api = StackServer(reply="email-3f9a2c  email  2026-10-27  Invoice\n")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", stack_api.port
    search = ("stack memory find", {"words": "moe", "type": "email"})
    model_server.calls(search).calls(search).calls(search).answers("An invoice from Moe.")
    try:
        await bot.types("Did mail come from Moe?")
    finally:
        stack_api.close()

    notice = next(sent for sent in homeserver.sent if sent["msgtype"] == "m.notice")
    assert notice["body"] == "Looking for “moe”…"


def test_what_was_heard_is_quoted_line_by_line_above_the_answer():
    assert quoted("Stacky, Milch\nund Eier", "Erledigt.") == "> Stacky, Milch\n> und Eier\n\nErledigt."
    assert quoted("", "Erledigt.") == "Erledigt."
