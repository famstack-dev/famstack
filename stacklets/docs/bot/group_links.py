"""group_links: the links in a person's group of messages, and the words sent with them.

    link_of("Binding corners video: https://quilts.example/binding")
    # Link(url="https://quilts.example/binding", hint="Binding corners video")
    links_of(messages)          # [Link(event_id="$k1", url=..., hint=...), ...]
    only_links(messages, 4)     # True: links and fewer than 4 other words
    without_links("see https://quilts.example/binding")   # "see"

What is it?
    In a topic room a link joins its sender's group (`topic_collector`),
    as a photo or a line does. When the group closes, each link is kept
    as the topic's bookmark, and the note of the group lists it. This
    module finds those links in the collector's records, and decides
    whether a group is nothing but links and framing words, so it needs
    no note of its own.

Why are the words beside a link its hint?
    A person often says more about a link than the page does ("video for
    the binding"). Those words are the hint the classifier reads for the
    bookmark's title and summary, as for a link sent outside a group.

What does it not do?
    No I/O. Fetching the page and filing the bookmark is the capture
    pipeline's; the archivist calls it for each link this module names.
    Only text messages are read: a link in a caption or a transcript is
    part of that message, not a bookmark.
"""

from __future__ import annotations

from dataclasses import dataclass

from stack.cards.to_read import URL_IN_TEXT, first_url
from stack.message_groups import is_close_marker

# Fewer words than this, and no photo, voice message, file or link, is chat
# ("ok", "👍", "see you later"), not something to keep.
MIN_WORDS = 4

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


def links_of(messages: list[dict]) -> list[Link]:
    """The links of a group's text messages, one per message, in order.

    `messages` are the collector's records (`topic_waits.held_message`)."""
    found = []
    for message in messages:
        if message["kind"] != "text":
            continue
        if (link := link_of(message.get("body", ""))) is not None:
            found.append(Link(message["event_id"], link.url, link.hint))
    return found


def without_links(text: str) -> str:
    """`text` with every link cut out, and the framing left at its ends."""
    return " ".join(URL_IN_TEXT.sub(" ", text).split()).strip(_FRAMING)


def only_links(messages: list[dict], min_words: int) -> bool:
    """True when a group is only text, holds a link, and has fewer than
    `min_words` words besides its links and the close marker.

    Such a group ("https://…", "and this one https://…") says nothing a
    note would keep, so only its bookmarks are filed."""
    if not links_of(messages) or any(m["kind"] != "text" for m in messages):
        return False
    words = sum(len(without_links(m.get("body", "")).split()) for m in messages
                if not is_close_marker(m.get("body", "")))
    return words < min_words
