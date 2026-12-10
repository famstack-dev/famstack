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
from stack.briefing import read_briefing
from stack.cards.sources import read_sidecar, sums_up
from tests.archivist_chat import a_pdf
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
    is of the two texts alone. What the file holds is not the person's
    words, and its caption is read with it: the summary of the whole
    group holds both."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, BLUE, file_event("text/plain", "$f1", "The pattern"), BORDER)

    assert archivist.model.tidied == [f"{BLUE}\n\n{BORDER}"]
    assert "The pattern" in archivist.model.read[0]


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


# ── A summary and facts of the whole group, after the clean version ───────

KITE = "kite festival in march, we should enter the sled kite"
FLYER = ("Springfield Kite Festival on Saturday 14 March 2027. 5 dollars per kite. "
         "Registration closes 7 March with Ned Flanders. 40 dollar voucher for the best kite.")


def pdf_event(event_id: str, ts: int):
    """A PDF upload at `ts` with no caption."""
    event = photo(event_id, MARGE, ts)
    event.source["content"].update({"msgtype": "m.file", "filename": "flyer.pdf", "body": "flyer.pdf",
                                    "info": {"mimetype": "application/pdf"}})
    return event


async def flyer(_url):
    """The flyer's bytes, as the homeserver hands the upload over."""
    return a_pdf(FLYER)


async def test_a_group_with_a_flyer_holds_the_dates_of_the_flyer(archivist, memory):
    """AC2, the probe: given Marge's words about the kite festival and the
    festival's flyer as a PDF, when she closes the group, then the card
    holds the facts of the flyer, the festival's date and the registration
    deadline, and the model read the flyer when it chose tags and people."""
    archivist.model.facts = True
    archivist._download_media = flyer
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, KITE, pdf_event("$f1", T0 + MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    _summary, facts = read_briefing(memory.text(path))
    assert any("14 March" in fact for fact in facts), facts
    assert any("7 March" in fact for fact in facts), facts
    assert any("Registration closes 7 March" in text for text in archivist.model.read)


async def a_kite_group(archivist, memory, *messages, cleans: bool = True) -> tuple[str, str]:
    """Marge's kite words and `messages`, sent as one group: the card's path
    and its text. Without `cleans` the words need no tidying, and the card
    shows no clean version."""
    archivist.model.facts, archivist.model.cleans = True, cleans
    archivist._download_media = flyer
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, KITE, *messages)
    [path] = files_in(memory, QUILT_NOTES)
    return path, memory.text(path)


async def test_a_group_with_a_flyer_shows_the_clean_version_before_the_summary(archivist, memory):
    """AC1: given the kite words and the flyer, then the card shows the
    clean version of Marge's words first and the summary and facts after it."""
    _path, text = await a_kite_group(archivist, memory, pdf_event("$f1", T0 + MINUTE))

    assert archivist.model.tidied == [KITE]
    assert text.index(f"Noted: {KITE}") < text.index("> [!summary]")


async def test_a_group_with_a_photo_is_summed_up_after_its_clean_version(archivist, memory):
    """AC1, a photo: given the kite words and a photo, then the model sums
    up the group once more, and the card shows the summary after the words."""
    _path, text = await a_kite_group(archivist, memory, photo("$p1", MARGE, T0 + MINUTE))

    assert len(archivist.model.read) == 1
    assert text.index(f"Noted: {KITE}") < text.index("> [!summary]")


async def test_the_to_dos_of_a_group_with_a_flyer_come_from_the_words(archivist, memory):
    """AC3: given typed words and a flyer, then the model is asked for the
    to-dos with the words alone, and not when it sums up the flyer."""
    await a_kite_group(archivist, memory, pdf_event("$f1", T0 + MINUTE))

    assert archivist.model.asked_for_items == [True, False]


async def test_a_group_of_words_alone_has_no_summary(archivist, memory):
    """AC4, words only: given two texts and no upload, then the model is
    asked once, for the clean version, and the card shows no summary."""
    archivist.model.cleans = True
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, BLUE, BORDER)

    [path] = files_in(memory, QUILT_NOTES)
    assert archivist.model.read == []
    assert "> [!summary]" not in memory.text(path)


async def test_a_model_with_no_summary_leaves_no_empty_heading(archivist, memory):
    """Edge, an empty answer: given the kite words and a photo, when the
    model writes no summary and no facts, then the card shows the clean
    version alone."""
    archivist.model.summary = ""
    _path, text = await a_kite_group(archivist, memory, photo("$p1", MARGE, T0 + MINUTE))

    assert KITE in text and "> [!summary]" not in text


async def test_a_correction_of_a_group_with_a_flyer_keeps_its_summary_and_facts(archivist, memory):
    """AC8: given the kite group's card, when Marge corrects it, then the
    card keeps the summary and the facts of the flyer, and the model saw the
    flyer in the card conversation."""
    path, _text = await a_kite_group(archivist, memory, pdf_event("$f1", T0 + MINUTE))
    await archivist._services.capture.reprocess(
        vault_path=path, user_hint="", sender_mxid=MARGE, reply_text="we enter the box kite instead")

    assert archivist.model.conversations, "the correction was asked as the card conversation"
    assert "Registration closes 7 March" in archivist.model.conversations[0][1]["content"]
    text = memory.text(path)
    _summary, facts = read_briefing(text)
    assert "we enter the box kite instead" in text
    assert any("7 March" in fact for fact in facts), facts


async def test_a_correction_of_a_group_whose_words_needed_no_tidying_keeps_its_summary(archivist, memory):
    """Edge, no clean version: given the kite group's card whose words needed
    no tidying, so the summary is the first thing it shows, when Marge
    corrects it, then the correction is asked as the card conversation,
    the facts of the flyer stay, and the sidecar still marks the summary
    as one that follows the clean version."""
    path, text = await a_kite_group(archivist, memory, pdf_event("$f1", T0 + MINUTE), cleans=False)
    assert "Noted:" not in text and "> [!summary]" in text
    await archivist._services.capture.reprocess(
        vault_path=path, user_hint="", sender_mxid=MARGE, reply_text="we enter the box kite instead")

    assert archivist.model.conversations, "the correction was asked as the card conversation"
    text = memory.text(path)
    assert "we enter the box kite instead" in text
    assert any("7 March" in fact for fact in read_briefing(text)[1])
    assert sums_up(read_sidecar(memory.text(path.removesuffix(".md") + ".json")))


async def test_the_words_of_a_group_with_a_photo_are_read_without_the_photo(archivist, memory):
    """AC3, the photo: given the kite words and a photo, then the model
    tidies the words without seeing the photo, so its clean version and
    to-dos come from the words alone, and sees the photo when it sums up."""
    await a_kite_group(archivist, memory, photo("$p1", MARGE, T0 + MINUTE))

    assert archivist.model.shown == [False, True]


async def test_a_refile_whose_summing_up_fails_leaves_the_card(archivist, memory):
    """Edge, the model fails: given the kite group's card, when it is filed
    again and the model gives no answer when it sums up the group, then the
    card stays as it was, its summary and facts included."""
    path, text = await a_kite_group(archivist, memory, pdf_event("$f1", T0 + MINUTE))
    archivist.model.silent = True
    await archivist._services.capture.reprocess(vault_path=path, user_hint="", sender_mxid=MARGE)

    assert memory.text(path) == text
