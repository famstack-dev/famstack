"""topic_room.desk: the archivist's `Desk`, which files a topic room's group through Matrix and the capture pipeline.

    done = await file_topic_group(bot, "!quilt:simpson", messages)  # False: try again later
    sign = await sign_collecting(bot, "!quilt:simpson", first)     # 📥 on a waiting group
    await lift_sign(bot, "!quilt:simpson", sign)

What is it?
    `file_group` (`filing.py`) says in which order a group is filed. This
    module does each step for the archivist:

    | Step        | What it does                                                        |
    |-------------|---------------------------------------------------------------------|
    | `file_single` | files one message as outside a group, with its reply              |
    | `bookmark`  | files a link through the capture pipeline, with no notice           |
    | `part`      | downloads an upload and keeps it in the media archive               |
    | `file_note` | files the note of the group's parts in the room's topic             |
    | `announce`  | sets ✅ on the first message and posts the one filed notice         |

    A desk is opened for one group: one room, one sender. It asks for the
    room's topic binding once, on the first step that files something, so
    a group of only links never asks for it.

    `file_topic_group` opens the desk for a group and files it through
    `file_group`. The collector calls it for each closed group.

    `sign_collecting` and `lift_sign` set and remove the 📥 that shows a
    group is being collected. The collector calls them.

Why is the notice looked up in the room?
    A stop between the filing and the notice files the group again, and
    the filing finds the card on file. The room never gets a second
    notice, because the room's own history says whether the notice is
    there already (`stack.matrix.messages.posted_for`). A read that fails posts the
    notice anyway, because a second notice is better than none.

Debt: a group of a topic room that is filed again fetches and classifies
each of its links again. A group of only links posts its notices again
after a stop between two of them. Both happen because nothing remembers
which bookmarks of a group are filed. Trigger: a group that stays in back-off
for a day, or a second report of a repeated notice. The fix is to
remember which bookmarks of a group are filed.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Callable

from loguru import logger

from stack.bot import CHECK, RoomContext
from stack.cards.sources import time_of_ms
from stack.filing.group_note import Part
from stack.filing.vocabulary import RoomView
from stack.matrix.messages import posted_for
from stack.message_groups.counts import counts_of, event_ids_of
from stack.message_groups.held import HeldMessage
from stack.message_groups.links import Link, links_of

from ..archivist_captures import NO_MENTIONS, NOT_WRITTEN, ArchivistCaptures, guess_mime
from ..capture_pipeline import CaptureOutcome
from .filing import file_group
from .notice import entry_link, filed_notice

if TYPE_CHECKING:
    from ..archivist_services import ArchivistServices

__all__ = ["ArchivistDesk", "WAITING", "file_topic_group", "lift_sign", "sign_collecting"]

# How many of the bot's latest messages a room is searched for the notice
# of a filed group. A notice that is older than this was posted long ago.
NOTICE_LOOKBACK = 50

# Capture statuses after which a step of a group stops: nothing was written.
_NOT_FILED = ("extract_failed", "no_mirror", *NOT_WRITTEN)


class ArchivistDesk:
    """Files one group of one sender in one topic room, step by step (`filing.Desk`).

        desk = await ArchivistDesk.open(bot, room_id, "@marge:simpson", rooms=rooms,
                                        services=lambda: services, captures=captures)
        await desk.bookmark(Link("$k1", "https://quilts.example/binding", "video"))
    """

    def __init__(self, bot, room, sender: str, ctx: RoomContext, *, rooms,
                 services: Callable[[], "ArchivistServices"], captures: ArchivistCaptures):
        self._bot = bot
        self._room = room
        self._sender = sender
        self._ctx = ctx
        self._rooms = rooms
        self._services = services
        self._captures = captures
        self._binding_read = False
        self._binding = None

    @classmethod
    async def open(cls, bot, room_id: str, sender: str, *, rooms,
                   services: Callable[[], "ArchivistServices"],
                   captures: ArchivistCaptures) -> "ArchivistDesk | None":
        """A desk for `sender`'s group in the room. None when the bot is not in the room."""
        room = rooms.room_by_id(room_id)
        if room is None:
            return None
        ctx = await bot._message_context(room)
        return cls(bot, room, sender, ctx, rooms=rooms, services=services, captures=captures)

    # ── The steps ────────────────────────────────────────────────────────

    async def file_single(self, message: HeldMessage) -> bool:
        """File one message as outside a group, with its reply. False when its upload cannot be downloaded."""
        room_id, event_id = self._room.room_id, message.event_id
        if links := links_of([message]):
            for link in links:
                await self._captures.capture_url(room_id, link.url, self._sender, event_id,
                                                 ctx=self._ctx, capture_id=event_id, user_hint=link.hint)
            return True
        if message.kind not in ("image", "file"):
            await self._captures.capture_text(
                room_id, message.body, self._sender, event_id, ctx=self._ctx, capture_id=event_id,
                transcribed=message.kind == "voice", sent_at=time_of_ms(message.ts),
                caption=message.caption)
            return True
        if not (data := await self._bot._download_media(message.url)):
            return False
        mime = message.mime or guess_mime(message.filename, "m." + message.kind)
        await self._captures.capture_binary(
            ctx=self._ctx, room_id=room_id, file_data=data, mime=mime, filename=message.filename or "",
            source_uri=message.url, sender_mxid=self._sender, capture_id=event_id, reply_to=event_id,
            caption=message.caption, captured_ts=message.ts)
        return True

    async def bookmark(self, link: Link) -> bool:
        """File one link as a bookmark without a reply, as outside a group. True when filed or on file."""
        outcome = await self._captures.capture_url(
            self._room.room_id, link.url, self._sender, link.event_id, ctx=self._ctx,
            capture_id=link.event_id, user_hint=link.hint, quiet=True)
        if outcome.status in _NOT_FILED:
            logger.warning("[archivist] link {} of a topic group in {} not filed: {}",
                           link.event_id, self._room.room_id, outcome.status)
            return False
        return True

    async def part(self, message: HeldMessage) -> Part | None:
        """One held message as a part of its note. None when its upload
        cannot be downloaded. An upload is kept in the media archive."""
        sent_at = time_of_ms(message.ts)
        if message.kind not in ("image", "file"):
            return Part(message.event_id, message.kind, text=message.body, sent_at=sent_at,
                        caption=message.caption)
        data = await self._bot._download_media(message.url)
        if not data:
            return None
        mime = message.mime or guess_mime(message.filename, "m." + message.kind)
        kept = await asyncio.to_thread(
            self._captures.keep_original, file_data=data, mime=mime, filename=message.filename,
            event_id=message.event_id, room_id=self._room.room_id, sender_mxid=message.sender,
            ts_ms=message.ts)
        return Part(message.event_id, "image" if mime.startswith("image/") else "file",
                    sent_at=sent_at, caption=message.caption, file_data=data, mime=mime,
                    filename=message.filename, source_uri=message.url, kept_media=kept)

    async def file_note(self, parts: list[Part]) -> CaptureOutcome | None:
        """File the group's note in the room's topic. None when it wrote nothing."""
        binding = await self._topic()
        outcome = await self._services().capture.capture_group(
            parts=parts, sender_mxid=self._sender,
            seed_topics=binding.seed_topics if binding else None,
            bucket=binding.bucket if binding else None,
            write_in=self._rooms.write_in(self._ctx), read_in=self._rooms.scope_bucket(self._room),
        )
        if outcome.status in _NOT_FILED:
            logger.warning("[archivist] topic group {} in {} not filed: {}",
                           parts[0].event_id, self._room.room_id, outcome.status)
            return None
        return outcome

    async def announce(self, outcome: CaptureOutcome, messages: list[HeldMessage]) -> None:
        """Mark a filed group with ✅ and post the one filed notice.

        The notice answers the group's first message and carries the
        filing's envelope with the id of every message of the entry. None
        is posted for an empty group, or when the room holds the notice
        already. The collector lifts the 📥 when this returns."""
        room_id, first = self._room.room_id, messages[0].event_id
        if outcome.status == "empty":
            return
        await self._bot._react(room_id, first, CHECK)
        ids = event_ids_of(messages)
        if await self._notice_posted(ids):
            return
        binding = await self._topic()
        classification = outcome.classification
        data = (outcome.envelope or {}).get("data") or {}
        counts = counts_of(messages, todos=len(classification.get("action_items") or []))
        body, html = filed_notice(
            self._bot.t, title=classification.get("title") or "", counts=counts,
            topic=binding.display_name if binding else "",
            link=entry_link(binding, data.get("card_id", ""), self._bot.link_base_url))
        services = self._services()
        view = RoomView.between(services.vault, outcome.vault_path or "",
                                language=services.vault.language,
                                room=self._rooms.scope_bucket(self._room))
        metadata = {**NO_MENTIONS}
        if outcome.envelope:
            envelope = view.event(outcome.envelope)
            metadata["dev.famstack.event"] = {
                **envelope, "data": {**(envelope.get("data") or {}), "event_ids": ids}}
        await self._bot._answer(room_id, body, first, metadata=metadata, html=html)

    # ── Helpers ──────────────────────────────────────────────────────────

    async def _topic(self):
        """The room's topic binding for the sender, asked once per desk."""
        if not self._binding_read:
            self._binding = await self._rooms.topic_binding(self._room, self._sender)
            self._binding_read = True
        return self._binding

    async def _notice_posted(self, event_ids: list[str]) -> bool:
        """Whether the room holds the notice of an entry with these messages.

        One page of the bot's own messages, filtered by the homeserver. A
        read that fails answers False: a second notice is better than none."""
        room_id = self._room.room_id
        try:
            resp = await self._bot._client.room_messages(
                room_id, limit=NOTICE_LOOKBACK,
                message_filter={"senders": [self._bot.user_id], "types": ["m.room.message"]})
        except Exception as e:
            logger.warning("[archivist] notice lookup failed for {}: {}", room_id, e)
            return False
        return posted_for(getattr(resp, "chunk", None) or [], event_ids)


# ── Filing a closed group ────────────────────────────────────────────────


async def file_topic_group(bot, room_id: str, messages: list[HeldMessage]) -> bool:
    """File one closed group of a topic room through the bot's desk.

    False when the bot is not in the room or a step failed, because the
    collector then tries the group again later.

        done = await file_topic_group(bot, "!quilt:simpson", [line, photo, end])
    """
    desk = await ArchivistDesk.open(bot, room_id, messages[0].sender, rooms=bot._rooms,
                                    services=lambda: bot._services, captures=bot._captures)
    return desk is not None and await file_group(messages, desk)


# ── The sign of a waiting group ──────────────────────────────────────────

# The reaction on the first message of a group that waits for its window.
# It is not 👀, which says the bot is working on a message now; a group
# can wait up to 30 minutes.
WAITING = "\U0001F4E5"


async def sign_collecting(bot, room_id: str, message: HeldMessage) -> str | None:
    """Show that a group is being collected: 📥 on its first message.

    Returns the reaction's id, which the collector keeps with the message
    and removes with `lift_sign`. It is not a 👀: the bot remembers a 👀 by
    message and replaces it with its result, and a waiting group is not
    work in progress.

        sign = await sign_collecting(bot, "!quilt:simpson", first)   # "$r1"
    """
    sign = await bot._react(room_id, message.event_id, WAITING)
    return sign


async def lift_sign(bot, room_id: str, sign: str | None) -> None:
    """Remove the 📥 that `sign_collecting` set."""
    await bot._unreact(room_id, sign)
