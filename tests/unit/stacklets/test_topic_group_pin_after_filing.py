"""A 📌 or a 🔁 on a message of a group that is already filed adds no second note.

A topic room files what a person sends in one go as one note. The note's
sources hold every message of the group. When the person later reacts on the
group's second message, the reaction is an ordinary one for the archivist,
because the collector no longer holds the message. The filing core must then
find the group's note on file by any of its original messages, and write
nothing. The test drives the archivist's handlers as the bot runner does and
reads what the memory holds afterwards.
"""

# ruff: noqa: F811  (the fixtures are imported by name, then used as arguments)

from __future__ import annotations

from types import SimpleNamespace

from tests.unit.stacklets.test_archivist_topic_groups import (  # noqa: F401  (fixtures)
    ALONE, BLUE, MARGE, MINUTE, QUILT, QUILT_NOTES, T0, archivist, bots, files_in, ids_of,
    join, memory, photo, said,
)


async def test_a_pin_and_a_retry_on_a_filed_groups_second_message_leave_one_note(archivist, memory):
    """Given Marge's line and photo filed as one note by her "--", when she
    pins the photo with 📌 and reacts 🔁 on it, then the folder still holds
    that one note, with both messages as its sources."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    line, picture = said("$l1", MARGE, BLUE, T0), photo("$p1", MARGE, T0 + MINUTE)
    archivist._client.events.update({"$l1": line, "$p1": picture})
    await archivist._on_text(room, line)
    await archivist._on_file(room, picture)
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$p1"]

    await archivist._on_reaction(room, SimpleNamespace(sender=MARGE, key="📌", reacts_to="$p1"))
    await archivist._on_reaction(room, SimpleNamespace(sender=MARGE, key="🔁", reacts_to="$p1"))
    await archivist._topics.run(T0 + 120 * MINUTE)

    assert files_in(memory, QUILT_NOTES) == [path]
    assert ids_of(memory, path) == ["$l1", "$p1"]


async def test_the_core_finds_a_group_by_its_second_message_when_the_collector_forgot(archivist, memory):
    """Given the same filed group, when the collector's state file is lost
    and Marge reacts 🔁 on the photo, then the photo is held as a new group,
    the window passes, and the folder still holds the one note with both
    messages as its sources, because the filing core finds the note by the
    photo's id and rewrites nothing."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    line, picture = said("$l1", MARGE, BLUE, T0), photo("$p1", MARGE, T0 + MINUTE)
    archivist._client.events.update({"$l1": line, "$p1": picture})
    await archivist._on_text(room, line)
    await archivist._on_file(room, picture)
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))
    [path] = files_in(memory, QUILT_NOTES)
    archivist._topics.state_path.write_text("{}", encoding="utf-8")

    await archivist._on_reaction(room, SimpleNamespace(sender=MARGE, key="🔁", reacts_to="$p1"))
    assert archivist._topics.holds(QUILT, "$p1")
    await archivist._topics.run(T0 + 120 * MINUTE)

    assert files_in(memory, QUILT_NOTES) == [path]
    assert ids_of(memory, path) == ["$l1", "$p1"]
