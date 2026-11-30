"""topic_notices: the notice a topic room gets when a group of messages is filed.

    counts = counts_of(messages, todos=2)
    body, html = filed_notice(bot.t, title="Binding corners", counts=counts,
                              topic="Quilt for Lisa", link="https://home/go/topic/marge/quilt#note-1")
    # Filed: **Binding corners** · 6 messages, 2 photos, 1 link, 2 to-dos
    # [Open in Quilt for Lisa ›](https://home/go/topic/marge/quilt#note-1)
    # Reply in this thread to correct or add.

What is it?
    While a person's group is open the room shows only a 👀 on its first
    message (set by the archivist through the collector). When the group
    is filed, the 👀 goes and this one notice says what was filed: the
    entry's title, how many messages, photos, files, links and to-dos it
    holds, a link to the topic page at the entry, and where to correct it.

Why does the envelope list every event id?
    The notice answers the group's first message and carries the
    `capture.filed` envelope, so a reply in its thread corrects the entry.
    A stop between the write and the notice files the group again, and the
    filing then finds the card on file. `posted_for` tells from the room's
    own history whether a notice for these messages is there already, so
    the room never gets a second one. The ids are the messages' event ids,
    which are also the entry's sources.

This module only counts and words. The words are in the archivist's
message catalogue (`topic_notice_*`, `topic_count_*`), because the room's
language is the stack's. Posting, reactions and the history read belong to
`ArchivistCaptures`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from stack.matrix.html import matrix_html

from .group_links import links_of

__all__ = ["Counts", "counts_of", "event_ids_of", "filed_notice", "posted_for"]

# The parts of a count line, in the order the notice shows them.
PARTS = ("messages", "photos", "files", "links", "todos")


@dataclass(frozen=True)
class Counts:
    """What a filed group holds. A link is counted once, in `links`,
    beside the message that carried it."""

    messages: int = 0
    photos: int = 0
    files: int = 0
    links: int = 0
    todos: int = 0


def counts_of(messages: list[dict], *, todos: int) -> Counts:
    """The counts of a group's held messages (`topic_collector.held_message`).

    Texts and voice messages are messages; an upload is a photo or a file.
    `todos` is what the classifier found, which this module does not read.

        counts_of([{"kind": "text", "body": "hi", "event_id": "$a"},
                   {"kind": "image", "event_id": "$b"}], todos=1)
        # Counts(messages=1, photos=1, files=0, links=0, todos=1)
    """
    kinds = [m["kind"] for m in messages]
    return Counts(
        messages=sum(kind in ("text", "voice") for kind in kinds),
        photos=kinds.count("image"), files=kinds.count("file"),
        links=len(links_of(messages)), todos=todos,
    )


def event_ids_of(messages: list[dict]) -> list[str]:
    """The event id of every message of the entry, in order."""
    return [m["event_id"] for m in messages]


def filed_notice(t: Callable[..., str], *, title: str, counts: Counts, topic: str,
                 link: str) -> tuple[str, str]:
    """The notice as `(plain body, html)`; `t` is the bot's message catalogue.

    With no `link` (the home address is not known yet) the notice has no
    "Open in" line. A count that is 0 is left out of the line."""
    line = t("topic_notice_filed", title=title, counts=_counts_line(t, counts))
    lines = [line]
    if link:
        lines.append(t("topic_notice_open", topic=topic, link=link))
    lines.append(t("topic_notice_hint"))
    body = "\n\n".join(lines)
    return body, matrix_html(body)


def posted_for(events: Iterable, event_ids: list[str]) -> bool:
    """Whether one of the bot's own `events` is the notice of these messages.

    An event is that notice when the `dev.famstack.event` in its content
    lists exactly these ids. Events without one, and the notices of other
    entries, do not count."""
    wanted = list(event_ids)
    for event in events:
        content = (getattr(event, "source", None) or {}).get("content") or {}
        data = (content.get("dev.famstack.event") or {}).get("data") or {}
        if data.get("event_ids") == wanted:
            return True
    return False


def _counts_line(t: Callable[..., str], counts: Counts) -> str:
    """"6 messages, 2 photos, 1 link", from the parts above 0."""
    shown = []
    for part in PARTS:
        n = getattr(counts, part)
        if n:
            shown.append(t(f"topic_count_{part}_{'one' if n == 1 else 'other'}", n=n))
    return ", ".join(shown)
