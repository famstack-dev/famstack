"""A group of a topic room is filed by the rules of a single message.

With `!config entries grouped` a room collects what a person sends, but
that only decides that several messages become one card, in their order.
Everything else is the rule of a message in a room without grouping:

- a group of one message is that message's card and reply;
- a group of several messages is one note, whose tidied text, footer and
  to-dos follow the rule of a single note.

These tests file the same words once in the room with `entries` off and
once as a group closed by "--", and compare what Forgejo holds and what
the bot answered. The archivist and its stand-ins come from
`topic_room_archivist`.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)
from __future__ import annotations

import re

from stack.bot import voice
from tests.unit.stacklets.topic_room_archivist import (  # noqa: F401  (fixtures)
    ALONE, BLUE, BORDER, MARGE, MINUTE, QUILT, QUILT_NOTES, T0, archivist, bots, files_in, join,
    memory, photo, said,
)

# The topic card is made by the first filing in a room, and is no entry.
ENTRIES = r"^marge/quilt-for-lisa/(notes|bookmarks)/.*\.md$"
BINDING = "https://quilts.example/binding-corners"


def file_event(content_type: str, event_id: str, caption: str = ""):
    """A plain file upload, as `photo` makes a PNG."""
    event = photo(event_id, MARGE, T0, caption=caption)
    event.source["content"].update({"msgtype": "m.file", "filename": "pattern.txt",
                                    "info": {"mimetype": content_type}})
    return event


async def send(archivist, room, kind: str, event_id: str, words: str = "") -> None:
    """Marge sends one message of `kind` through the handler the bot runner calls."""
    if kind == "text":
        await archivist._on_text(room, said(event_id, MARGE, words, T0))
    elif kind == "voice":
        await archivist._on_text(room, said(event_id, MARGE, words, T0,
                                            content={voice.TRANSCRIPT_KEY: {"id": "t1", "filename": "memo.m4a",
                                                                            "body": "For the quilt shop run"}}))
    elif kind == "photo":
        await archivist._on_file(room, photo(event_id, MARGE, T0, caption=words))
    else:
        await archivist._on_file(room, file_event("text/plain", event_id, words))


def _same(text: str, event_id: str) -> str:
    """`text` without what each filing makes new: its event id, card id, file hash and clock time."""
    text = text.replace(event_id, "$id").replace(event_id.lstrip("$"), "id")
    text = re.sub(r"timestamp: \"[^\"]+\"", 'timestamp: "T"', text)
    return re.sub(r"\b(card_id: \w+-|-)[0-9a-f]{6,10}\b", r"\1#", text)


async def filed(archivist, memory, kind: str, event_id: str, words: str, *, grouped: bool):
    """What one message files in the quilt room: its new cards and the bot's replies.

    The event id, card id and file hash differ between the two runs and are
    replaced."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    archivist.room_configs[QUILT] = {"entries": "grouped"} if grouped else {}
    before = set(files_in(memory, ENTRIES))
    archivist.chat.texts.clear()
    await send(archivist, room, kind, event_id, words.replace("{id}", event_id.lstrip("$")))
    if grouped:
        await archivist._on_text(room, said("$end" + event_id, MARGE, "--", T0 + MINUTE))
    new = sorted(set(files_in(memory, ENTRIES)) - before)
    cards = [_same(memory.text(p), event_id) for p in new]
    replies = [_same(t, event_id) for t in archivist.chat.texts]
    return cards, replies


async def test_one_message_in_a_group_is_filed_as_in_a_room_without_grouping(archivist, memory):
    """Given a text, a voice message, a link with a sentence, a photo and a
    file, when each is sent once in a room with `entries` off and once as a
    group of one closed by "--", then both give the same cards and the
    same reply."""
    sent = [("text", "Lisa wants the blue squares in the middle of the quilt.\nAnd a yellow border around all of it, sewn by hand."),
            ("voice", "buy batting for the quilt at the fabric shop"),
            ("text", f"Binding corners, watch this {BINDING}-{{id}}"),
            ("photo", "Scraps for the quilt"),
            ("file", "The pattern")]
    for n, (kind, words) in enumerate(sent):
        # A link's bookmark is found by its address, so each run has its own.
        alone = await filed(archivist, memory, kind, f"$alone{n}", words, grouped=False)
        grouped = await filed(archivist, memory, kind, f"$group{n}", words, grouped=True)
        assert alone[0], f"{kind} filed nothing"
        assert grouped == alone, kind


async def test_a_group_of_a_multi_line_text_and_a_line_keeps_the_line_breaks(archivist, memory):
    """Given a group of a text with line breaks and a one-line text, when
    Marge closes it with "--", then the note has a tidied text with the
    line breaks, and the words after it."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, said("$l1", MARGE, "Fabric list:\n- blue squares\n- yellow border", T0))
    await archivist._on_text(room, said("$l2", MARGE, "Ask Lisa about the backing", T0 + MINUTE))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert archivist.model.tidied == [
        "Fabric list:\n- blue squares\n- yellow border\n\nAsk Lisa about the backing"]
    assert "> - blue squares\n> - yellow border" in memory.text(path)


# ── A clean version of the words, whatever else the group holds ───────────

CLEAN_LIMIT = 2000


async def send_group(archivist, room, *messages) -> None:
    """Marge sends `messages` (text or an upload's event), then closes the group with "--"."""
    for n, message in enumerate(messages):
        if isinstance(message, str):
            await archivist._on_text(room, said(f"$g{n}", MARGE, message, T0 + n * MINUTE))
        else:
            await archivist._on_file(room, message)
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + len(messages) * MINUTE))


async def test_a_group_with_a_photo_holds_the_clean_version_of_its_words(archivist, memory):
    """AC1: given two texts and a photo, when the group is closed, then the
    model is asked for a clean version of the two texts, and of nothing else."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, BLUE, photo("$p1", MARGE, T0 + MINUTE), BORDER)

    assert archivist.model.tidied == [f"{BLUE}\n\n{BORDER}"]


async def test_a_group_with_a_file_keeps_the_text_of_the_file_out_of_the_clean_version(archivist, memory):
    """AC1: given two texts and a file with a caption, then the clean version
    is of the texts and the caption, which the person wrote: what the file
    holds is described by the summary, not tidied."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, BLUE, file_event("text/plain", "$f1", "The pattern"), BORDER)

    assert archivist.model.tidied == [f"{BLUE}\n\nThe pattern\n\n{BORDER}"]


async def test_a_group_with_a_link_holds_the_clean_version_of_its_words(archivist, memory):
    """AC1: given a text with a link, a photo and a second text, then the
    words are tidied as in a single text, and the link's page is not."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, f"Binding corners, watch this {BINDING}",
                     photo("$p1", MARGE, T0 + MINUTE), BORDER)

    assert archivist.model.tidied == [f"Binding corners, watch this {BINDING}\n\n{BORDER}"]


async def test_a_group_of_photos_alone_has_no_words_to_tidy(archivist, memory):
    """Edge, nothing to clean: given two photos and no words, then the model is not asked for a clean version."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, photo("$p1", MARGE, T0), photo("$p2", MARGE, T0 + MINUTE))

    assert archivist.model.tidied == []


async def test_a_group_whose_words_fill_the_limit_is_tidied(archivist, memory):
    """Edge, the limit: given a photo and words of exactly 2000 characters, then they are tidied."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    words = "a" * CLEAN_LIMIT
    await send_group(archivist, room, photo("$p1", MARGE, T0), words)

    assert archivist.model.tidied == [words]


async def test_a_group_whose_words_pass_the_limit_keeps_the_summary(archivist, memory):
    """AC1, the limit: given a photo and words of 2001 characters, then the
    model is not asked for a clean version, as for a single note."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, photo("$p1", MARGE, T0), "a" * (CLEAN_LIMIT + 1))

    assert archivist.model.tidied == []
