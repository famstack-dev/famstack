"""to_read: the links a note lists to read, derived from its sources.

    links_to_read([Source(ORIGINAL, "marge", t, "chat", "text", "$k1",
                          quote="Binding video: https://quilts.example/binding")])
    # ["https://quilts.example/binding"]
    render_to_read(["https://quilts.example/binding"])
    # "## To read\\n\\n- <https://quilts.example/binding>"

What is it?
    A person can send a link together with photos and lines about one
    thing. The link is filed as a bookmark of its own, and the note of
    the messages lists it under `## To read`, between the note's text and
    its `## Sources`.

Why is the list derived from the sources?
    A note is rebuilt from its sources (ADR-018). A list written once at
    filing would be lost, or kept stale, by the first rebuild. Read from
    the original text messages each time the card is rendered, it is the
    same on every rebuild.

What does it not do?
    It does not file the bookmark: the capture pipeline does that, with
    the link as the bookmark's identity. Only an original text message
    counts, and only its first link, as the archivist files one bookmark
    per message. A link in a reply, a caption or a file's text is not
    listed.

Debt: the list holds the first link of every original text source, also
one that has no bookmark, such as a link in a note filed outside a topic
room's group. Trigger: a note whose listed link has no bookmark.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .sources import ORIGINAL, TO_READ_HEADING, Source

# A URL inside running text. Trailing punctuation that closes a sentence
# or a bracket is not part of it ("see https://example.com.").
URL_IN_TEXT = re.compile(
    r"https?://[^\s<>\"'\]]+[^\s<>\"'\]\.,;:!?\)]+", re.IGNORECASE,
)


def first_url(text: str) -> str | None:
    """The first URL in `text`, or None.

        first_url("see https://example.com/a?q=1 for details")   # "https://example.com/a?q=1"
        first_url("https://example.com.")                         # "https://example.com"
    """
    match = URL_IN_TEXT.search(text)
    return match.group(0) if match else None


def links_to_read(sources: Sequence[Source]) -> list[str]:
    """The first link of each original text source, in order, each once."""
    links: list[str] = []
    for source in sources:
        if source.role != ORIGINAL or source.kind != "text":
            continue
        if (url := first_url(source.quote)) is not None and url not in links:
            links.append(url)
    return links


def render_to_read(links: Sequence[str]) -> str:
    """The `## To read` section, one list item per link; "" for no link."""
    if not links:
        return ""
    return "\n".join([TO_READ_HEADING, "", *(f"- <{url}>" for url in links)])
