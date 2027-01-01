"""Stacky answers in the household's language, unless a message is long and clearly in another one.

The context of a message tells the model which language to answer in. The
lines that the runtime writes itself (the receipt, "nothing was changed",
"this takes a bit longer") come in the same language.

The bot runs as the bot runner loads it, and the model is scripted. The
`bot` fixture is a German household when a test names no `language`.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from nio import Event

from stacklets.agent.familiar.kernel import LANGUAGES

from .matrix_bot import DIRECT, FAMILY, HOMER
from .test_agent_own_runtime import StackServer

OAT_MILK = "Could you put oat milk and two cucumbers on the shopping list, please?"
HAFERMILCH = "Kannst du bitte Hafermilch und zwei Gurken auf die Einkaufsliste setzen?"
TICK_PIZZA = ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza"]})
ENGLISH_HOUSEHOLD = pytest.mark.parametrize("bot", [{"language": "en"}], indirect=True)
NO_LANGUAGE_SET = pytest.mark.parametrize("bot", [{"language": ""}], indirect=True)


@pytest.fixture
def host(bot):
    """The host API behind the bot. A test may set `held` to keep commands waiting."""
    held = threading.Event()
    held.set()

    def reply(argv: list[str]) -> str:
        held.wait(10)
        return "ok\n"

    server = StackServer(reply)
    server.held = held
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    held.set()
    server.close()


def _told_the_model(model_server) -> str:
    """The last message as the model read it, with its context."""
    return next(m["content"] for m in reversed(model_server.requests[0]["messages"])
                if m["role"] == "user")


async def _nothing_changed(bot, homeserver, model_server, message: str) -> str:
    """What the room reads when the model claims a change twice and makes none."""
    model_server.verdict = "report"
    model_server.answers("Done, it is on the list.").answers("Done, it is on the list.")
    await bot.types(message)
    return homeserver.sent[-1]["body"]


async def _sends_a_photo(bot, caption: str = "img.png") -> None:
    """Homer sends a photo. A caption that is the file's name is no caption."""
    await bot.bot._dispatch(DIRECT, Event.parse_event({
        "type": "m.room.message", "sender": HOMER, "event_id": "$photo-1",
        "origin_server_ts": 1_760_000_000_000, "room_id": DIRECT,
        "content": {"msgtype": "m.image", "body": caption, "filename": "img.png",
                    "url": "mxc://home.test/photo", "info": {"mimetype": "image/png"}}}))


# ── A German household ────────────────────────────────────────────────────

@pytest.mark.parametrize("message", [
    "Pizza gekauft.",
    "ok thx",
    "Put milk on the list.",
    # Long, but only one word ("to") speaks for English.
    "Pizza, Cola, Chips, Salzstangen, Oliven, Käse, Trauben, Kaffee to go",
])
async def test_a_short_or_unclear_message_is_answered_in_german(
        bot, host, homeserver, model_server, message):
    said = await _nothing_changed(bot, homeserver, model_server, message)

    assert "Answer in German" in _told_the_model(model_server)
    assert "English" not in _told_the_model(model_server)
    assert said == LANGUAGES.text("unmade", "de")


async def test_the_receipt_of_a_short_message_is_german(bot, host, homeserver, model_server):
    model_server.calls(TICK_PIZZA).answers("Pizza ist abgehakt.")

    await bot.types("Pizza gekauft.")

    assert homeserver.sent[-1]["body"].endswith("✓ Pizza ist abgehakt.")


async def test_the_line_of_a_slow_turn_is_german(bot, host, homeserver, model_server):
    host.held.clear()
    bot.bot.agent.promotion.after = 0.1
    model_server.calls(("stack", {"command": "memory find milk"})).answers("Ja.")

    await asyncio.wait_for(bot.types("Is the milk done?"), 10)

    assert LANGUAGES.text("background", "de") in [sent.get("body") for sent in homeserver.sent]
    host.held.set()
    await asyncio.wait_for(bot.finishes(), 10)


@pytest.mark.parametrize("message", [OAT_MILK, "Tell Lisa that I borrowed her bike"])
async def test_a_long_english_message_is_answered_in_english(
        bot, host, homeserver, model_server, message):
    said = await _nothing_changed(bot, homeserver, model_server, message)

    assert "Answer in English." in _told_the_model(model_server)
    assert said == LANGUAGES.text("unmade", "en")


async def test_a_photo_without_words_is_answered_in_german(bot, homeserver, model_server):
    """The channel's note about the photo is English. Nobody in the room wrote it."""
    bot.sees_images(False)
    model_server.answers("Was ist auf dem Foto?")

    await _sends_a_photo(bot)

    assert "cannot see images" in _told_the_model(model_server)
    assert "Answer in German" in _told_the_model(model_server)


async def test_a_voice_message_is_labelled_in_german(bot, homeserver, model_server):
    model_server.calls(("stack", {"command": 'voice "Heute ist Pokerabend."'})).answers("Ist oben.")

    await bot.types("Sprachnachricht bitte")

    assert homeserver.sent[0]["msgtype"] == "m.audio"
    assert homeserver.sent[0]["body"] == "Sprachnachricht"


async def test_a_short_thank_you_in_a_voice_room_is_answered_in_german(
        bot, host, homeserver, model_server):
    """In a voice room the runtime answers a thank-you itself, without the model."""
    homeserver.config[DIRECT] = {"voice": "on"}

    await bot.types("ok thx")

    assert homeserver.sent[-1]["body"] == "🔊 Gern geschehen."
    assert model_server.requests == []


async def test_the_runtimes_line_in_a_greeting_is_german(bot, host, homeserver, model_server):
    """A greeting answers no message. Therefore only the household's language can decide."""
    for _ in range(40):  # more rounds of calls than a turn may have
        model_server.calls(("stack", {"command": "memory find camping"}))

    await bot.bot.on_room_joined(FAMILY)

    assert homeserver.sent[-1]["body"].startswith(LANGUAGES.text("cap", "de"))


# ── Other households ──────────────────────────────────────────────────────

@ENGLISH_HOUSEHOLD
async def test_a_guests_long_german_message_is_answered_in_german(
        bot, host, homeserver, model_server):
    said = await _nothing_changed(bot, homeserver, model_server, HAFERMILCH)

    assert "Answer in German." in _told_the_model(model_server)
    assert said == LANGUAGES.text("unmade", "de")


# A message full of names carries few common words, and the household-language
# rule leaves out one word at a time. Each common word must count.
KIDS_TIDY = ("Stacky, sag Bart und Lisa in einer halben Stunde Bescheid, dass sie ihre "
             "Zimmer aufräumen sollen.")
BIKE = "Stacky, please tell Bart and Lisa that Oma Jutta comes to dinner tonight."


@ENGLISH_HOUSEHOLD
async def test_a_long_german_message_with_names_is_answered_in_german(
        bot, host, homeserver, model_server):
    said = await _nothing_changed(bot, homeserver, model_server, KIDS_TIDY)

    assert "Answer in German." in _told_the_model(model_server)
    assert said == LANGUAGES.text("unmade", "de")


async def test_a_long_english_message_with_german_names_is_answered_in_english(
        bot, host, homeserver, model_server):
    said = await _nothing_changed(bot, homeserver, model_server, BIKE)

    assert "Answer in English." in _told_the_model(model_server)
    assert said == LANGUAGES.text("unmade", "en")


@ENGLISH_HOUSEHOLD
async def test_a_guests_german_caption_does_not_make_the_family_german(bot, model_server):
    """The channel adds an English note to a photo that the model cannot see."""
    bot.sees_images(False)
    model_server.answers("Was ist darauf zu sehen?")

    await _sends_a_photo(bot, "Kannst du mir bitte sagen, was das für eine Pflanze ist?")

    assert "This message is written in German. Answer in German." in _told_the_model(model_server)
    assert "The family speaks German" not in _told_the_model(model_server)


@NO_LANGUAGE_SET
@pytest.mark.parametrize(("message", "told"), [
    ("Is the milk done?", "This message is written in English. Answer in English."),
    ("ok thx", "Answer in the language this message is written in."),
])
async def test_without_a_language_setting_the_message_alone_decides(
        bot, model_server, message, told):
    model_server.answers("Ok.")

    await bot.types(message)

    assert told in _told_the_model(model_server)
