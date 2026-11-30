"""`!config entries` of a topic room: which rooms file what a person sends as one entry.

A topic room files each message at once (`entries single`, the default).
A member who sends `!config entries grouped` in it turns on notes of several
messages for that room only. The window is still the admin's value
(`topic_window_minutes`). These tests drive the archivist's handlers as the
bot runner does, with the rooms' `!config` held by the bot's room config
(`bot.room_configs`, the server's account data in the other tests), and read
what the memory holds.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)

from __future__ import annotations

from stacklets.docs.bot.archivist_texts import entries_option
from tests.unit.stacklets.test_archivist_topic_groups import (  # noqa: F401  (fixtures)
    ALONE, BLUE, BORDER, HOMER, MARGE, MINUTE, QUILT, QUILT_NOTES, T0, TOGETHER, bots, build,
    files_in, ids_of, join, memory, said,
)

CAMPING = "!camp:simpson"


def _grouped_in(bot, *room_ids: str) -> None:
    """The server's state: `entries grouped` in these rooms, nowhere else."""
    bot.room_configs = {room_id: {"entries": "grouped"} for room_id in room_ids}
    bot.get_room_config = lambda room_id: _read(bot, room_id)


async def _read(bot, room_id: str) -> dict:
    return bot.room_configs.get(room_id, {})


async def test_an_unconfigured_topic_room_files_each_message_at_once(memory, tmp_path, bots):
    """Given a topic room nobody configured, when Marge sends a long note, then
    it is filed at once and the collector holds nothing."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    _grouped_in(bot)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))
    assert files_in(memory, QUILT_NOTES) == []
    assert not bot._topics.holds(QUILT, "$l1")

    pasted = "Cut the scraps into squares of ten centimetres.\n" + "Press each seam open. " * 20
    await bot._on_text(room, said("$paste", MARGE, pasted, T0 + 2 * MINUTE))
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$paste"]


async def test_only_the_room_with_entries_grouped_files_one_entry(memory, tmp_path, bots):
    """Given `!config entries grouped` in the quilt room only, when Marge sends
    two lines and `--` in it, then they are one entry. In the camping room, not
    configured, her lines are not held."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    _grouped_in(bot, QUILT)
    quilt = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)
    camping = join(bot, CAMPING, "Topic: Camping", ALONE)

    await bot._on_text(camping, said("$c1", MARGE, BLUE, T0))
    assert not bot._topics.holds(CAMPING, "$c1")

    await bot._on_text(quilt, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(quilt, said("$l2", MARGE, BORDER, T0 + MINUTE))
    assert bot._topics.holds(QUILT, "$l1")
    await bot._on_text(quilt, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]


async def test_turning_a_room_back_to_single_files_its_waiting_group_once(memory, tmp_path, bots):
    """Given two lines of Marge that wait in a grouped room, when a member sends
    `!config entries single` and the minute step runs, then the lines are one
    entry, filed once, and nothing is lost."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    _grouped_in(bot, QUILT)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)
    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + MINUTE))
    assert files_in(memory, QUILT_NOTES) == []

    bot.room_configs[QUILT] = {"entries": "single"}
    await bot._topics.run(T0 + 2 * MINUTE)
    await bot._topics.run(T0 + 3 * MINUTE)

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]


async def test_a_marker_after_the_switch_closes_the_waiting_group(memory, tmp_path, bots):
    """Given a group that waits after the room went back to `single`, when
    Marge sends `--` before the minute step, then the group is filed as one
    entry and the `--` is no note of its own."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    _grouped_in(bot, QUILT)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)
    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + MINUTE))

    bot.room_configs[QUILT] = {"entries": "single"}
    await bot._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]


async def test_a_failed_config_read_keeps_the_room_grouped(memory, tmp_path, bots):
    """Given a line that waits in a grouped room, when the server's room config
    cannot be read (it answers {}), then the minute step keeps the line, and the
    window files it with the next lines."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    _grouped_in(bot, QUILT)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)
    await bot._on_text(room, said("$l1", MARGE, "Quilt idea: " + BLUE, T0))

    bot.room_configs = {}
    await bot._topics.run(T0 + 2 * MINUTE)
    await bot._topics.run(T0 + 3 * MINUTE)
    assert bot._topics.holds(QUILT, "$l1")

    bot.room_configs = {QUILT: {"entries": "grouped"}}
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + 4 * MINUTE))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + 5 * MINUTE))
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]


async def test_entries_grouped_changes_nothing_in_the_documents_room(memory, tmp_path, bots):
    """Given `entries grouped` in the documents room and in a room that is no
    topic room, when Homer sends lines there, then the collector holds none."""
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    docs_id, family_id = "!docs:simpson", "!family:simpson"
    _grouped_in(bot, docs_id, family_id)
    docs = join(bot, docs_id, "Documents", TOGETHER)
    docs.canonical_alias = f"#{bot.documents_room_alias}:simpson"
    family = join(bot, family_id, "Family chat", TOGETHER)

    # The documents room would search the archive, which needs a service this
    # test has none of, so ask the collector's door (what `_on_text` asks first).
    for room, event_id in ((docs, "$d1"), (family, "$f1")):
        event = said(event_id, HOMER, BLUE, T0)
        taken = await bot._hold_text(room, event, BLUE, await bot._message_context(room))
        assert not taken
        assert not bot._topics.holds(room.room_id, event_id)


def test_the_config_view_lists_entries_with_both_values():
    """Given the option, then it defaults to `single` and describes `single` and
    `grouped` in each language the archivist speaks."""
    option = entries_option()
    assert option["default"] == "single"
    assert set(option["describe"]) == {"single", "grouped"}
    for meanings in option["describe"].values():
        assert meanings["en"] and meanings["de"] and meanings["en"] != meanings["de"]
