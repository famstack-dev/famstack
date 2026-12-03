"""How a topic room files: from a message in the room to the topic's card.

A Matrix room named "Topic: Quilt for Lisa" is bound to a topic. What
people send there is filed in the topic's folder, tagged with the topic's
id, and its to-dos go on the topic's list. The Simpsons use two kinds:

- a personal topic, with one person in the room: Marge's "Topic: Quilt for
  Lisa" files under `marge/quilt-for-lisa`;
- a shared topic, with two or more: "Topic: Camper van" files under
  `family/camper-van`.

These tests hand the archivist's handlers (`_on_text`, `_on_file`,
`_on_reaction`) what the bot runner would: a Matrix event, a room, a
reaction. They read what Forgejo then holds. The archivist and its
stand-ins come from `topic_room_archivist`, which the tests of groups
share.

The route for a shared topic's plain chat is off: a short line from Homer
in "Topic: Camper van" files nothing, and pinning it with 📌 keeps it.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from stack.bot import voice
from stack.cards.audience import readable
from stack.lists import read_list
from tests.unit.stacklets.topic_room_archivist import (  # noqa: F401  (fixtures)
    ALONE, CAMPER, HOMER, MARGE, QUILT, T0, TOGETHER, bots, build, card, files_in, join, memory,
    said,
)


@pytest.fixture
def archivist(memory, tmp_path, bots):
    """The archivist with the route off: each message is filed on its own."""
    bot, _chat = build(memory, tmp_path, window=None)
    bots.append(bot)
    return bot


# ── What a topic room files ──────────────────────────────────────────────


async def test_a_link_in_a_personal_topic_room_is_a_bookmark_in_the_topics_folder(archivist, memory):
    """Given Marge alone in "Topic: Quilt for Lisa", when she sends a link,
    then a bookmark is filed in her topic's folder, and the topic's id is
    its first tag."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, said("$link", MARGE, "https://quilts.example/scraps", T0))

    [path] = files_in(memory, r"^marge/quilt-for-lisa/bookmarks/.*\.md$")
    assert card(memory, path)["tags"][0] == "quilt-for-lisa"


async def test_a_photo_with_a_caption_in_a_personal_topic_room_is_a_note_with_the_photo(archivist, memory):
    """Given Marge alone in "Topic: Quilt for Lisa", when she sends a photo
    with a caption, then a note is filed in her topic's folder, and it
    shows the photo and keeps her caption."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    photo = said("$photo", MARGE, "scraps.png", T0, content={
        "msgtype": "m.image", "url": "mxc://simpson/scraps", "info": {"mimetype": "image/png"},
        "filename": "scraps.png"})
    photo.body = photo.source["content"]["body"] = "Scraps for Lisa's quilt"

    await archivist._on_file(room, photo)

    [path] = files_in(memory, r"^marge/quilt-for-lisa/notes/.*\.md$")
    written = memory.text(path)
    assert "![[" in written
    assert "Scraps for Lisa's quilt" in written
    assert card(memory, path)["tags"][0] == "quilt-for-lisa"


async def test_a_pasted_text_in_a_personal_topic_room_is_a_note_in_the_topics_folder(archivist, memory):
    """Given Marge alone in "Topic: Quilt for Lisa", when she pastes a long
    text, then a note is filed in her topic's folder."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    pasted = "Cut the scraps into squares of ten centimetres.\n" + "Press each seam open. " * 20

    await archivist._on_text(room, said("$paste", MARGE, pasted, T0))

    [path] = files_in(memory, r"^marge/quilt-for-lisa/notes/.*\.md$")
    assert card(memory, path)["tags"][0] == "quilt-for-lisa"


async def test_a_short_line_in_a_shared_topic_room_files_nothing(archivist, memory):
    """Given Homer and Marge in "Topic: Camper van", when Homer sends a
    short line, then nothing is filed: two people talking is not a
    capture."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)

    await archivist._on_text(room, said("$line", HOMER, "storm straps are in the shed", T0))

    assert memory.forgejo.new_commits() == []


async def test_a_pinned_line_in_a_shared_topic_room_is_a_note_in_the_topics_folder_by_its_author(
        archivist, memory):
    """Given Homer's short line in "Topic: Camper van", when Homer pins it
    with 📌, then a note is filed in the shared topic's folder, in a commit
    by Homer."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)
    line = said("$line", HOMER, "storm straps are in the shed", T0)
    archivist._client.events["$line"] = line

    await archivist._on_reaction(room, SimpleNamespace(sender=HOMER, key="📌", reacts_to="$line"))

    [path] = files_in(memory, r"^family/camper-van/notes/.*\.md$")
    assert card(memory, path)["tags"][0] == "camper-van"
    assert any(c.startswith("homer <homer@simpson> |") for c in memory.forgejo.new_commits())


async def test_a_voice_message_in_a_shared_topic_room_is_a_note_and_a_to_do_on_the_topics_list(
        archivist, memory):
    """Given Homer and Marge in "Topic: Camper van", when Homer sends a voice
    message "buy storm straps for the awning", then a note is filed in the
    topic's folder, and the to-do is on the camper's list, linked to the
    note."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)
    words = "buy storm straps for the awning"
    spoken = said("$voice", HOMER, words, T0, content={voice.TRANSCRIPT_KEY: {"id": "t1"}})

    await archivist._on_text(room, spoken)

    [note] = files_in(memory, r"^family/camper-van/notes/.*\.md$")
    [todos] = files_in(memory, r"^family/lists/camper-van\.md$")
    assert re.search(rf"- \[ \] Buy storm straps for the awning \[.*\]\(\.\./{re.escape(note.removeprefix('family/'))}\)",
                     memory.text(todos))


async def test_a_capture_after_the_room_is_renamed_files_into_the_topics_folder(archivist, memory):
    """Given a shared topic room with a note filed, when the room is renamed
    "Topic: Camper van 2027", then the next capture files into the folder
    the topic has: the room keeps the binding it was given, and no second
    topic starts under the new name."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)
    first = said("$first", HOMER, "check the awning", T0)
    archivist._client.events["$first"] = first
    await archivist._on_reaction(room, SimpleNamespace(sender=HOMER, key="📌", reacts_to="$first"))
    room.name = room.display_name = "Topic: Camper van 2027"

    second = said("$second", HOMER, "order the straps", T0)
    archivist._client.events["$second"] = second
    await archivist._on_reaction(room, SimpleNamespace(sender=HOMER, key="📌", reacts_to="$second"))

    assert len(files_in(memory, r"^family/camper-van/notes/.*\.md$")) == 2
    assert files_in(memory, r"^family/camper-van-2027/") == []


async def test_a_restarted_archivist_files_a_renamed_room_into_the_topics_folder(
        archivist, memory, tmp_path):
    """Given a shared topic room with a note filed, when the room is renamed
    and the archivist restarts, then the next capture files into the folder
    the topic has: the binding the room keeps says where, not the name."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)
    archivist._client.events["$first"] = said("$first", HOMER, "check the awning", T0)
    await archivist._on_reaction(room, SimpleNamespace(sender=HOMER, key="📌", reacts_to="$first"))
    room.name = room.display_name = "Topic: Camper van 2027"
    restarted, _chat = build(memory, tmp_path, session="restarted", window=None,
                             matrix=archivist._client)

    restarted._client.events["$second"] = said("$second", HOMER, "order the straps", T0)
    await restarted._on_reaction(room, SimpleNamespace(sender=HOMER, key="📌", reacts_to="$second"))

    assert len(files_in(memory, r"^family/camper-van/notes/.*\.md$")) == 2
    assert files_in(memory, r"^family/camper-van-2027/") == []


async def test_a_to_do_in_a_personal_topic_room_lands_on_the_topics_list_in_the_owners_folder(
        archivist, memory):
    """Given Marge alone in "Topic: Quilt for Lisa", when she sends a voice
    message with a to-do, then the note is filed, and the to-do is on the
    topic's list in her own folder, linked to the note; the list is titled
    after the topic and is read by Marge alone, and the family's folder
    holds no list of it.

    A personal topic is Marge's alone, so its to-dos are too: a private
    to-do on the family's list would show it to everyone. The model is
    canned (`Model`): whatever the message says, its one to-do is the
    storm straps, so the test checks where the to-do goes, not its words."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    spoken = said("$voice", MARGE, "still to do: sew on the label", T0,
                    content={voice.TRANSCRIPT_KEY: {"id": "t2"}})

    await archivist._on_text(room, spoken)

    [note] = files_in(memory, r"^marge/quilt-for-lisa/notes/.*\.md$")
    assert files_in(memory, r"/lists/") == ["marge/lists/quilt-for-lisa.md"]
    todos = read_list(memory.text("marge/lists/quilt-for-lisa.md"), path="marge/lists/quilt-for-lisa.md")
    assert (todos.title, todos.topics) == ("Quilt for Lisa", ["quilt-for-lisa"])
    assert [(i.text, i.sources) for i in todos.items] == [("Buy storm straps for the awning", (note,))]
    assert readable("marge/lists/quilt-for-lisa.md", frozenset({"marge"}))
    assert not readable("marge/lists/quilt-for-lisa.md", frozenset({"homer"}))


async def test_a_bot_posting_into_a_shared_topic_room_files_into_the_topics_folder(archivist, memory):
    """Given Homer and Marge in "Topic: Camper van", when the mail bot
    posts an email into the room, then it is filed in the shared topic's
    folder, not under the bot's own name."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER + ["@mail-bot:simpson"])
    source = {"source": "email", "subject": "Awning parts", "message_id": "<1@x>",
              "raw_content": "Your awning parts have shipped.", "from": "shop@example.org",
              "from_name": "Awning Shop", "captured_at": "2026-10-13"}
    posted = said("$mail", "@mail-bot:simpson", "Awning parts", T0,
                    content={"dev.famstack.source": source})

    await archivist._on_text(room, posted)

    assert files_in(memory, r"^family/camper-van/emails/.*\.md$")
    assert files_in(memory, r"^mail-bot/") == []


async def test_a_bot_posting_into_a_room_without_a_topic_files_under_the_rooms_scope_bucket(
        archivist, memory):
    """Given Marge alone with the mail bot in a plain room, when the mail
    bot posts an email, then it is filed under Marge, whose room it is, and
    not under the bot's own name."""
    room = join(archivist, "!marge:simpson", "Marge's mail", ALONE + ["@mail-bot:simpson"])
    source = {"source": "email", "subject": "Fabric order", "message_id": "<2@x>",
              "raw_content": "Your fabric has shipped.", "from": "shop@example.org",
              "from_name": "Fabric Shop", "captured_at": "2026-10-13"}

    await archivist._on_text(room, said("$mail", "@mail-bot:simpson", "Fabric order", T0,
                                          content={"dev.famstack.source": source}))

    assert files_in(memory, r"^marge/emails/.*\.md$")
    assert files_in(memory, r"^mail-bot/") == []


async def test_a_bot_posting_first_into_a_personal_topic_room_files_under_the_person(
        archivist, memory):
    """Given Marge alone with the mail bot in "Topic: Quilt for Lisa", and
    no capture before, when the mail bot posts an email first, then it is
    filed in Marge's topic folder, and nothing is filed under the bot."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE + ["@mail-bot:simpson"])
    source = {"source": "email", "subject": "Batting sale", "message_id": "<3@x>",
              "raw_content": "Batting is half price.", "from": "shop@example.org",
              "from_name": "Fabric Shop", "captured_at": "2026-10-13"}

    await archivist._on_text(room, said("$mail", "@mail-bot:simpson", "Batting sale", T0,
                                          content={"dev.famstack.source": source}))

    assert files_in(memory, r"^marge/quilt-for-lisa/emails/.*\.md$")
    assert files_in(memory, r"^mail-bot/") == []
