"""links: the links in a person's group of messages, and the words sent with them.

    first_url("see https://quilts.example/binding for the corners")   # "https://quilts.example/binding"
    link_of("Binding corners video: https://quilts.example/binding")
    # Link(url="https://quilts.example/binding", hint="Binding corners video")
    links_of(messages)          # [Link(event_id="$k1", url=..., hint=...), ...]
    only_links(messages, 4)     # True: links and fewer than 4 other words
    without_links("see https://quilts.example/binding")   # "see"

What is it?
    A link joins its sender's group (`collector`), as a photo or a line
    does. When the group closes, the room that files it can keep each
    link as a bookmark of its own, and the note of the group lists it.
    This module finds those links in the held messages, and decides
    whether a group is nothing but links and framing words, so it needs
    no note of its own.

Why is the URL pattern here?
    `URL_IN_TEXT` is the one pattern for a link inside running text. The
    group's links, a note's list of links to read (`stack.cards.to_read`)
    and a link pasted into a chat must agree on where a link ends, so
    every caller imports it from here. The framework may not import the
    cards' domain, and the cards may import the framework, so the pattern
    lives on this side.

Why are the words beside a link its hint?
    A person often says more about a link than the page does ("video for
    the binding"). Those words are the hint the classifier reads for the
    bookmark's title and summary, as for a link sent outside a group.

What does it not do?
    No I/O. Fetching the page and filing the bookmark belong to the room
    that files the group, which calls them for each link this module
    names. Only text messages are read: a link in a caption or a transcript is
    part of that message, not a bookmark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .grouping import is_close_marker
from .held import HeldMessage

__all__ = ["URL_IN_TEXT", "Link", "first_url", "link_of", "links_of", "only_links",
           "without_links"]

# A URL inside running text. Trailing punctuation that closes a sentence
# or a bracket is not part of it ("see https://example.com."), while a
# bracket pair inside the address is ("/wiki/Esmeralda_(1883)").
_URL_CHAR = r"[^\s<>\"'\]()]"
_URL_PAIR = r"\(" + _URL_CHAR + r"*\)"
URL_IN_TEXT = re.compile(
    rf"https?://(?:{_URL_CHAR}|{_URL_PAIR})*(?:[^\s<>\"'\]\.,;:!?()]|{_URL_PAIR})",
    re.IGNORECASE,
)

# The characters left around the hint once the link is cut out of a line,
# such as the colon of "Video: <url>".
_FRAMING = " \t\n\r:.,;!?\u2014-"


@dataclass(frozen=True)
class Link:
    """One link sent in a group: the message it came in, the URL, and the
    words sent with it (None when the message is only the link)."""

    event_id: str
    url: str
    hint: str | None


def first_url(text: str) -> str | None:
    """The first URL in `text`, or None.

        first_url("see https://example.com/a?q=1 for details")   # "https://example.com/a?q=1"
        first_url("https://example.com.")                         # "https://example.com"
        first_url("no link here")                                 # None
    """
    match = URL_IN_TEXT.search(text)
    return match.group(0) if match else None


def link_of(text: str) -> Link | None:
    """The first link in `text` and the words around it, or None.

    The event id is empty; `links_of` fills it in for a held message.

        link_of("https://quilts.example/a")        # Link("", "https://quilts.example/a", None)
        link_of("no link here")                    # None
    """
    url = first_url(text)
    if url is None:
        return None
    hint = text.replace(url, "", 1).strip(_FRAMING)
    return Link("", url, hint or None)


def links_of(messages: list[HeldMessage]) -> list[Link]:
    """The links of a group's text messages, one per message, in order.

    `messages` are a group's held messages, in order."""
    found = []
    for message in messages:
        if message.kind != "text":
            continue
        if (link := link_of(message.body)) is not None:
            found.append(Link(message.event_id, link.url, link.hint))
    return found


def without_links(text: str) -> str:
    """`text` with every link cut out, its line breaks kept and the framing left at its ends."""
    return "\n".join(" ".join(URL_IN_TEXT.sub(" ", line).split())
                     for line in text.splitlines()).strip(_FRAMING)


def only_links(messages: list[HeldMessage], min_words: int) -> bool:
    """True when a group is only text, holds a link, and has fewer than
    `min_words` words besides its links and the close marker.

    Such a group ("https://…", "and this one https://…") says nothing a
    note would keep, so only its bookmarks are filed."""
    if not links_of(messages) or any(m.kind != "text" for m in messages):
        return False
    words = sum(len(without_links(m.body).split()) for m in messages
                if not is_close_marker(m.body))
    return words < min_words
