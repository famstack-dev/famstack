"""archivist_corrections: a correction to a filing, in the filing's thread.

    corrections = ArchivistCorrections(bot, rooms=rooms, captures=captures,
                                       services=lambda: services)
    anchor = await corrections.anchor(room_id, event)     # (event_id, envelope) or None
    if anchor and await corrections.handle(room_id, event, anchor, reply_to, ctx=ctx):
        return                                            # it was a correction

A person corrects a filing with a reply in the filing's thread, or with
a quote of the filing: "this is from Marge, not Homer". The archivist finds
the filing the reply is about (`anchor`), collects every correction of
that item since the filing, and has the item corrected:

    reply ──> anchor: quoted filing | filing in the thread | thread off the upload
          ──> chain: every correction back to the `*.filed` envelope, and its data
          ──> document: DocumentPipeline.reprocess  ──> reclassified summary
          ──> capture:  CapturePipeline.reprocess   ──> what changed, then the card

Every answer goes into the same thread with a new `*.reclassified`
envelope, and the next correction anchors on the newest one. A message
without words of its own, or about no filing, goes back to the normal
routing.
"""

from __future__ import annotations

from typing import Callable

from loguru import logger

from stack.bot import CHECK, CROSS, EYES, RoomContext
from stack.cards.events import Correction
from stack.cards.sources import time_of_ms

from stack.filing.correction.chain import CorrectionChain
from stack.matrix.messages import strip_reply_fallback
from .reply_presenter import render_reprocessed_reply, with_unknown_people
from .text_utils import attachment_caption

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .archivist_services import ArchivistServices

__all__ = ["ArchivistCorrections"]


class ArchivistCorrections:
    """Reads a reply as a correction to one of the archivist's filings.

        anchor = await corrections.anchor(room_id, event)
        await corrections.handle(room_id, event, anchor, event.event_id, ctx=ctx)
        # 👀, then ✅ and the corrected card in the thread
    """

    def __init__(self, bot, *, rooms, captures, services: Callable[[], "ArchivistServices"]):
        self._bot = bot
        self._rooms = rooms
        self._captures = captures
        self._services = services

    # ── Finding the filing ───────────────────────────────────────────────

    @staticmethod
    def _is_filing_envelope(envelope: dict) -> bool:
        """Whether an envelope is a `*.filed` or `*.reclassified` one.

        The reclassified form lets corrections chain: the next one targets
        the newest classification.
        """
        return envelope.get("type", "").endswith((".filed", ".reclassified"))


    async def anchor(
        self, room_id: str, event,
    ) -> tuple[str, dict] | None:
        """The filing `event` is a correction to, as `(event_id, envelope)`.

        Three shapes reach the same filing, tried in this order:

        1. The reply quotes one of our classification messages. The reply
           parent carries the envelope. This is the only shape in a room
           without threads.
        2. The reply is typed inside the filing's thread. The thread
           relation counts, not the `m.in_reply_to` a client adds, which
           points at the newest event and may carry no envelope.
        3. The reply goes to the person's own upload from the main
           timeline. The upload carries no envelope, but the thread
           hanging off it does.

        Returns None when nothing in reach is a filing of ours, which is
        the common case.
        """
        parent_id = self._in_reply_to_id(event)
        envelope = await self._bot._reply_parent_envelope(room_id, event)
        if envelope is not None and self._is_filing_envelope(envelope):
            return (parent_id, envelope)

        roots = [r for r in (self._bot.get_thread_root(event), parent_id) if r]
        for root in dict.fromkeys(roots):
            for event_id, candidate in await self._bot._thread_envelopes(room_id, root):
                if self._is_filing_envelope(candidate):
                    return (event_id, candidate)
        return None


    @staticmethod
    def _target_doc_id(envelope: dict) -> int | None:
        if envelope.get("type") not in ("document.filed", "document.reclassified"):
            return None
        paperless_id = envelope.get("data", {}).get("paperless_id")
        return paperless_id if isinstance(paperless_id, int) else None


    @staticmethod
    def _target_capture_path(envelope: dict) -> str | None:
        if envelope.get("type") not in ("capture.filed", "capture.reclassified"):
            return None
        vault_path = envelope.get("data", {}).get("vault_path")
        return vault_path if isinstance(vault_path, str) and vault_path else None


    async def handle(
        self, room_id: str, event, anchor: tuple[str, dict], reply_to: str,
        *, ctx: RoomContext,
    ) -> bool:
        """Classify the item `anchor` names again, with the message as a hint.

        The envelope says whether the item is a Paperless document or a
        capture. Returns False, and changes nothing, when the message has
        no words of its own or the envelope names no document or capture.
        """
        anchor_id, envelope = anchor
        chain = await self._collect_chain(room_id, event, anchor_id, envelope)
        hint, initial = chain.hint, chain.latest
        if not hint:
            return False

        doc_id = self._target_doc_id(envelope)
        capture_path = self._target_capture_path(envelope)
        if doc_id is None and capture_path is None:
            return False

        await self._acknowledge(room_id, reply_to)
        if doc_id is not None:
            await self.reprocess_document(
                room_id, doc_id, chain, event.sender, reply_to,
            )
            return True

        await self.reprocess_capture(
            room_id, capture_path, hint, event.sender, reply_to, ctx=ctx,
            initial_classification=initial,
            capture_id=envelope.get("data", {}).get("capture_id"),
            reply_text=strip_reply_fallback(event.body or ""),
            reply_id=getattr(event, "event_id", "") or "",
            reply_at=time_of_ms(getattr(event, "server_timestamp", 0)),
        )
        return True


    async def _acknowledge(self, room_id: str, reply_to: str) -> None:
        """Show that the correction was taken: 👀 and the typing indicator.

        Called only once the message is known to be a correction, so a
        thank-you in the same thread gets no reaction.
        """
        await self._bot._react(room_id, reply_to, EYES)
        await self._bot._set_typing(room_id, on=True)


    async def _collect_chain(
        self, room_id: str, event, anchor_id: str, anchor_envelope: dict,
    ) -> "CorrectionChain":
        """The corrections back to the original filing, as a `CorrectionChain`.

        It holds every correction, the filing as first made, and the latest
        classification the person saw (the data of the anchor envelope).
        The words before the bot's `*.filed` message are the upload's
        caption, not a correction. A document is corrected from the first
        filing and every correction in time order (ADR-018 §7). A capture
        reads the corrections as one joined hint.
        """
        current = (event.sender, strip_reply_fallback(event.body))
        data = anchor_envelope.get("data")
        latest: dict | None = data if isinstance(data, dict) else None
        prior, filed = await self._prior_corrections(room_id, anchor_id)
        newest_first = [c for c in (current, *prior) if c[1]]
        return CorrectionChain(
            hint=_joined_hint([body for _, body in newest_first]),
            latest=latest,
            filed=filed,
            corrections=tuple(
                Correction(_person_of(sender), at="", words=body)
                for sender, body in reversed(newest_first)),
        )

    async def _prior_corrections(
        self, room_id: str, anchor_id: str,
    ) -> tuple[list[tuple[str, str]], dict | None]:
        """The earlier corrections in the thread, and the first filing.

        The corrections are (sender, words) pairs, newest first, back to
        the bot's `*.filed` message. The first filing is the data of that
        message, or None when the walk does not reach it.
        """
        found: list[tuple[str, str]] = []
        parent_id = anchor_id
        # Each round takes one (bot answer, earlier correction) pair. The
        # cap of 10 rounds stops a thread that loops.
        for _ in range(10):
            if not parent_id:
                break
            parent = await self._fetch_event(room_id, parent_id)
            if parent is None or getattr(parent, "sender", None) != self._bot.user_id:
                break
            envelope = parent.source.get("content", {}).get(self._bot.FAMSTACK_EVENT_KEY)
            if not isinstance(envelope, dict):
                break
            # `*.filed` ends the walk, `*.reclassified` is a hop, for documents
            # and captures alike.
            env_type = envelope.get("type", "")
            if env_type.endswith(".filed"):
                data = envelope.get("data")
                return found, data if isinstance(data, dict) else None
            if not env_type.endswith(".reclassified"):
                break
            grandparent_id = self._in_reply_to_id(parent)
            grandparent = await self._fetch_event(room_id, grandparent_id) if grandparent_id else None
            if grandparent is None:
                break
            prior = strip_reply_fallback(getattr(grandparent, "body", "") or "")
            if prior:
                found.append((getattr(grandparent, "sender", "") or "", prior))
            parent_id = self._in_reply_to_id(grandparent)

        return found, None


    @staticmethod
    def _in_reply_to_id(event) -> str | None:
        return (
            getattr(event, "source", {})
            .get("content", {})
            .get("m.relates_to", {})
            .get("m.in_reply_to", {})
            .get("event_id")
        )


    async def _fetch_event(self, room_id: str, event_id: str | None):
        if not event_id:
            return None
        try:
            resp = await self._bot.client.room_get_event(room_id, event_id)
        except Exception as e:
            logger.debug("[archivist] event fetch failed for {}: {}", event_id, e)
            return None
        return getattr(resp, "event", None)


    async def reprocess_document(
        self, room_id: str, doc_id: int, chain: "CorrectionChain", sender_mxid: str,
        reply_to: str,
    ) -> None:
        """Correct `doc_id` with the corrections of `chain`, and answer.

        The card's commit has the replier (`sender_mxid`) as its author.
        The answer carries a new `document.reclassified` envelope and goes
        into the correction's thread through `_answer`: an answer outside
        the thread would tie every later correction to the original filing.
        """
        o = await self._services().pipeline.reprocess(
            doc_id=doc_id, corrections=chain.corrections,
            filed=chain.filed or chain.latest, changed_by=sender_mxid,
        )
        # ✅ or ❌ beside the 👀 that `handle` put there.
        await self._bot._react(
            room_id, reply_to,
            CHECK if o.status == "reclassified" else CROSS,
        )
        if o.status == "reclassified":
            answer = self._reprocessed_reply(o, chain.latest)
            await self._bot._answer(
                room_id, answer.body, reply_to,
                metadata={"dev.famstack.event": o.envelope}, html=answer.html,
            )
        else:
            await self._bot._answer(room_id, self._reprocess_failed(o, doc_id), reply_to)

    def _reprocessed_reply(self, o, initial_classification: dict | None):
        """The confirmation of a document classified again.

        `initial_classification` is what the person saw, so the reply
        names what the correction changed.
        """
        before = initial_classification or {}
        return with_unknown_people(self._bot.t, render_reprocessed_reply(
            self._bot.t,
            before={**before, "tags": before.get("topics")},
            after={**o.classification, "title": o.title,
                   "persons": o.resolved_persons, "tags": o.resolved_topics},
            link=o.link,
            correspondent=o.resolved_correspondent,
            date=o.date,
            language=self._bot.language,
        ), o.unknown_persons)

    def _reprocess_failed(self, o, doc_id: int) -> str:
        if o.status == "doc_missing":
            return self._bot.t("reprocess_doc_missing", doc_id=doc_id)
        if o.status == "not_changed":
            return self._bot.t("capture_not_changed",
                               reason=self._bot.t(f"why_{o.failure_reason or 'unknown'}"))
        kind, detail = o.llm_error
        return self._bot.t("reprocess_llm_error", doc_id=doc_id, kind=kind, detail=detail)


    async def reprocess_capture(
        self, room_id: str, vault_path: str, user_hint: str,
        sender_mxid: str, reply_to: str,
        *, ctx: RoomContext, initial_classification: dict | None = None,
        capture_id: str | None = None,
        reply_text: str = "",
        reply_id: str = "",
        reply_at: str = "",
    ) -> None:
        """Classify a capture again with the reply as a hint, and answer.

        The answer carries a new `capture.reclassified` envelope, so the
        person can correct again. `capture_id` is the event the capture
        was filed from. Its caption is read again, so a correction restores
        a caption the first filing dropped. `reply_text` is the words of
        this reply as written. A note keeps it as a source, with `reply_id`
        as its event and `reply_at` as its time.
        """
        upload = await self._fetch_event(room_id, capture_id)
        caption = (
            attachment_caption(upload.source.get("content", {}))
            if upload is not None else ""
        )
        outcome = await self._services().capture.reprocess(
            vault_path=vault_path, user_hint=user_hint,
            sender_mxid=sender_mxid,
            initial_classification=initial_classification,
            write_in=self._rooms.write_in(ctx),
            read_in=self._rooms.scope_bucket(self._rooms.room_by_id(room_id)),
            caption=caption,
            reply_text=reply_text,
            capture_id=capture_id,
            reply_id=reply_id, reply_at=reply_at,
        )
        # `ArchivistCaptures.reply` renders the reclassified outcome and
        # attaches the envelope.
        await self._captures.reply(
            room_id, outcome, reply_to, corrected_from=initial_classification,
        )


def _joined_hint(bodies: list[str]) -> str:
    """The corrections as one hint: one as it is, several as a numbered list, newest first.

        _joined_hint(["It is Marge's"])   # "It is Marge's"
        _joined_hint([])                  # ""
    """
    if not bodies:
        return ""
    if len(bodies) == 1:
        return bodies[0]
    numbered = "\n".join(f"  {i+1}. {b}" for i, b in enumerate(bodies))
    return (
        "Conversation of corrections, most recent first. The most "
        "recent line supersedes earlier ones when they conflict for "
        "the same field; merge non-conflicting fields:\n" + numbered
    )


def _person_of(mxid: str) -> str:
    return mxid.split(":")[0].lstrip("@").lower()
