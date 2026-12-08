"""A topic's entry shows the person's own words when the card has none of its own.

When the model reads the messages of a note and finds nothing to tidy,
the card keeps no text of its own: the words are only under its sources.
The entry then shows those messages in place, as the card's page does,
and its fold holds nothing a second time. An entry with a text of its
own keeps its fold, which the stream's tests cover.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)
from __future__ import annotations

import json

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import ENTRY_MEDIA, PEOPLE, VISIT_PHOTOS

from .test_topic_page_stream import (BINDING, FILED, _bookmark, _source, _topic, host, inside,  # noqa: F401  (fixtures)
                                     marge, tools)

TOPIC = "topic-beans"
WORDS = "The soil is ready for the beans."
CAPTION = "Rows one to three"


def _plain_note() -> dict[str, str]:
    """A note whose card holds no text of its own: words, a photo with a
    caption, a link and a dash, only as sources."""
    quotes = [WORDS, f"![[/media/{VISIT_PHOTOS[0]}]]\n> {CAPTION}", f"A trellis plan {BINDING}", "--"]
    shown = "\n\n".join(f"> {q}" for q in quotes)
    card = ("---\ntype: note\ncard_id: note-plain\ntitle: Bean rows\ndate: \"2026-09-04\"\n"
            f"persons:\n  - marge\nfiled_by: marge\n---\n\n# Bean rows\n\n## Sources\n\n{shown}\n")
    side = {"card_id": "note-plain", "filed_by": "marge",
            "sources": [_source(n, kind) for n, kind in enumerate(["text", "image", "text", "text"])]}
    return {"marge/beans/notes/plain.md": card, "marge/beans/notes/plain.json": json.dumps(side)}


@pytest.fixture
def memory(tmp_path):
    files = dict(PEOPLE) | _topic("marge/beans", TOPIC, "Bean patch") | _plain_note()
    files |= _bookmark("marge/beans", "trellis", "Trellis guide", "2026-09-04", BINDING, "$g2")
    with running_memory(tmp_path, files, seeded_at="2026-09-01T10:00:00", seeded_as="capture: seeded") as running:
        for path, (data, record) in ENTRY_MEDIA.items():
            running.keeps_file(path, data, **record)
        yield running


def _whole(page, card_id: str) -> str:
    """The HTML of one entry, its fold included."""
    html = page.body
    start = html.index(f'data-entry="{card_id}"')
    end = html.find('data-entry="', start + 1)
    return html[start:end if end != -1 else len(html)]


def test_an_entry_with_no_text_of_its_own_shows_the_persons_words_in_place(tools):
    """Given a note whose card has no text of its own, only words, a photo
    with a caption, a link and a dash as sources, when the topic page opens,
    then its entry shows the words above the photo, once, and has no fold."""
    page = marge(tools, TOPIC)

    above = inside(page, "note-plain")
    assert WORDS in above and CAPTION in above
    assert above.index(WORDS) < above.index(CAPTION)
    whole = _whole(page, "note-plain")
    assert whole.count(WORDS) == 1 and whole.count(CAPTION) == 1
    assert "entry-messages" not in whole
