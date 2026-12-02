"""topic_room.filing: how a closed group of a topic room becomes the topic's entry.

    desk = await ArchivistDesk.open(bot, "!quilt:simpson", "@marge:simpson", ...)  # desk.py
    done = await file_group(messages, desk)   # False: the collector tries again later

What is it?
    A person sends a few lines, photos and links to a topic room. The
    collector (`stack.message_groups.collector`) holds them until the
    group closes, then hands the group here. `file_group` holds the rule
    that makes the topic's entry out of it, in this order:

    | The group                               | What is filed                                   |
    |-----------------------------------------|-------------------------------------------------|
    | only links and fewer than 4 other words | each link as a bookmark, with its own notice    |
    | anything else                           | each link as a quiet bookmark, then one note of |
    |                                         | every message, then the group's one notice      |

    For example, "Binding corners video: https://quilts.example/binding",
    a photo of the quilt and "--" file one quiet bookmark, then one note
    with the line, the photo and the link to read, then one notice.

Why a port?
    The rule names the steps, and the `Desk` does them: it reaches Matrix,
    the media archive and the capture pipeline. The archivist's desk is
    `ArchivistDesk` (`desk.py`). The rule reads in one place, because the
    I/O stays at the edge (ports and adapters).

What happens when a step fails?
    Three failures stop the filing: a bookmark that is not filed, an
    upload that cannot be downloaded, a note that wrote nothing. The
    filing then returns False. Nothing
    is announced, and the collector tries the group again later. A bookmark
    filed before the stop is found on file then, because its link is its
    identity.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from stack.filing.group_note import Part
from stack.message_groups.held import HeldMessage
from stack.message_groups.links import Link, links_of, only_links
from stack.message_groups.rules import MIN_WORDS

if TYPE_CHECKING:
    from ..capture_pipeline import CaptureOutcome

__all__ = ["Desk", "file_group"]


class Desk(Protocol):
    """The four steps that file one group, for one room and one sender.

        class Desk:                      # a stand-in for a test
            async def bookmark(self, link, *, quiet): return True
            async def part(self, message): return Part(message.event_id, message.kind)
            async def file_note(self, parts): return outcome
            async def announce(self, outcome, messages): ...
    """

    async def bookmark(self, link: Link, *, quiet: bool) -> bool:
        """File one link as the topic's bookmark. `quiet` posts nothing,
        because the group's notice answers for it. True when the bookmark
        is filed or on file already."""
        ...

    async def part(self, message: HeldMessage) -> Part | None:
        """One message as a part of the note. None when its upload cannot
        be downloaded."""
        ...

    async def file_note(self, parts: list[Part]) -> "CaptureOutcome | None":
        """File the note of the group's parts. None when it wrote nothing."""
        ...

    async def announce(self, outcome: "CaptureOutcome", messages: list[HeldMessage]) -> None:
        """Mark the filed group and post its one notice."""
        ...


async def file_group(messages: list[HeldMessage], desk: Desk) -> bool:
    """File one closed group through `desk`. True when it is done.

    `messages` are the group's held messages, oldest first. A group of
    only links (`only_links`) files each link with its own notice and no
    note. Otherwise the links are filed first, as quiet bookmarks. Then
    the note is filed, and then the one notice is posted. A step that fails returns False before the
    notice. A notice that cannot be sent raises.

        await file_group([line, photo, end], desk)   # True: one note, one notice
    """
    links = links_of(messages)
    if only_links(messages, MIN_WORDS):
        for link in links:
            await desk.bookmark(link, quiet=False)
        return True
    for link in links:
        if not await desk.bookmark(link, quiet=True):
            return False
    parts: list[Part] = []
    for message in messages:
        if (part := await desk.part(message)) is None:
            return False
        parts.append(part)
    if (outcome := await desk.file_note(parts)) is None:
        return False
    await desk.announce(outcome, messages)
    return True
