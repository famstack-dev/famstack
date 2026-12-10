"""A group with a photo or a file is filed again as it was filed first.

A group of a topic room that holds the person's words and an upload gets a
clean version of the words and a summary and facts of the whole group
(`test_topic_group_files_like_single`). These tests file such a group,
then file its card again with no correction (`stack docs reprocess`), and
check that both filings split the person's words from the text of the
file in the same way and that the summary stays. A file's caption is
read with the file, never tidied as the person's words, because the
card's source keeps it in one quote with the file's text.

The archivist and its stand-ins come from `topic_room_archivist`.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)
from __future__ import annotations

from stack.bot import voice
from stack.briefing import read_briefing
from tests.unit.stacklets.test_topic_group_files_like_single import (
    KITE, a_kite_group, flyer, pdf_event, send_group,
)
from tests.unit.stacklets.topic_room_archivist import (  # noqa: F401  (fixtures)
    ALONE, MARGE, MINUTE, QUILT, QUILT_NOTES, T0, archivist, bots, files_in, join, memory, photo,
    said,
)


def captioned_pdf(event_id: str, ts: int, caption: str):
    """The flyer as a PDF upload at `ts`, with the person's `caption`."""
    event = pdf_event(event_id, ts)
    event.source["content"]["body"] = event.body = caption
    return event


def spoken(event_id: str, words: str, ts: int):
    """A voice message at `ts` whose transcript is `words`."""
    return said(event_id, MARGE, words, ts,
                content={voice.TRANSCRIPT_KEY: {"id": "t1", "filename": "memo.m4a", "body": "memo.m4a"}})


async def refiled(archivist, path: str) -> list[str]:
    """Files the card at `path` again with no correction: what the model tidied then."""
    archivist.model.tidied.clear()
    await archivist._services.capture.reprocess(vault_path=path, user_hint="", sender_mxid=MARGE)
    return list(archivist.model.tidied)


def has_the_flyers_facts(text: str) -> bool:
    """Whether the card shows a summary with the flyer's dates among its facts."""
    _summary, facts = read_briefing(text)
    return "> [!summary]" in text and any("7 March" in fact for fact in facts)


async def test_a_refile_of_a_group_with_a_flyer_keeps_the_clean_version_and_the_summary(archivist, memory):
    """Given the kite words and the flyer, when the card is filed again,
    then the model tidies the words alone again, and the card keeps the
    clean version first and the flyer's facts after it."""
    path, _text = await a_kite_group(archivist, memory, pdf_event("$f1", T0 + MINUTE))

    assert await refiled(archivist, path) == [KITE]
    text = memory.text(path)
    assert has_the_flyers_facts(text)
    assert text.index(f"Noted: {KITE}") < text.index("> [!summary]")


async def test_a_group_whose_only_words_are_a_files_caption_is_summed_up(archivist, memory):
    """Given a flyer whose caption holds Marge's words and a photo, when
    the group is filed and filed again, then the model tidies nothing
    either time, because the caption is read with the file, and the card
    keeps the summary and the flyer's facts."""
    archivist.model.facts, archivist.model.cleans = True, True
    archivist._download_media = flyer
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await send_group(archivist, room, captioned_pdf("$f1", T0, KITE), photo("$p2", MARGE, T0 + MINUTE))
    [path] = files_in(memory, QUILT_NOTES)

    assert archivist.model.tidied == []
    assert has_the_flyers_facts(memory.text(path))
    assert await refiled(archivist, path) == []
    assert has_the_flyers_facts(memory.text(path))


async def test_typed_words_and_a_captioned_flyer_are_tidied_alike_when_filed_again(archivist, memory):
    """Given the kite words and a flyer with the caption "The flyer", then
    the first filing and the refile tidy the typed words alone, and the
    card keeps the summary."""
    path, _text = await a_kite_group(archivist, memory, captioned_pdf("$f1", T0 + MINUTE, "The flyer"))

    assert archivist.model.tidied == [KITE]
    assert await refiled(archivist, path) == [KITE]
    assert has_the_flyers_facts(memory.text(path))


async def test_a_voice_message_and_a_flyer_are_tidied_alike_when_filed_again(archivist, memory):
    """Given a voice message about the kite and the flyer, then the first
    filing and the refile tidy the transcript alone, and the card keeps
    the summary."""
    archivist.model.facts, archivist.model.cleans = True, True
    archivist._download_media = flyer
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, spoken("$v1", KITE, T0))
    await archivist._on_file(room, pdf_event("$f1", T0 + MINUTE))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))
    [path] = files_in(memory, QUILT_NOTES)

    assert archivist.model.tidied == [KITE]
    assert await refiled(archivist, path) == [KITE]
    assert has_the_flyers_facts(memory.text(path))
