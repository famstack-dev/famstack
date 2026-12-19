"""archivist_captures: a capture (a link, a text, a file) and its reply.

    captures = ArchivistCaptures(bot, rooms=rooms, services=lambda: services)
    await captures.capture_url(room_id, "https://example.org/zelt", "@marge:simpson",
                               reply_to, ctx=ctx, capture_id=event_id)
    await captures.capture_text(room_id, "Bart braucht neue Schuhe ...", ...)
    await captures.capture_binary(ctx=ctx, room_id=room_id, file_data=pdf, ...)

Every room but the documents room is a capture room. A link becomes a
bookmark card. A pasted text, a voice memo, a photo or a PDF becomes a
note. Each is filed in the room's topic or the sender's own bucket. The
capture pipeline (`capture_pipeline.py`) does the work. This module picks
the bucket from the room, keeps an upload's bytes in the media archive,
and turns the pipeline's `CaptureOutcome` into the reply.

    room ──> bucket (topic binding or scope) ──> CapturePipeline ──> CaptureOutcome
                                                                       │
             ✅/❌ on the message, the card as a reply with its envelope <┘

The reply carries the `capture.filed` or `capture.reclassified` envelope,
so a reply in its thread is a correction (`archivist_corrections.py`).
A card names people, so a reply that shows one mentions nobody
(`NO_MENTIONS`) and shows only the tags the room may read (`RoomView`).

A capture writes nothing to Paperless. The sender is the person a
capture belongs to.
"""

from __future__ import annotations

import asyncio
from typing import Callable
from urllib.parse import urlsplit


from stack import media
from stack.bot import CHECK, CROSS, EYES, RoomContext
from stack.cards.sources import time_of_ms
from stack.filing.vocabulary import RoomView
from stack.links import go_card, public
from stack.matrix.html import matrix_html
from stack.message_groups.held import HeldMessage
from stack.message_groups.links import link_of

from .capture_pipeline import CaptureOutcome
from .email_correction import EMAIL_PROVENANCE_SLUGS
from .notifier import MatrixNotifier, SilentNotifier
from .reasons import why
from .reply_presenter import render_capture_correction_reply, render_capture_reply, with_unknown_people

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .archivist_services import ArchivistServices

__all__ = ["NO_MENTIONS", "ArchivistCaptures", "card_type", "shown_in_chat"]


# Content key for a message that mentions nobody (`m.mentions`, Matrix 1.7).
# Without it Element notifies each person whose display name the text
# contains, and a card names the people it is about.
NO_MENTIONS = {"m.mentions": {}}

# Statuses where the memory wrote nothing. The answer gives the reason and
# shows no card, because the classifier's card does not exist in the memory.
NOT_WRITTEN = ("not_filed", "not_changed", "capture_missing")


class ArchivistCaptures:
    """Files a capture through the capture pipeline and answers in the room.

        captures = ArchivistCaptures(bot, rooms=rooms, services=lambda: services)
        await captures.capture_text(room_id, text, "@lisa:simpson", reply_to, ctx=ctx)
        # 👀, then ✅ and the note's card as a reply in the room
    """

    def __init__(self, bot, *, rooms, services: Callable[[], "ArchivistServices"]):
        self._bot = bot
        self._rooms = rooms
        self._services = services

    # ── Capture by kind ──────────────────────────────────────────────────

    def notifier(self, room_id: str, reply_to: str | None) -> MatrixNotifier:
        """A notifier for this room and thread that reacts 👀 to the source message."""
        async def react(rid: str, eid: str) -> None:
            await self._bot._react(rid, eid, EYES)

        return MatrixNotifier(
            room_id=room_id, reply_to=reply_to, send=self._bot._send, t=self._bot.t,
            react=react,
        )


    async def capture_url(
        self, room_id: str, url: str, sender_mxid: str,
        reply_to: str | None = None, *, ctx: RoomContext,
        capture_id: str | None = None,
        user_hint: str | None = None, quiet: bool = False,
    ) -> CaptureOutcome:
        """Capture the page at `url` in the room's bucket, and reply unless `quiet`.

        `user_hint` is the words that came with the link. Returns the outcome.
        """
        room = self._rooms.room_by_id(room_id)
        binding = await self._rooms.topic_binding(room, sender_mxid)
        outcome = await self._services().capture.capture_url(
            url=url, sender_mxid=sender_mxid,
            notifier=SilentNotifier() if quiet else self.notifier(room_id, reply_to),
            capture_id=capture_id, channel="chat",
            seed_topics=binding.seed_topics if binding else None,
            bucket=binding.bucket if binding else None,
            user_hint=user_hint,
            write_in=self._rooms.write_in(ctx), read_in=self._rooms.scope_bucket(room),
        )
        if not quiet:
            await self.reply(room_id, outcome, reply_to)
        return outcome


    async def capture_text(
        self, room_id: str, text: str, sender_mxid: str,
        reply_to: str | None = None, *, ctx: RoomContext,
        capture_id: str | None = None,
        transcribed: bool = False, caption: str = "", sent_at: str = "",
    ) -> None:
        """Capture `text` as a note in the room's bucket, and reply.

        `transcribed` marks a voice memo, `caption` is what came with the
        message, and `sent_at` is when it was sent.
        """
        # 👀 before the work, as for a link or an upload: classification on
        # a local model takes seconds, and a note would otherwise file in silence.
        if reply_to:
            await self._bot._react(room_id, reply_to, EYES)
        room = self._rooms.room_by_id(room_id)
        binding = await self._rooms.topic_binding(room, sender_mxid)
        outcome = await self._services().capture.capture_text(
            text=text, sender_mxid=sender_mxid,
            capture_id=capture_id, channel="chat",
            seed_topics=binding.seed_topics if binding else None,
            bucket=binding.bucket if binding else None,
            transcribed=transcribed,
            write_in=self._rooms.write_in(ctx), read_in=self._rooms.scope_bucket(room),
            caption=caption, sent_at=sent_at,
        )
        await self.reply(room_id, outcome, reply_to)


    def keep_original(
        self, *, file_data: bytes, mime: str, filename: str,
        event_id: str | None, room_id: str, sender_mxid: str, ts_ms: int,
    ) -> dict | None:
        """Archive the uploaded bytes; return how the entry shows them.

        Blocking: it writes files and may resize an image, so the caller
        hands it to a thread. Bots share one event loop.

        Returns `{"name", "original", "embed"}`, or None when nothing was
        kept: no archive configured, no event id or no writable disk. The
        capture then points at the mxc URL alone. The addresses are site
        paths, which resolve at any page depth.

        Documents are not archived here. Paperless holds their bytes.
        """
        root = media.open_archive()
        if root is None or not event_id:
            return None
        import datetime as _dt
        when = (_dt.datetime.fromtimestamp(ts_ms / 1000, tz=_dt.timezone.utc)
                if ts_ms else _dt.datetime.now(_dt.timezone.utc))
        kind = media.kind_for(mime)
        ext = media.extension_for(filename, mime)
        link = media.keep(
            root, event_id, file_data, ext=ext, when=when, kind=kind,
            source="capture", mime=mime, filename=filename,
            room_id=room_id, sender=sender_mxid,
        )
        if not link:
            return None
        # An image goes on the page as the bounded copy when there is one,
        # because a full-size phone photograph makes a slow page.
        shown = media.derive(root, event_id, ext=ext, when=when, kind=kind)
        return {
            "name": filename,
            "original": link,
            "embed": shown or (link if kind == "image" else ""),
        }


    async def capture_held(
        self, message: HeldMessage, *, ctx: RoomContext, room_id: str,
        data: bytes | None = None, attachment: dict | None = None,
    ) -> None:
        """File one held message by its kind, and reply.

        An upload (`data` is its bytes) goes to `capture_binary`, a link to
        `capture_url` with the words around it as the hint, any other text
        or a voice message to `capture_text`. Direct filing and a group of
        one message both call it, so both answer alike.

        `attachment` is the `dev.famstack.attachment` block of a bot-posted
        email attachment. It is filed for the source, not for the bot, and
        the card carries the email's provenance tags.
        """
        sender, event_id = message.sender, message.event_id
        if data is not None:
            frm = ((attachment or {}).get("from") or "").strip()
            await self.capture_binary(
                ctx=ctx, room_id=room_id, file_data=data, mime=message.mime,
                filename=message.filename, source_uri=message.url, sender_mxid=sender,
                capture_id=event_id, reply_to=event_id, default_person=attachment is None,
                extra_seed_topics=["email", *([f"Sender: {frm}"] if frm else [])] if attachment is not None else None,
                captured_ts=message.ts, caption=message.caption)
        elif link := link_of(message.body):
            await self.capture_url(room_id, link.url, sender, event_id, ctx=ctx,
                                   capture_id=event_id, user_hint=link.hint)
        else:
            await self.capture_text(
                room_id, message.body, sender, event_id, ctx=ctx, capture_id=event_id,
                transcribed=message.kind == "voice", sent_at=time_of_ms(message.ts),
                caption=message.caption)

    async def capture_binary(
        self, *, ctx: RoomContext, room_id: str, file_data: bytes, mime: str,
        filename: str, source_uri: str, sender_mxid: str,
        capture_id: str | None = None,
        reply_to: str | None = None,
        default_person: bool = True,
        extra_seed_topics: list[str] | None = None,
        captured_ts: int = 0,
        caption: str = "",
    ) -> None:
        """Capture a PDF or a photo as a note, and reply.

        The classifier sees the rendered pages and any text layer. The entry
        points at the Matrix mxc URL and keeps a copy of the bytes in the
        media archive. `capture_id` is the event id of the upload. The
        entry stores it as a stable key, and the archived file is named
        after it.

        `default_person` is False for bot-posted content (an email
        attachment): the sender is a bot, so it is not the card's person.
        `extra_seed_topics` come before the topic room's seeds.
        `caption` is what the sender wrote with the upload.
        """
        room = self._rooms.room_by_id(room_id)
        binding = await self._rooms.topic_binding(room, sender_mxid)
        seed_topics = list(extra_seed_topics or [])
        if binding:
            bucket = binding.bucket
            if binding.seed_topics:
                seed_topics.extend(binding.seed_topics)
        elif not default_person:
            # A bot-posted attachment in a room with no topic files by the
            # room's members, so a private room files under its human, not
            # the bot. A human upload keeps bucket=None, the sender's bucket.
            bucket = self._rooms.scope_bucket(room)
        else:
            bucket = None
        outcome = await self._services().capture.capture_binary(
            file_data=file_data, mime=mime, filename=filename,
            source_uri=source_uri, sender_mxid=sender_mxid,
            capture_id=capture_id, channel="chat",
            seed_topics=seed_topics or None,
            bucket=bucket,
            default_person=default_person,
            kept_media=await asyncio.to_thread(
                self.keep_original,
                file_data=file_data, mime=mime, filename=filename,
                event_id=capture_id, room_id=room_id,
                sender_mxid=sender_mxid, ts_ms=captured_ts,
            ),
            write_in=self._rooms.write_in(ctx), read_in=self._rooms.scope_bucket(room),
            caption=caption, sent_at=time_of_ms(captured_ts),
        )
        await self.reply(room_id, outcome, reply_to)


    async def reply(
        self, room_id: str, o: CaptureOutcome, reply_to: str | None,
        *, corrected_from: dict | None = None,
    ) -> None:
        """Answer in the room with the outcome of a capture.

        `empty` (a whitespace-only paste) gets no reply. A failure gets one
        line. A card gets the presenter's text and the `capture.*` envelope,
        so a reply in its thread is a correction.

        `corrected_from` is the classification a correction started from
        (the anchor envelope's `data`). A corrected capture answers with
        what changed, then its card. The reply mentions nobody (`NO_MENTIONS`).
        """
        # ❌ on a failure, ✅ otherwise, beside the 👀. `empty` did nothing,
        # so it gets no glyph.
        if o.status in ("extract_failed", "no_mirror", *NOT_WRITTEN):
            await self._bot._react(room_id, reply_to, CROSS)
        elif o.status != "empty":
            await self._bot._react(room_id, reply_to, CHECK)

        if o.status == "empty":
            return
        failure = self._failure_reply(o)
        if failure is not None:
            await self._bot._answer(room_id, failure, reply_to)
            return
        vault = self._services().vault
        view = RoomView.between(vault, o.vault_path or "", language=vault.language,
                                room=self._rooms.scope_bucket(self._rooms.room_by_id(room_id)))
        reply, html = self._card_reply(o, corrected_from, view)
        metadata = {**NO_MENTIONS}
        if o.envelope:
            metadata["dev.famstack.event"] = view.event(o.envelope)
        await self._bot._answer(room_id, reply, reply_to, metadata=metadata, html=html)

    def _failure_reply(self, o: CaptureOutcome) -> str | None:
        """The one line for a capture that wrote no card, or None when it did."""
        if o.status == "extract_failed":
            # The reason names what failed, so a voice memo does not get
            # "couldn't read that link". Any other reason gets the link text.
            if o.failure_reason == "password_protected":
                return self._bot.t("password_protected",
                                   name=o.source_title_hint or "the PDF")
            failure_keys = {
                "url": "capture_failed",
                "binary": "capture_failed_binary",
            }
            return self._bot.t(failure_keys.get(o.failure_reason or "", "capture_failed"))
        if o.status == "no_mirror":
            return self._bot.t("capture_no_mirror")
        if o.status in NOT_WRITTEN:
            return self._not_written(o)
        return None

    def _card_reply(
        self, o: CaptureOutcome, corrected_from: dict | None, view: RoomView,
    ) -> tuple[str, str | None]:
        """The reply that shows the card: its plain body and, for a
        correction, its HTML with the card folded away. Tags as `view` shows."""
        kind = card_type(o.envelope)
        # The title links to the card, else to the page a link capture came
        # from. "(capture)" is a placeholder, not a link.
        link = self.capture_link(o) or (
            o.display_link if o.display_link.startswith(("http://", "https://")) else "")
        html = None
        if o.status == "reclassified":
            # The HTML folds the corrected card away. The plain body shows it open.
            answer = render_capture_correction_reply(
                self._bot.t,
                before=view.of(shown_in_chat(corrected_from)),
                after=view.of(shown_in_chat(o.classification)),
                link=link, card_type=kind, captured_at=o.captured_at,
                language=self._bot.language, changes=view.of_changes(_shown_changes(o.changes)),
                source=o.display_link, text_refused=bool(o.clean_rejected),
            )
            answer = with_unknown_people(self._bot.t, answer, o.unknown_persons)
            reply, html = answer.body, answer.html
        else:
            reply = render_capture_reply(
                self._bot.t,
                source_title_hint=o.source_title_hint,
                classification=view.of(shown_in_chat(o.classification)),
                link=link,
                transcript=o.transcript,
                card_type=kind,
                captured_at=o.captured_at,
                language=self._bot.language,
                source=o.display_link,
            )
        return self._with_blocked_note(o, reply, html)

    def _with_blocked_note(
        self, o: CaptureOutcome, reply: str, html: str | None,
    ) -> tuple[str, str | None]:
        """The reply with the reason a link card has no summary put first."""
        if not o.blocked_reason:
            return reply, html
        host = urlsplit(o.display_link or "").netloc or "the site"
        name, _, status = o.blocked_reason.partition(":")
        key = f"capture_blocked_{name}"
        if name == "http_error" and status in ("404", "410", "429"):
            key += "_too_many" if status == "429" else "_not_found"
        note = self._bot.t(key, host=host, status=status)
        reply = f"{note}\n\n{reply}"
        if html is not None:
            html = f"{matrix_html(note)}\n{html}"
        return reply, html


    def _not_written(self, o: CaptureOutcome) -> str:
        """The answer to a capture or a correction the memory did not write.

            ❌ The card was not changed: the card changed while I was writing it, try again.
        """
        reason = why(self._bot.language, o.failure_reason or "card_missing")
        if o.status == "not_filed":
            return self._bot.t("capture_not_filed", reason=reason)
        return self._bot.t("capture_not_changed", reason=reason)


    def capture_link(self, o: CaptureOutcome) -> str:
        """A `/go/card/<card_id>` link to the page this capture became.

        The link uses the card's id, not its vault path, because the path
        moves when a capture re-scopes, a topic is renamed or a correction
        rewrites the title. A card with no id yet is linked by its capture
        id (`/go/capture/<id>`).

        Returns "" when there is nothing to link: no link base, or a
        capture that never reached the mirror. The caller then falls back
        to the source link.
        """
        return public(go_card((o.envelope or {}).get("data") or {}), self._bot.link_base_url)


# ── What a reply shows ──────────────────────────────────────────────────────


def card_type(envelope: dict | None) -> str:
    """The card type a capture was filed as, from its envelope's `kind`.

    A capture without one was filed as a note.

        >>> card_type({"data": {"kind": "email"}})
        'email'
    """
    return str(((envelope or {}).get("data") or {}).get("kind") or "note")


def shown_in_chat(classification: dict | None) -> dict:
    """A capture's classification with only the tags a reply shows.

        >>> shown_in_chat({"title": "Elternabend",
        ...                "tags": ["Mailbox: family", "folder-inbox", "school"]})
        {'title': 'Elternabend', 'tags': ['school']}
    """
    view = dict(classification or {})
    view["tags"] = [t for t in view.get("tags") or []
                    if isinstance(t, str) and not _is_provenance_tag(t)]
    return view


def _shown_changes(changes):
    """A correction's changes without provenance tags. None stays None."""
    if changes is None:
        return None
    return [c for c in changes if not (c.field == "tag" and _is_provenance_tag(c.value))]


def _is_provenance_tag(tag: str) -> bool:
    """Whether `tag` is an email's sender, mailbox or folder tag, as filed or slugged."""
    return tag.lower().replace(": ", "-", 1).startswith(EMAIL_PROVENANCE_SLUGS)
