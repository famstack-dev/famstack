"""The language the archivist files in, set per room.

The archivist writes titles, summaries and facts in the household
language (`[core] language`). A room can choose another one, or keep the
language of the source, with `!config language`:

  default             the household language (also: unset)
  de, en, es, ...     always this language
  source              the language the content is written in

The setting lives in the bot's room account data like every other room
option, so it is read through the same `!config` surface and survives
restarts. These tests drive the archivist from the chat side, as the bot
runner delivers messages: a member sets the option, then files something
in that room. The filing reads the language from the message's context,
so a message reads the room's config once, for routing and filing alike.
"""

from __future__ import annotations

import re

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "lib"))

from nio import RoomMessage  # noqa: E402

from stacklets.docs.bot.archivist import ArchivistBot  # noqa: E402
from test_microbot import _FakeHttp  # noqa: E402

ROOM = "!r:server"
DOCUMENTS = "!documents:server"
HOMER = "@homer:server"
BOT = "@archivist-bot:server"


@pytest.fixture
def bot(tmp_path, monkeypatch):
    """An archivist in a German household, with its room config stored in
    memory and its pipelines replaced by recorders."""
    monkeypatch.setenv("LANGUAGE", "de")
    calls: dict[str, list[dict]] = {"capture": [], "document": []}

    class _Capture:
        async def capture_binary(self, **kwargs):
            calls["capture"].append(kwargs)
            return SimpleNamespace(status="captured")

        async def capture_url(self, **kwargs):
            calls["capture"].append(kwargs)
            return SimpleNamespace(status="captured")

    class _Documents:
        async def process(self, **kwargs):
            calls["document"].append(kwargs)
            return SimpleNamespace(status="upload_failed", display_name="x", doc_id=None)

    bot = ArchivistBot(
        homeserver="http://homeserver", user_id=BOT,
        password="x", session_dir=tmp_path,
        services=SimpleNamespace(capture=_Capture(), pipeline=_Documents()),
    )

    async def _typing(*_a, **_kw):
        return SimpleNamespace()

    # Homer's notes room (Homer and the bot) and the documents room, both
    # greeted already, so the first message gets no welcome.
    bot._client = SimpleNamespace(access_token="tok", room_typing=_typing, rooms={
        ROOM: SimpleNamespace(room_id=ROOM, canonical_alias="#homer-notes:server",
                              name="Homer notes", users={HOMER: 0, BOT: 0}),
        DOCUMENTS: SimpleNamespace(room_id=DOCUMENTS, canonical_alias="#documents:server",
                                   name="Documents", users={HOMER: 0, BOT: 0}),
    })
    bot._rooms._welcomed_rooms.update({ROOM, DOCUMENTS})
    bot._http = _FakeHttp()
    bot.sent = []

    async def _send(room_id, text, reply_to=None, **kw):
        bot.sent.append(text)

    async def _nothing(*_a, **_kw):
        return None

    async def _download(_mxc):
        return b"%PDF-1.4"

    bot._send = _send
    bot._download_media = _download
    bot._react = _nothing
    bot._answer = _nothing
    bot._rooms.topic_binding = _nothing
    bot._captures.reply = _nothing
    bot.calls = calls
    bot.register_callbacks(bot._client)
    return bot


async def _say(bot, body: str) -> bool:
    room = SimpleNamespace(room_id=ROOM)
    event = SimpleNamespace(body=body, event_id="$cfg", source={"content": {}})
    return await bot._maybe_handle_config_command(room, event)


def _message(content: dict, event_id: str):
    """A message from Homer, parsed as nio parses one off the timeline."""
    return RoomMessage.parse_event({
        "type": "m.room.message", "event_id": event_id, "sender": HOMER,
        "origin_server_ts": 1700000000000, "content": content,
    })


async def _paste_image(bot) -> dict:
    """Homer drops a photo into his notes room; the capture it becomes."""
    await bot._dispatch(ROOM, _message({
        "msgtype": "m.image", "body": "image.png", "url": "mxc://server/img",
        "info": {"mimetype": "image/png"},
    }, "$img"))
    return bot.calls["capture"][-1]


async def _paste_link(bot) -> dict:
    """Homer pastes a link into his notes room; the capture it becomes."""
    await bot._dispatch(ROOM, _message(
        {"msgtype": "m.text", "body": "https://duff.example/recall"}, "$link"))
    return bot.calls["capture"][-1]


async def _upload_document(bot) -> dict:
    """Homer uploads a PDF to the documents room; the filing it becomes."""
    await bot._dispatch(DOCUMENTS, _message({
        "msgtype": "m.file", "body": "factura.pdf", "url": "mxc://server/pdf",
        "info": {"mimetype": "application/pdf"},
    }, "$pdf"))
    return bot.calls["document"][-1]


class TestSettingTheLanguage:

    @pytest.mark.asyncio
    async def test_a_room_can_choose_a_language(self, bot):
        assert await _say(bot, "!config language en")
        assert (await bot.get_room_config(ROOM))["language"] == "en"
        assert "Englisch" in bot.sent[-1], "the household speaks German, so the answer does"

    @pytest.mark.asyncio
    async def test_the_overview_names_the_household_language(self, bot):
        """`!config` is the help. It says what "default" means here, in
        the household's language."""
        await _say(bot, "!config")
        overview = bot.sent[-1]
        assert "**language**: default" in overview
        assert re.search(r"default: .*\(Deutsch\)", overview)
        assert "source:" in overview and "en: Englisch" in overview

    @pytest.mark.asyncio
    async def test_the_overview_lists_entries_with_both_values(self, bot):
        """`!config` lists the topic room option `entries`, `single` first
        because it is the default, each value with its meaning."""
        await _say(bot, "!config")
        overview = bot.sent[-1]
        assert "**entries**: single" in overview
        assert "▸ single:" in overview and "· grouped:" in overview

    @pytest.mark.asyncio
    async def test_an_unknown_language_changes_nothing(self, bot):
        await _say(bot, "!config language klingon")
        assert "language" not in await bot.get_room_config(ROOM)
        assert "**language**" in bot.sent[-1], "the overview lists the valid values"


class TestFilingFollowsTheRoom:

    @pytest.mark.asyncio
    async def test_without_a_setting_the_household_language_applies(self, bot):
        assert (await _paste_image(bot))["write_in"] is None

    @pytest.mark.asyncio
    async def test_a_capture_is_written_in_the_rooms_language(self, bot):
        await _say(bot, "!config language en")
        assert (await _paste_image(bot))["write_in"] == "en"

    @pytest.mark.asyncio
    async def test_default_resets_the_room_to_the_household_language(self, bot):
        await _say(bot, "!config language en")
        await _say(bot, "!config language default")
        assert (await _paste_image(bot))["write_in"] is None

    @pytest.mark.asyncio
    async def test_a_room_can_keep_the_language_of_the_source(self, bot):
        await _say(bot, "!config language source")
        assert (await _paste_image(bot))["write_in"] == "source"

    @pytest.mark.asyncio
    async def test_a_document_is_filed_in_the_rooms_language(self, bot):
        await bot._maybe_handle_config_command(
            SimpleNamespace(room_id=DOCUMENTS),
            SimpleNamespace(body="!config language en", event_id="$cfg",
                            source={"content": {}}))
        assert (await _upload_document(bot))["write_in"] == "en"


class TestOneReadPerMessage:
    """Routing and filing read the room's config from the message's
    context, so a message reads the bot's room account data once."""

    @pytest.mark.asyncio
    async def test_a_link_is_routed_and_filed_with_one_config_read(self, bot):
        """Given a room that chose English, when Homer pastes a link, then
        it is filed in English and the message read the config once."""
        await _say(bot, "!config language en")
        bot._http.gets = 0
        assert (await _paste_link(bot))["write_in"] == "en"
        assert bot._http.gets == 1

    @pytest.mark.asyncio
    async def test_an_upload_is_routed_and_filed_with_one_config_read(self, bot):
        await _say(bot, "!config language en")
        bot._http.gets = 0
        assert (await _paste_image(bot))["write_in"] == "en"
        assert bot._http.gets == 1

    @pytest.mark.asyncio
    async def test_react_mode_still_ignores_a_message_that_does_not_name_the_bot(self, bot):
        """Given a room in react mode, when Homer pastes a link without
        naming the archivist, then nothing is filed, as before, after one
        config read."""
        await _say(bot, "!config process react")
        bot._http.gets = 0
        await bot._dispatch(ROOM, _message(
            {"msgtype": "m.text", "body": "https://duff.example/recall"}, "$link"))
        assert bot.calls["capture"] == []
        assert bot._http.gets == 1
