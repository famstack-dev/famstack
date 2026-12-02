"""counts: what a filed group of messages holds, counted by kind.

    counts_of(messages, todos=2)   # Counts(messages=6, photos=2, files=0, links=1, todos=2)
    event_ids_of(messages)         # ["$a", "$b", ...]

What is it?
    When a group is filed, the room that filed it tells the person what
    the entry holds: how many messages, photos, files, links and to-dos.
    This module counts them from the held messages. The words of that
    notice belong to the room that posts it.

Why are the event ids here?
    The notice of a filed group lists the event ids of its messages, which
    are also the entry's sources. They are the one key that tells whether
    a notice for these messages was posted already.
"""

from __future__ import annotations

from dataclasses import dataclass

from .held import HeldMessage
from .links import links_of

__all__ = ["Counts", "counts_of", "event_ids_of"]


@dataclass(frozen=True)
class Counts:
    """What a filed group holds. A link is counted once, in `links`,
    beside the message that carried it.

        Counts(messages=3, photos=1)   # 3 messages, 1 photo, nothing else
    """

    messages: int = 0
    photos: int = 0
    files: int = 0
    links: int = 0
    todos: int = 0


def counts_of(messages: list[HeldMessage], *, todos: int) -> Counts:
    """The counts of a group's held messages.

    Texts and voice messages are messages, an upload is a photo or a file.
    `todos` is what the classifier found, which this module does not read.

        counts_of([HeldMessage("$a", "@marge:simpson", 1700000000000, "text", "hi"),
                   HeldMessage("$b", "@marge:simpson", 1700000060000, "image")], todos=1)
        # Counts(messages=1, photos=1, files=0, links=0, todos=1)
    """
    kinds = [m.kind for m in messages]
    return Counts(
        messages=sum(kind in ("text", "voice") for kind in kinds),
        photos=kinds.count("image"), files=kinds.count("file"),
        links=len(links_of(messages)), todos=todos,
    )


def event_ids_of(messages: list[HeldMessage]) -> list[str]:
    """The event id of every message of the entry, in order."""
    return [m.event_id for m in messages]
