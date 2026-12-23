"""The Matrix bot as the agent's adapter: what it fetches, what memory cannot give, the greeting.

A photo is downloaded, decoded and maybe shown to the vision probe. The
message a thread hangs off is read from the homeserver. The bot fetches
them only once the agent answers the message (`Channel.resolve`,
`familiar.kernel.ports`), because both cost time and can fail. Homer can
post a holiday photo in the family room that is not for the bot. That
photo is never touched, and its failed download says nothing in the room.
"""

from __future__ import annotations

import asyncio
import io

import pytest
from .matrix_bot import AGENT, DIRECT, FAMILY, HOMER, MARGE
from nio import Event
from PIL import Image
from .test_agent_own_runtime import StackServer

from .paths import FAMILIAR  # noqa: F401



def _png() -> bytes:
    """A small white PNG, as the media repository would send it."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(out, format="PNG")
    return out.getvalue()


PNG = _png()


def _photo(room: str, ts: int) -> Event:
    return Event.parse_event({
        "type": "m.room.message", "sender": HOMER, "event_id": f"$photo-{ts}",
        "origin_server_ts": ts, "room_id": room,
        "content": {"msgtype": "m.image", "body": "IMG_1234.jpg", "filename": "IMG_1234.jpg",
                    "url": "mxc://home.test/photo", "info": {"mimetype": "image/png"}}})


def _in_thread(room: str, ts: int, text: str, root: str) -> Event:
    return Event.parse_event({
        "type": "m.room.message", "sender": HOMER, "event_id": f"$typed-{ts}",
        "origin_server_ts": ts, "room_id": room,
        "content": {"msgtype": "m.text", "body": text,
                    "m.relates_to": {"rel_type": "m.thread", "event_id": root}}})


class TestAPhotoIsFetchedOnlyForTheBot:

    async def test_a_photo_nobody_sent_to_the_bot_is_not_downloaded(self, bot, homeserver):
        homeserver.media["photo"] = PNG
        bot.sees_images()

        # Homer posts a holiday photo in the family room (Homer and Marge).
        # It names nobody and replies to nothing.
        await bot.bot._dispatch(FAMILY, _photo(FAMILY, 1_760_000_000_000))

        assert homeserver.downloads == []

    async def test_a_failed_download_of_someone_elses_photo_says_nothing(self, bot, homeserver):
        homeserver.media["photo"] = None  # the media repository fails
        bot.sees_images()

        await bot.bot._dispatch(FAMILY, _photo(FAMILY, 1_760_000_001_000))

        assert homeserver.sent == []

    async def test_a_photo_sent_to_the_bot_is_downloaded_and_shown_to_the_model(
            self, bot, homeserver, model_server):
        homeserver.media["photo"] = PNG
        bot.sees_images()
        model_server.answers("A white square.")

        await bot.bot._dispatch(DIRECT, _photo(DIRECT, 1_760_000_002_000))

        assert homeserver.downloads == ["mxc://home.test/photo"]
        content = model_server.requests[-1]["messages"][-1]["content"]
        assert content[0]["type"] == "image_url"
        assert homeserver.sent[-1]["body"] == "A white square."


class TestAThreadsRootIsReadOnlyForTheBot:

    @staticmethod
    def _root(homeserver, sender: str, body: str = "Who takes the car on Friday?") -> None:
        homeserver.events["$root"] = {
            "type": "m.room.message", "sender": sender, "event_id": "$root",
            "origin_server_ts": 1_760_000_000_000, "content": {"msgtype": "m.text", "body": body}}

    async def test_a_thread_message_not_for_the_bot_reads_only_who_started_the_thread(
            self, bot, homeserver):
        """Activation asks once whether the thread hangs off the bot's message.
        Nothing more is read for a thread the bot is not part of."""
        self._root(homeserver, MARGE)

        await bot.bot._dispatch(FAMILY, _in_thread(FAMILY, 1_760_000_003_000, "I can.", "$root"))

        assert homeserver.read == ["$root"]
        assert homeserver.sent == []

    async def test_the_first_message_in_the_bots_thread_brings_its_root(
            self, bot, homeserver, model_server):
        self._root(homeserver, HOMER)
        model_server.answers("Marge has it on Friday.")

        await bot.bot._dispatch(DIRECT, _in_thread(DIRECT, 1_760_000_004_000, "who has the car?",
                                                   "$root"))

        said = [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "user"]
        assert said[0] == "Homer: Who takes the car on Friday?"
        assert homeserver.read.count("$root") >= 1

    async def test_an_unreadable_root_still_answers_in_a_direct_chat(
            self, bot, homeserver, model_server):
        homeserver.events["$root"] = None  # the homeserver fails
        model_server.answers("Answered anyway.")

        await bot.bot._dispatch(DIRECT, _in_thread(DIRECT, 1_760_000_030_000, "hello", "$root"))

        assert homeserver.sent[-1]["body"] == "Answered anyway."

    async def test_a_root_without_words_is_left_out(self, bot, homeserver, model_server):
        self._root(homeserver, HOMER, body="   ")
        model_server.answers("Answered without empty root.")

        await bot.bot._dispatch(DIRECT, _in_thread(DIRECT, 1_760_000_031_000, "hello", "$root"))

        assert homeserver.sent[-1]["body"] == "Answered without empty root."
        said = [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "user"]
        assert not any(text.startswith("Homer:  ") for text in said)

    async def test_an_unknown_root_in_a_group_thread_reads_as_not_the_bots(self, bot, homeserver):
        await bot.bot._dispatch(FAMILY, _in_thread(FAMILY, 1_760_000_032_000, "hello", "$missing"))

        assert homeserver.read == ["$missing"]
        assert homeserver.sent == []


# ── What memory cannot give ───────────────────────────────────────────────

async def test_list_titles_that_cannot_be_read_leave_the_message_answered(
        bot, homeserver, model_server, vault):
    """The context source promises `{}` for the list titles while memory is
    unreadable (`ContextSource.list_titles`). The message is answered."""
    unreadable = vault / "family" / "lists" / "groceries.md"
    unreadable.parent.mkdir(parents=True)
    unreadable.write_text("---\ntitle: Groceries\n---\n")
    unreadable.chmod(0)
    model_server.answers("Hello Homer.")

    try:
        await bot.types("hello")
    finally:
        unreadable.chmod(0o644)

    assert homeserver.sent[-1]["body"] == "Hello Homer."


async def test_a_brief_that_cannot_be_read_leaves_the_message_answered(
        bot, homeserver, model_server, vault):
    about = vault / "homer" / "about.md"
    about.parent.mkdir()
    about.write_text("Homer works at the plant.\n")
    about.chmod(0)
    model_server.answers("Still answered.")

    try:
        await bot.types("hello")
    finally:
        about.chmod(0o644)

    assert homeserver.sent[-1]["body"] == "Still answered."


async def test_the_shared_context_comes_from_memorys_cards_api(bot, cards):
    cards.people = [{"id": "person-homer", "title": "Homer Simpson", "path": "family/homer.md"}]

    assert await bot.bot.agent.cache.context.shared_context() == ["- person-homer: Homer Simpson"]


# ── The greeting ──────────────────────────────────────────────────────────

async def test_the_greeting_leaves_no_typing_indicator_behind(bot, homeserver, model_server):
    """The greeting runs outside the bot runner's handler, which clears the
    typing indicator after a message. The greeting clears it itself."""
    model_server.answers("Hello, family! I keep your lists here.")

    await bot.bot.on_room_joined(FAMILY)

    assert homeserver.sent[-1]["body"] == "Hello, family! I keep your lists here."
    assert homeserver.typing[-1] == (FAMILY, False)


# ── Own messages, photo fallbacks, thread errors ──────────────────────────

class TestBotIgnoresItsOwnEvents:

    async def test_bot_ignores_its_own_text_and_image_messages(self, bot, homeserver):
        own_text = Event.parse_event({
            "type": "m.room.message", "sender": AGENT, "event_id": "$own-1",
            "origin_server_ts": 1_760_000_010_000, "room_id": DIRECT,
            "content": {"msgtype": "m.text", "body": "Hello from myself"},
        })
        own_photo = Event.parse_event({
            "type": "m.room.message", "sender": AGENT, "event_id": "$own-2",
            "origin_server_ts": 1_760_000_011_000, "room_id": DIRECT,
            "content": {"msgtype": "m.image", "body": "img.png", "filename": "img.png",
                        "url": "mxc://home.test/own", "info": {"mimetype": "image/png"}},
        })

        await bot.bot._dispatch(DIRECT, own_text)
        await bot.bot._dispatch(DIRECT, own_photo)

        assert homeserver.sent == []


class TestPhotoFallbacksWhenModelCannotSeeIt:

    async def test_model_without_vision_receives_unseen_note(self, bot, homeserver, model_server):
        bot.sees_images(False)
        model_server.answers("What is on the photo?")

        await bot.bot._dispatch(DIRECT, _photo(DIRECT, 1_760_000_020_000))

        user_text = model_server.requests[-1]["messages"][-1]["content"]
        assert "cannot see images" in user_text
        assert homeserver.downloads == []
        assert homeserver.sent[-1]["body"] == "What is on the photo?"

    async def test_missing_media_download_receives_missing_note(self, bot, homeserver,
                                                                model_server):
        bot.sees_images()  # the media repository has no such file
        model_server.answers("I could not open that photo.")

        await bot.bot._dispatch(DIRECT, _photo(DIRECT, 1_760_000_021_000))

        user_text = model_server.requests[-1]["messages"][-1]["content"]
        assert "could not be downloaded" in user_text

    async def test_unreadable_photo_bytes_receives_unreadable_note(self, bot, homeserver,
                                                                   model_server):
        homeserver.media["photo"] = b"not a valid image"
        bot.sees_images()
        model_server.answers("I cannot open that format.")

        await bot.bot._dispatch(DIRECT, _photo(DIRECT, 1_760_000_022_000))

        user_text = model_server.requests[-1]["messages"][-1]["content"]
        assert "cannot open" in user_text


# ── Memory, speaker, voice messages, status notices, background start ─────

async def test_speaker_nonzero_exit_raises_and_still_delivers_chat_answer(
        bot, homeserver, model_server):
    stack_api = StackServer(reply="no audio device\nstack-exit: 1\n")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", stack_api.port
    homeserver.config[FAMILY] = {"voice": "on"}
    model_server.answers("Milk and eggs.")

    await bot.types("What is on the list?", room=FAMILY)
    await asyncio.sleep(0.05)

    assert homeserver.sent[-1]["body"].endswith("Milk and eggs.")


async def test_voice_command_handles_empty_text_and_empty_audio(
        bot, homeserver, model_server, speech_server):
    model_server.calls(("stack", {"command": 'voice "🎉"'})).answers("Nothing to say.")
    await bot.types("send empty voice")
    assert "nothing to say" in model_server.requests[1]["messages"][-1]["content"]

    speech_server.empty = True
    model_server.calls(("stack", {"command": 'voice "Hello Homer"'})).answers("Speech failed.")
    await bot.types("say hello as voice")
    assert "sent no audio" in model_server.requests[-1]["messages"][-1]["content"]


@pytest.mark.parametrize("bot", [{"plugins": ["status-line"]}], indirect=True)
async def test_status_notice_posts_in_thread_and_edits_on_next_step(
        bot, homeserver, model_server):
    stack_api = StackServer(reply="Groceries: 1 open\n- [ ] Milk\n")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", stack_api.port
    # Status line appears from the 3rd tool round and edits in place on the 4th.
    model_server.calls(("stack", {"command": "memory list show groceries"})) \
        .calls(("stack", {"command": "memory find milk"})) \
        .calls(("stack", {"command": "memory find eggs"})) \
        .calls(("stack", {"command": "memory find butter"})) \
        .answers("Milk is on the list.")

    await bot.bot._dispatch(DIRECT, _in_thread(DIRECT, 1_760_000_040_000, "check milk", "$troot"))

    notices = [m for m in homeserver.sent if m.get("msgtype") == "m.notice"]
    assert len(notices) == 2
    assert notices[0]["m.relates_to"] == {"rel_type": "m.thread", "event_id": "$troot"}
    assert notices[1]["m.relates_to"]["rel_type"] == "m.replace"


async def test_the_agent_starts_while_the_bot_still_logs_in(bot, model_server):
    """`start` calibrates the prompt in the background. The homeserver here
    refuses the login, as before the bot's account exists. The agent is
    calibrated all the same."""
    logging_in = asyncio.create_task(bot.bot.start())
    try:
        for _ in range(200):
            if bot.bot.agent.cache.calibration_key:
                break
            await asyncio.sleep(0.01)
    finally:
        logging_in.cancel()
        bot.bot._calibration.cancel()

    assert bot.bot.agent.cache.calibration_key
    assert model_server.requests, "the calibration probed the model"
