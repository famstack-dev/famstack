"""archivist_reactions: what a person's emoji on a message asks the archivist to do.

    reactions = ArchivistReactions(bot, captures=captures, documents=documents,
                                   sources=sources)
    handler = reactions.handlers().get("📌")
    await handler(room, reaction_event, target_event, target_id)

A reaction is a gesture on one message:

    🔖 📌   keep this message: the capture the room would make, on demand
    📎 📄   file this email (a source card) with its attachments as one document
    🔁 🔄   do the work on this message again, after a failure

The bot's `_on_reaction` ignores bots, normalizes the emoji, fetches the
reacted message once and hands it to the handler here. Each handler
decides whether the target is valid (a bookmark of a bot's message is
not). A reaction can replay, so a repeat must change nothing: a capture
dedups on the target event id, Paperless on the content.

To add a gesture, add one entry to `handlers` and write its method.
"""

from __future__ import annotations

from stack.bot import EYES
from stack.cards.sources import time_of_ms
from stack.message_groups.links import first_url

from .archivist_documents import SUPPORTED_MSGTYPES
from .source_archive import build_source_pdf
from .text_utils import is_just_url

__all__ = ["ArchivistReactions"]


class ArchivistReactions:
    """The reaction handlers, keyed by emoji.

        sorted(reactions.handlers())   # ['📄', '📌', '📎', '🔁', '🔄', '🔖']
    """

    def __init__(self, bot, *, captures, documents, sources):
        self._bot = bot
        self._captures = captures
        self._documents = documents
        self._sources = sources

    # ── Reactions ────────────────────────────────────────────────────────

    def handlers(self) -> dict:
        """The handler for each normalized emoji; the dispatcher needs no other list."""
        return {
            "🔖": self.bookmark,
            "📌": self.bookmark,
            "📎": self.archive_source,
            "📄": self.archive_source,
            "🔁": self.retry,
            "🔄": self.retry,
        }


    async def bookmark(self, room, event, target, target_id) -> None:
        """🔖 / 📌: capture the reacted message, as auto mode would on demand.

        This is the only capture path in a `!config process react` room. A
        bot message is never bookmarked. The author of the message is the
        capture's author, not the reactor, and the capture is keyed on the
        target event id, so a replay or a second reactor adds nothing.
        """
        if self._bot.is_bot_user(getattr(target, "sender", "")):
            return
        body = (getattr(target, "body", "") or "").strip()
        if not body:
            # A file upload has no text to capture.
            return
        author = target.sender
        ctx = await self._bot._message_context(room)
        if is_just_url(body):
            await self._captures.capture_url(
                room.room_id, body, author, target_id, ctx=ctx,
                capture_id=target_id,
            )
        elif (embedded_url := first_url(body)) is not None:
            hint = body.replace(embedded_url, "", 1).strip(" \t\n\r:.,;!?—-")
            await self._captures.capture_url(
                room.room_id, embedded_url, author, target_id, ctx=ctx,
                capture_id=target_id, user_hint=hint or None,
            )
        else:
            await self._captures.capture_text(
                room.room_id, body, author, target_id, ctx=ctx,
                capture_id=target_id,
                sent_at=time_of_ms(getattr(target, "server_timestamp", 0)),
            )


    async def archive_source(self, room, event, target, target_id) -> None:
        """📎 / 📄: file a `dev.famstack.source` card as one Paperless document.

        Page one is the header the producing bot rendered plus the card's
        verbatim content, then each attachment threaded under the card. The
        card's `source` value becomes a tag and the header becomes a
        Paperless note, so full-text search finds the sender and subject.
        Only the generic source contract is read, never the producer's own
        fields. A message that is not a source card is ignored. A repeat is
        caught by Paperless's duplicate detection.
        """
        content = (getattr(target, "source", {}) or {}).get("content", {}) or {}
        source = content.get(self._bot.SOURCE_KEY)
        if not isinstance(source, dict):
            return
        header = (content.get("body") or "").strip()
        body = (source.get("raw_content") or "").strip()
        source_type = (source.get("source") or "").strip() or "source"
        if not header and not body:
            return

        await self._bot._react(room.room_id, target_id, EYES)
        await self._bot._set_typing(room.room_id, on=True)
        attachments = await self._sources.collect_attachments(room.room_id, target_id)
        pdf = build_source_pdf(header, body, attachments)

        title_hint = next(
            (ln.strip("# *_>-\t ") for ln in header.splitlines()
             if ln.strip("# *_>-\t ")),
            source_type,
        )
        safe = "".join(
            ch if ch.isalnum() or ch in " .-_" else "_" for ch in title_hint
        ).strip()
        filename = f"{(safe[:80] or source_type)}.pdf"
        await self._documents.file(
            room.room_id, filename, title_hint[:120] or source_type, pdf,
            ctx=await self._bot._message_context(room),
            reply_to=target_id, date_filed=source.get("captured_at") or None,
            submitter_mxid=event.sender, user_hint=title_hint or None,
            extra_tags=[source_type], note_prefix=header or None,
        )


    async def retry(self, room, event, target, target_id) -> None:
        """🔁 / 🔄: run the filing of a failed message again.

        A source card goes to `archive_source`, a file or photo to the
        bot's `_on_file`. Any other message is ignored. Paperless dedups on
        content, so retrying a filing that succeeded makes no second copy.
        """
        content = (getattr(target, "source", {}) or {}).get("content", {}) or {}
        if isinstance(content.get(self._bot.SOURCE_KEY), dict):
            await self.archive_source(room, event, target, target_id)
        elif content.get("msgtype") in SUPPORTED_MSGTYPES:
            await self._bot._on_file(room, target)
