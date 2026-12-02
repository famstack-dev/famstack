"""`!config entries` in a person's own capture room: one person, the archivist, no topic.

Such a room files into the person's own bucket. With `entries grouped` it
keeps what the person sends in a row as one note, as a topic room does, and
its notice links to the card. A room of two or more people without a topic
cannot group, and refuses the setting. These tests drive the archivist's
handlers as the bot runner does and read what the memory holds.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)

from __future__ import annotations

from tests.unit.stacklets.topic_room_archivist import (  # noqa: F401  (fixtures)
    ALONE, BLUE, BORDER, HOMER, MARGE, MINUTE, T0, TOGETHER, bots, build, files_in, ids_of, join,
    memory, photo, said,
)

OWN = "!own:simpson"
OWN_NOTES = r"^marge/notes/.*\.md$"
SHARED = "!shared:simpson"


def _own_room(bot, *, grouped: bool = True):
    """Marge's own room: no topic name. `grouped` sets `entries grouped` on the server."""
    bot.room_configs = {OWN: {"entries": "grouped"}} if grouped else {OWN: {"entries": "single"}}

    async def read(room_id):
        return bot.room_configs.get(room_id, {})
    bot.get_room_config = read
    bot.link_base_url = "https://home.simpson/go"
    return join(bot, OWN, "My Captures", ALONE)


async def test_a_line_a_photo_and_a_marker_are_one_note_with_a_link(memory, tmp_path, bots):
    """Given Marge's own room with `entries grouped`, when she sends a line, a
    photo and `--`, then one note is filed in her memory and one notice in the
    first message's thread links to its card."""
    bot, chat = build(memory, tmp_path)
    bots.append(bot)
    room = _own_room(bot)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    assert bot._topics.holds(OWN, "$l1")
    await bot._on_file(room, photo("$p1", MARGE, T0 + MINUTE))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, OWN_NOTES)
    assert ids_of(memory, path) == ["$l1", "$p1"]
    assert chat.notices == [(OWN, "$l1")]
    assert "https://home.simpson/go/card/note-" in chat.texts[-1]


async def test_a_link_and_a_marker_are_filed_as_a_bookmark(memory, tmp_path, bots):
    """Given the same room, when Marge sends only a link and `--`, then the
    link is a bookmark, not a note."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    room = _own_room(bot)

    await bot._on_text(room, said("$u1", MARGE, "https://example.org/quilts", T0))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    assert files_in(memory, OWN_NOTES) == []
    assert len(files_in(memory, r"^marge/bookmarks/.*\.md$")) == 1


async def test_the_window_files_a_group_with_no_marker(memory, tmp_path, bots):
    """Given two lines in the room and no `--`, when the window passes, then
    they are filed as one note."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    room = _own_room(bot)
    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + MINUTE))

    await bot._topics.run(T0 + 40 * MINUTE)
    await bot._topics.run(T0 + 41 * MINUTE)

    [path] = files_in(memory, OWN_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]


async def test_a_shared_room_without_a_topic_refuses_the_setting(memory, tmp_path, bots):
    """Given a room of Homer and Marge with no topic, when Homer sends
    `!config entries grouped`, then the archivist says where it works and the
    room's config does not change."""
    bot, chat = build(memory, tmp_path)
    bots.append(bot)
    bot.language = "en"
    room = join(bot, SHARED, "Kitchen", TOGETHER)
    saved = []

    async def keep(room_id, **updates):
        saved.append(updates)
        return True
    bot.set_room_config = keep

    await bot._on_text(room, said("$cfg", HOMER, "!config entries grouped", T0))

    assert saved == []
    assert chat.notices == [(SHARED, "$cfg")]


async def test_a_topic_room_still_takes_the_setting(memory, tmp_path, bots):
    """Given a topic room of two people, when Homer sends `!config entries
    grouped`, then the setting is saved."""
    bot, chat = build(memory, tmp_path)
    bots.append(bot)
    bot.language = "en"
    room = join(bot, SHARED, "Topic: Quilt for Lisa", TOGETHER)
    saved = []

    async def keep(room_id, **updates):
        saved.append(updates)
        return True
    bot.set_room_config = keep

    await bot._on_text(room, said("$cfg", HOMER, "!config entries grouped", T0))

    assert saved == [{"entries": "grouped"}]


async def test_an_own_room_on_single_files_each_message_at_once(memory, tmp_path, bots):
    """Given Marge's own room on `single`, when she sends a line, then nothing
    is held."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    room = _own_room(bot, grouped=False)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))

    assert not bot._topics.holds(OWN, "$l1")


async def test_an_own_room_with_no_config_files_each_message_at_once(memory, tmp_path, bots):
    """Given Marge's own room that never got a `!config`, when she sends a
    line, then nothing is held."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    room = _own_room(bot)
    bot.room_configs = {}

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))

    assert not bot._topics.holds(OWN, "$l1")
