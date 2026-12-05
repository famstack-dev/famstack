"""The words of a topic room's `entries` mode, as the archivist posts them.

A new topic room starts `grouped` and says in plain words how that works. A
room the archivist already posted in keeps `single`. `help` and the answer to
`!config entries <mode>` describe the mode the room is in. The tests drive the
archivist's own handlers (`welcome_if_needed`, `_route_command`, the `!config`
command) with the room config held in a dict, and read what it posted.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from stacklets.docs.bot.archivist import ArchivistBot

BOT = "@archivist-bot:server"
MARGE = "@marge:simpson"
QUILT = "!quilt:simpson"


class Server:
    """The homeserver's side: room config account data, and whether the bot
    posted in a room before."""

    def __init__(self, posted_in: tuple[str, ...] = ()):
        self.posted_in = posted_in

    async def room_messages(self, room_id, **_):
        mine = [SimpleNamespace(sender=BOT, source={"type": "m.room.message"})] if room_id in self.posted_in else []
        return SimpleNamespace(chunk=mine)


def make_bot(tmp_path, monkeypatch, *, language="en", window=30, posted_in=()) -> ArchivistBot:
    monkeypatch.setenv("LANGUAGE", language)
    bot = ArchivistBot(homeserver="http://h", user_id=BOT, password="x", session_dir=tmp_path,
                       services=SimpleNamespace(), topic_window_minutes=window)
    bot._client = Server(posted_in)
    bot.sent = []
    bot.room_configs = {}

    async def send(room_id, text, reply_to=None, **_):
        bot.sent.append(text)

    async def get_config(room_id):
        return dict(bot.room_configs.get(room_id, {}))

    async def set_config(room_id, **updates):
        bot.room_configs[room_id] = {**bot.room_configs.get(room_id, {}), **updates}
        return True

    bot._send, bot.get_room_config, bot.set_room_config = send, get_config, set_config
    return bot


def topic_room(name="Topic: Quilt for Lisa"):
    return SimpleNamespace(room_id=QUILT, name=name, display_name=name, canonical_alias=None,
                           users={BOT: 0, MARGE: 0})


async def join(bot, room) -> None:
    await bot._rooms.welcome_if_needed(room, bot._room_context(room))


async def config_command(bot, room, body: str) -> None:
    event = SimpleNamespace(body=body, event_id="$cfg", source={"content": {}})
    assert await bot._maybe_handle_config_command(room, event)


async def say_help(bot, room, word="help") -> None:
    event = SimpleNamespace(event_id="$help", sender=MARGE, body=word, source={"content": {}})
    assert await bot._route_command(room, event, word, bot._room_context(room))


async def test_a_new_topic_room_starts_grouped_and_says_how_it_works(tmp_path, monkeypatch):
    """Given a topic room the archivist never posted in, when it joins, then the
    room is `grouped` and the welcome names `--` and the pause."""
    bot = make_bot(tmp_path, monkeypatch, window=20)
    await join(bot, topic_room())

    assert bot.room_configs[QUILT] == {"entries": "grouped"}
    [welcome] = bot.sent
    assert "Send `--` (two dashes)" in welcome and "After 20 minutes" in welcome
    assert "**Quilt for Lisa**" in welcome and "`(`" not in welcome


async def test_a_topic_room_the_archivist_posted_in_stays_single(tmp_path, monkeypatch):
    """Given a topic room where the archivist posted before, when it is met
    again, then no config is written and `help` shows the single welcome."""
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    room = topic_room()
    await join(bot, room)
    assert bot.sent == [] and bot.room_configs == {}

    await say_help(bot, room)
    [text] = bot.sent
    assert "send `(`, then the pages" in text and "`!config entries grouped`" in text


async def test_help_shows_the_welcome_of_the_rooms_current_mode(tmp_path, monkeypatch):
    """Given a grouped room, then `help` and `hilfe` show the grouped welcome."""
    bot = make_bot(tmp_path, monkeypatch, language="de", posted_in=(QUILT,))
    bot.room_configs[QUILT] = {"entries": "grouped"}
    room = topic_room("Thema: Quilt für Lisa")
    await say_help(bot, room, "hilfe")
    assert "Schick `--` (zwei Striche)" in bot.sent[0] and "Minuten" in bot.sent[0]


@pytest.mark.parametrize("mode, expected", [
    ("grouped", "this room now keeps several messages as one entry"),
    ("single", "this room now files each message on its own"),
])
async def test_switching_the_mode_says_what_changes_and_how_to_go_back(
        tmp_path, monkeypatch, mode, expected):
    """Given `!config entries <mode>`, then the reply is that mode's switch
    text, not the generic line."""
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    await config_command(bot, topic_room(), f"!config entries {mode}")
    [reply] = bot.sent
    assert expected in reply and "is now" not in reply
    assert bot.room_configs[QUILT] == {"entries": mode}


async def test_other_options_keep_their_generic_reply(tmp_path, monkeypatch):
    """Given `!config process react`, then the reply is the generic one."""
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    await config_command(bot, topic_room(), "!config process react")
    assert "is now" in bot.sent[0] and "process" in bot.sent[0]


async def test_a_german_install_speaks_german_throughout(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch, language="de")
    room = topic_room("Thema: Quilt für Lisa")
    await join(bot, room)
    await config_command(bot, room, "!config entries single")
    await config_command(bot, room, "!config")
    welcome, switched, view = bot.sent
    assert "So geht's" in welcome and "zwei Striche" in welcome
    assert "Erledigt" in switched
    assert "mehrere Nachrichten hintereinander werden ein Eintrag" in view


async def test_the_config_view_explains_both_meanings(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    await config_command(bot, topic_room(), "!config")
    view = bot.sent[0]
    assert "each message on its own, right away" in view
    assert "several messages in a row become one entry; send `--` when you are done" in view


async def test_with_window_zero_no_room_starts_grouped_and_the_hint_is_gone(tmp_path, monkeypatch):
    """Given `topic_window_minutes = 0`, when a topic room is joined, then the
    room stays single and the welcome has no `!config entries grouped` line."""
    bot = make_bot(tmp_path, monkeypatch, window=0)
    await join(bot, topic_room())
    assert bot.room_configs == {}
    assert "!config entries" not in bot.sent[0] and "wiki page" in bot.sent[0]


async def test_other_rooms_are_greeted_as_before(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch)
    room = SimpleNamespace(room_id="!dm:simpson", name="Marge", display_name="Marge",
                           canonical_alias=None, users={BOT: 0, MARGE: 0})
    await join(bot, room)
    assert bot.room_configs == {} and len(bot.sent) == 1


async def test_a_room_with_a_stored_mode_keeps_it_when_the_history_read_fails(tmp_path, monkeypatch):
    """Given a topic room set to `single` whose history read raises, when the
    archivist meets it, then the room stays `single` and the welcome is the
    single one."""
    bot = make_bot(tmp_path, monkeypatch)

    async def broken(*_a, **_k):
        raise RuntimeError("homeserver hiccup")

    bot._client.room_messages = broken
    bot.room_configs[QUILT] = {"entries": "single"}
    await join(bot, topic_room())
    assert bot.room_configs[QUILT] == {"entries": "single"}
    assert "send `(`, then the pages" in bot.sent[0]


async def test_a_failed_config_write_at_the_join_gives_the_single_welcome(tmp_path, monkeypatch):
    """Given a server that refuses the config write, when a new topic room is
    joined, then the welcome is the single one and nothing raises."""
    bot = make_bot(tmp_path, monkeypatch)

    async def refused(room_id, **_):
        return False

    bot.set_room_config = refused
    await join(bot, topic_room())
    assert bot.room_configs == {}
    assert "send `(`, then the pages" in bot.sent[0]


async def test_the_language_option_keeps_its_generic_reply(tmp_path, monkeypatch):
    """Given `!config language en`, then the reply is the generic one."""
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    await config_command(bot, topic_room(), "!config language en")
    assert "is now" in bot.sent[0] and "language" in bot.sent[0]


async def test_the_grouped_welcome_says_what_the_room_is_for_and_what_an_entry_is(tmp_path, monkeypatch):
    """Given a new topic room, when the archivist greets it, then the welcome
    opens with the room's purpose, defines one entry, and offers filing
    immediately and on its own."""
    bot = make_bot(tmp_path, monkeypatch)
    await join(bot, topic_room())
    [welcome] = bot.sent
    assert "This room is for everything about **Quilt for Lisa**" in welcome
    assert "a note with a title that holds all of them" in welcome
    assert "filed immediately and on its own? Send `!config entries single`" in welcome


async def test_help_in_a_single_room_opens_with_the_room_purpose(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    await say_help(bot, topic_room())
    assert "This room is for everything about **Quilt for Lisa**" in bot.sent[0]


async def test_switching_to_grouped_says_what_one_entry_is(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    await config_command(bot, topic_room(), "!config entries grouped")
    assert "as one entry: a note with a title that holds all of them" in bot.sent[0]


async def test_the_german_texts_say_what_the_room_is_for_and_what_an_entry_is(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch, language="de")
    room = topic_room("Thema: Quilt für Lisa")
    await join(bot, room)
    await config_command(bot, room, "!config entries grouped")
    welcome, switched = bot.sent
    assert "Dieser Raum ist für alles zum Thema" in welcome
    assert "eine Notiz mit Titel, in der alles beisammen ist" in welcome
    assert "sofort und einzeln ablegen" in welcome
    assert "eine Notiz mit Titel, in der alles beisammen ist" in switched


HOME = "https://home.example.org/go"


async def test_the_welcomes_link_the_topic_page_when_the_home_address_is_known(tmp_path, monkeypatch):
    """Given a home address, then the grouped welcome and the single `help` link the topic
    page, the address the filed notice opens."""
    bot = make_bot(tmp_path, monkeypatch, posted_in=())
    bot.link_base_url = HOME
    await join(bot, topic_room())
    [welcome] = bot.sent
    assert f"[Quilt for Lisa]({HOME}/topic/marge/quilt-for-lisa)" in welcome
    assert "wiki page" not in welcome

    single = make_bot(tmp_path, monkeypatch, posted_in=(QUILT,))
    single.link_base_url = HOME
    await say_help(single, topic_room())
    assert f"[Quilt for Lisa]({HOME}/topic/marge/quilt-for-lisa)" in single.sent[0]
    assert "wiki page" not in single.sent[0]


async def test_the_welcomes_name_the_wiki_page_when_no_home_address_is_known(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch)
    await join(bot, topic_room())
    assert "wiki page **Quilt for Lisa**" in bot.sent[0] and "](" not in bot.sent[0]


async def test_the_german_welcome_links_the_topic_page(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, monkeypatch, language="de")
    bot.link_base_url = HOME
    await join(bot, topic_room("Thema: Quilt für Lisa"))
    welcome = bot.sent[0]
    assert f"Hier ist die Seite zu diesem Thema: [Quilt für Lisa]({HOME}/topic/marge/quilt-fur-lisa)" in welcome


async def test_the_welcome_of_a_two_person_room_links_the_shared_topic_page(tmp_path, monkeypatch):
    """Given a topic room with two people, then the link is the shared topic's page."""
    bot = make_bot(tmp_path, monkeypatch)
    bot.link_base_url = HOME
    room = topic_room()
    room.users = {BOT: 0, MARGE: 0, "@homer:simpson": 0}
    await join(bot, room)
    assert f"[Quilt for Lisa]({HOME}/topic/family/quilt-for-lisa)" in bot.sent[0]
