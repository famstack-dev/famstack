"""A long mail shows its start in the room, and its card holds the whole text.

Each test polls a made-up IMAP folder with the mail bot. It then looks at the
mail's card and at the text in the thread under it.
"""

from __future__ import annotations

import pytest

from tests.unit.mail.imap_folder import ImapFolder, mail

ON_THE_CARD = {"en": "Whole email on the card", "de": "Ganze E-Mail auf der Karte"}
SENTENCE = "The school trip to Capital City starts at the main gate. "
PREVIEW = 1500


async def _delivered(polled, body: str) -> tuple[str, str]:
    """The filed text and the text in the thread of a mail with `body`."""
    bot, room = polled(ImapFolder({1: mail(body=body)}))
    await bot._poll_once()
    card, thread = room.sent
    return card["dev.famstack.source"]["raw_content"], thread["body"]


def _start_and_line(shown: str) -> tuple[str, str]:
    start, _, line = shown.rpartition("\n\n")
    return start, line


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "de"])
async def test_a_long_mail_shows_its_start_and_names_the_card(polled, monkeypatch, language):
    """Given a mail of 8,000 characters, then the thread shows its start. It
    ends with a sentence. A line below names the card. The filed text is the
    whole mail."""
    monkeypatch.setenv("LANGUAGE", language)
    text = (SENTENCE * 200)[:8000].strip()

    filed, shown = await _delivered(polled, text)

    assert filed == text
    start, line = _start_and_line(shown)
    assert ON_THE_CARD[language] in line
    assert text.startswith(start) and start.endswith("gate.")
    assert PREVIEW // 2 <= len(start) <= PREVIEW


@pytest.mark.asyncio
@pytest.mark.parametrize("length", [300, PREVIEW])
async def test_a_mail_up_to_the_preview_length_is_shown_whole(polled, length):
    """Given a mail that is not longer than the preview, then the thread shows
    the whole text without a line."""
    text = (SENTENCE * 40)[:length - 1] + "."

    assert await _delivered(polled, text) == (text, text)


@pytest.mark.asyncio
async def test_a_mail_too_long_for_its_card_names_the_email_app(polled):
    """Given a mail over 30,000 bytes, then its card is cut as well. Neither
    the card nor the thread says that the card holds the whole mail."""
    filed, shown = await _delivered(polled, SENTENCE * 800)

    assert len(filed) > 20_000
    start, line = _start_and_line(shown)
    assert line == _start_and_line(filed)[1]
    assert "email app" in line and len(start) <= PREVIEW


@pytest.mark.asyncio
@pytest.mark.parametrize("body, end", [
    ("a. " * 400 + "\n\n" + "b. " * 400, "a."),
    ("We meet in the gym. " * 50 + "Not on 12. March " * 200, "gym."),
    ("- milk\n" * 1000, "- milk"),
    ("word " * 1000, "word"),
], ids=["paragraph", "day with a period", "list", "no sentences"])
async def test_the_start_ends_where_a_reader_pauses(polled, body, end):
    """Given a long mail, then its start ends at a paragraph. Failing that it
    ends at a sentence, a line or a word. The period of a German date ends no sentence."""
    _, shown = await _delivered(polled, body)

    start, _ = _start_and_line(shown)
    assert start.endswith(end) and len(start) <= PREVIEW
    assert start.split()[-1] == end.split()[-1]


@pytest.mark.asyncio
async def test_a_text_without_a_break_is_cut_at_the_limit(polled):
    """Given a long mail with no space in it, then the start is still short."""
    _, shown = await _delivered(polled, "x" * 5000)

    assert _start_and_line(shown)[0] == "x" * PREVIEW


@pytest.mark.asyncio
async def test_a_short_table_with_long_html_still_reaches_the_thread(polled):
    """Given a wide table under the preview length whose HTML is larger than a
    message. Then the thread shows less of it and names the card."""
    table = "|" * 401 + "\n" + "|-" * 400 + "|\n" + "|a|\n" * 60

    _, shown = await _delivered(polled, table)

    assert len(table) < PREVIEW
    assert ON_THE_CARD["en"] in shown
