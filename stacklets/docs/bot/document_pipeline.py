"""DocumentPipeline — upload → OCR → classify → reformat → mirror → outcome.

The core filing flow, lifted out of ArchivistBot so it is a coherent,
Matrix-free unit: it talks to Paperless, the classifier, and the Forgejo
mirror, and hands back a `FilingOutcome` the orchestrator renders into a
chat reply. No `self.t`, no `self._send` — the bot owns i18n and
transport; this owns the pipeline.

The split with the orchestrator is deliberate: the pipeline computes a
single coarse `status` plus all the enrichment data, and the bot keeps
the reply-priority chain (llm-error > no-text > classify-disabled >
no-classification > filed). That chain depends on chat-only inputs
(openai_url, the translator), so it stays in the orchestrator while the
work lives here.
"""

from __future__ import annotations

import asyncio
import datetime as _dt
from collections.abc import Sequence
from dataclasses import dataclass, field

from loguru import logger

from stack.filing.correction.document import DocumentCorrection
from .matching import build_document_event
from .pdf_analysis import (
    has_ocr_text_layer,
    has_text_layer,
    is_password_protected,
    pdf_page_count,
    should_attach_vision,
    should_reformat_pdf,
)
from .pdf_render import render_pages
from .pipeline import (
    EnrichResult,
    ImageAttachment,
    LLMModelNotFoundError,
    LLMTimeoutError,
    LLMUnavailableError,
    PaperlessDuplicateError,
    apply_classification,
    enrich_document,
    extract_bot_summary,
    reformat_document,
)
from stack import resolve_model
from stack.cards.events import Correction
from stack.links import go_document, public

# Text-like extensions skip reformat (the content is already clean) but
# still classify + mirror. Paperless only parses text/plain and text/csv,
# so everything else here is renamed to .txt at upload time.
TEXT_LIKE = ("md", "txt", "csv", "json", "yaml", "yml", "toml")

# Image extensions take the multimodal classify path when the model has
# vision; the binary rides alongside the OCR text as supplementary
# context. Scanned PDFs go a separate route (page render).
IMAGE_MIMES = {
    "png": "image/png",
    "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
}


def utc_now_isoformat() -> str:
    """Current UTC time as an ISO-8601 string with second precision.

    The `ts` on emitted `dev.famstack.event` envelopes — the wall-clock
    moment the event entered the ledger. Distinct from a document's own
    date used for date-resolution.
    """
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


@dataclass
class FilingOutcome:
    """What the pipeline produces; the orchestrator turns it into a reply.

    `status` is coarse:
      password_protected — terminal, the PDF needs a password and was
        never uploaded.
      upload_failed / duplicate / ocr_failed / filed_no_details — terminal,
        the doc never reached enrichment.
      enriched — the doc is filed; the orchestrator applies its reply
        priority over the remaining fields (llm_error, has_text,
        classify_enabled, classification, …).
    """

    status: str
    display_name: str
    doc_id: int | None = None
    link: str = ""
    duplicate: PaperlessDuplicateError | None = None
    has_text: bool = False
    classify_enabled: bool = False
    classification: dict = field(default_factory=dict)
    resolved_topics: list[str] = field(default_factory=list)
    resolved_persons: list[str] = field(default_factory=list)
    resolved_type: str | None = None
    resolved_correspondent: str | None = None
    created_new: list[str] = field(default_factory=list)
    date_applied: str | None = None
    reformat_failed: bool = False
    llm_error: tuple[str, str] | None = None
    envelope: dict | None = None


@dataclass
class ReprocessOutcome:
    """The result of re-enriching a filed doc with a user correction.

    status: doc_missing (target gone) | llm_error | not_changed | reclassified.
    """

    status: str
    doc_id: int
    llm_error: tuple[str, str] | None = None
    # Why a `not_changed` wrote nothing, as a code the reply words (`why_<code>`).
    failure_reason: str = ""
    # People that a correction asked to add and that the person files do not hold.
    unknown_persons: tuple[str, ...] = ()
    title: str = ""
    resolved_topics: list[str] = field(default_factory=list)
    resolved_persons: list[str] = field(default_factory=list)
    resolved_type: str | None = None
    resolved_correspondent: str | None = None
    envelope: dict | None = None
    # What the answer shows: the new classification, the document's day
    # and the link to its card.
    classification: dict = field(default_factory=dict)
    date: str | None = None
    link: str = ""


class DocumentPipeline:
    """Files a document into Paperless, enriches it, mirrors it to Forgejo.

    Dependencies are injected so the pipeline never reaches back into the
    bot. `load_ontology` / `correspondents_section` are callables because
    the archivist reads them fresh from the memory vault per call.
    """

    def __init__(
        self, *,
        paperless,
        classifier,
        mirror,
        bot_name: str,
        language: str,
        classify_enabled: bool,
        reformat_enabled: bool,
        classify_max_chars: int,
        vision_max_pdf_pages: int,
        reformat_max_pdf_pages: int,
        paperless_public_url: str,
        link_base_url: str,
        actor: str,
        vault,
    ):
        self._paperless = paperless
        self._classifier = classifier
        self._mirror = mirror
        self._name = bot_name
        self.language = language
        self.classify_enabled = classify_enabled
        self.reformat_enabled = reformat_enabled
        self.classify_max_chars = classify_max_chars
        self.vision_max_pdf_pages = vision_max_pdf_pages
        self.reformat_max_pdf_pages = reformat_max_pdf_pages
        self.paperless_public_url = paperless_public_url
        self.link_base_url = link_base_url
        self.actor = actor
        self._vault = vault

    async def process(
        self, *,
        filename: str,
        display_name: str,
        file_data: bytes,
        date_filed: str | None = None,
        submitter_mxid: str | None = None,
        user_hint: str | None = None,
        write_in: str | None = None,
    ) -> FilingOutcome:
        """Run the full pipeline and return a FilingOutcome.

        ``write_in`` is the language the room chose for its filings
        (`!config language`); None is the household language.

        Each step can fail independently; classification and reformat are
        *enrichment*, not gates — a filed doc is always mirrored before we
        return, so a flaky LLM reduces the richness of the entry rather
        than dropping it.
        """
        logger.info("[archivist] Processing: {} ({} bytes)", display_name, len(file_data))

        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        is_text = ext in TEXT_LIKE
        is_image = ext in IMAGE_MIMES
        # Neither Paperless nor the model can read a PDF that needs a
        # password, so it is not uploaded.
        if ext == "pdf" and is_password_protected(file_data):
            return FilingOutcome(status="password_protected", display_name=display_name)
        # A native-text PDF reads fine without OCR; reformat would only
        # risk degrading clean content. A machine-OCR'd text layer
        # (OCRmyPDF/Tesseract) still gets vision so the model can override
        # jumbled text.
        is_pdf_with_text = ext == "pdf" and has_text_layer(file_data)
        is_pdf_ocr_layer = is_pdf_with_text and has_ocr_text_layer(file_data)

        if is_text:
            if ext == "csv":
                upload_filename, upload_type = filename, "text/csv"
            elif ext == "txt":
                upload_filename, upload_type = filename, "text/plain"
            else:
                base = filename.rsplit(".", 1)[0] or "document"
                upload_filename, upload_type = f"{base}.txt", "text/plain"
        else:
            upload_filename, upload_type = filename, None

        task_id = await self._paperless.upload(
            upload_filename, file_data, content_type=upload_type,
        )
        if not task_id:
            return FilingOutcome(status="upload_failed", display_name=display_name)

        try:
            doc_id = await self._paperless.wait_task(task_id)
        except PaperlessDuplicateError as e:
            doc_id = await self._unfinished_twin(e)
            if doc_id is None:
                return FilingOutcome(
                    status="duplicate", display_name=display_name, duplicate=e,
                )
            logger.info(
                "[archivist] Resuming unfinished doc #{} from re-upload of {}",
                doc_id, display_name,
            )
        if not doc_id:
            return FilingOutcome(status="ocr_failed", display_name=display_name)

        doc = await self._paperless.get_doc(doc_id)
        if not doc:
            # Filed but unreadable — still mirror a minimal entry so
            # Paperless ⇄ mirror stay 1:1.
            card_id = await self.safe_mirror(
                doc_id=doc_id, classification={}, body_text="",
                processing="ocr", model=None,
                fallback_title=display_name, paperless_tags=[],
                by=submitter_mxid,
            )
            return FilingOutcome(
                status="filed_no_details", display_name=display_name,
                doc_id=doc_id, link=self._link(doc_id, card_id),
                envelope=self._filed_envelope(doc_id, {}, card_id=card_id),
            )

        ocr_text = doc.get("content", "") or ""
        has_text = len(ocr_text.strip()) >= 10

        if self.classify_enabled and has_text:
            result = await self._enrich(
                doc, ext, is_image, is_pdf_with_text, is_pdf_ocr_layer,
                file_data, date_filed, submitter_mxid, user_hint, write_in,
            )
        else:
            result = EnrichResult()

        classification = result.classification
        reformat_failed = False
        formatted: str | None = None
        should_reformat = bool(classification) and self.reformat_enabled and not is_text
        if should_reformat and ext == "pdf":
            pages = pdf_page_count(file_data)
            if not should_reformat_pdf(pages, self.reformat_max_pdf_pages):
                logger.info(
                    "[archivist] reformat skipped for doc #{}: {} pages > {}",
                    doc_id, pages, self.reformat_max_pdf_pages,
                )
                should_reformat = False
        if should_reformat:
            formatted = await reformat_document(
                paperless=self._paperless, classifier=self._classifier,
                doc_id=doc_id, ocr_text=ocr_text,
            )
            if not formatted:
                reformat_failed = True

        body_text, processing, model = self._mirror_body(
            is_text, file_data, formatted, ocr_text, reformatted=bool(formatted),
        )
        enriched = dict(classification) if classification else {}
        enriched["topics"] = result.resolved_topics
        enriched["persons"] = result.resolved_persons
        enriched["correspondent"] = result.resolved_correspondent
        enriched["document_type"] = result.resolved_type
        paperless_tags = [
            *result.resolved_topics,
            *(f"Person: {p}" for p in result.resolved_persons),
        ]
        card_id = await self.safe_mirror(
            doc_id=doc_id, classification=enriched, body_text=body_text,
            processing=processing, model=model, fallback_title=display_name,
            paperless_tags=paperless_tags, summary=result.summary,
            by=submitter_mxid,
        )

        envelope = self._filed_envelope(
            doc_id, classification,
            resolved_topics=result.resolved_topics,
            resolved_persons=result.resolved_persons,
            resolved_correspondent=result.resolved_correspondent,
            resolved_type=result.resolved_type,
            card_id=card_id,
        )

        return FilingOutcome(
            status="enriched", display_name=display_name, doc_id=doc_id,
            link=self._link(doc_id, card_id),
            has_text=has_text, classify_enabled=self.classify_enabled,
            classification=classification,
            resolved_topics=result.resolved_topics,
            resolved_persons=result.resolved_persons,
            resolved_type=result.resolved_type,
            resolved_correspondent=result.resolved_correspondent,
            created_new=result.created_new,
            date_applied=result.updates_applied.get("created"),
            reformat_failed=reformat_failed,
            llm_error=result.llm_error,
            envelope=envelope,
        )

    async def _unfinished_twin(self, dup: PaperlessDuplicateError) -> int | None:
        """The existing document a re-upload should finish, if any.

        Paperless rejects a re-upload on content hash, which used to end
        the story. That made the most common real failure unrecoverable:
        the upload lands, enrichment dies, and the document sits with no
        tags, no correspondent and no vault entry. Every retry hit the
        duplicate wall before reaching enrichment, so the answer was
        always "already filed" and the document stayed invisible to
        search forever.

        An archivist summary is the mark of a finished filing (the same
        marker the note sweep keys on), so a twin without one is work
        that was interrupted: return its id and let the caller resume on
        it. A twin that has one is a genuine re-drop of something already
        filed, and re-running the LLM there would cost minutes on the
        small machines this stack is built for.
        """
        if dup.doc_id is None:
            return None
        doc = await self._paperless.get_doc(dup.doc_id)
        if not doc or extract_bot_summary(doc):
            return None
        return dup.doc_id

    async def _enrich(
        self, doc, ext, is_image, is_pdf_with_text, is_pdf_ocr_layer,
        file_data, date_filed, submitter_mxid, user_hint=None, write_in=None,
    ) -> EnrichResult:
        """Classify the doc, attaching images when vision helps.

        Image upload → one attachment; scanned/short OCR'd PDF → one per
        rendered page; native-text PDF or text → text-only. The classifier
        silently drops images on text-only models, so attaching is safe.

        `user_hint` is the human caption that accompanied the upload --
        Element X attachment text, scan-session opener/closer text, or
        per-page captions concatenated. The classifier reads it as
        high-signal context next to the OCR.
        """
        images: list[ImageAttachment] | None = None
        if is_image:
            images = [ImageAttachment(data=file_data, mime=IMAGE_MIMES[ext])]
        elif ext == "pdf" and should_attach_vision(
            has_text_layer=is_pdf_with_text,
            has_ocr_text_layer=is_pdf_ocr_layer,
            page_count=pdf_page_count(file_data) if is_pdf_with_text else 0,
            vision_max_pages=self.vision_max_pdf_pages,
        ):
            if await self._classifier.has_vision():
                rendered = render_pages(file_data)
                if rendered:
                    images = [
                        ImageAttachment(data=p, mime="image/png") for p in rendered
                    ]
        ontology = self._document_ontology()
        return await enrich_document(
            paperless=self._paperless,
            classifier=self._classifier,
            doc=doc,
            classify_max_chars=self.classify_max_chars,
            images=images,
            ontology_section=ontology.classifier_prompt_section(self.language),
            correspondents_section=self._vault.correspondents_section(),
            persons_section=self._vault.persons_section(),
            people=self._vault.people(),
            ontology=ontology,
            lang=self.language,
            date_filed=date_filed,
            submitter_mxid=submitter_mxid,
            user_hint=user_hint,
            write_in=write_in,
        )

    def _document_ontology(self):
        """The topics a document is classified and tagged with: those of
        the shared bucket, where every document is filed
        (`stack.filing.vocabulary`)."""
        # SAFETY: everyone reads the shared bucket, so a person's private
        # topic is neither offered to the model nor resolved here.
        return self._vault.vocabulary(self._vault.shared_bucket).ontology

    def _mirror_body(self, is_text, file_data, formatted, ocr_text, *, reformatted):
        """Pick the mirror body, its provenance, and the model that made it.

        Text files keep their original bytes (markdown stays markdown),
        provenance "original", no model. Everything else takes the
        reformatted markdown if reformat ran (provenance "ai_formatted",
        model = the reformat model) else the raw OCR ("ocr", no model).
        """
        if is_text:
            try:
                body_text = file_data.decode("utf-8")
            except UnicodeDecodeError:
                body_text = file_data.decode("utf-8", errors="replace")
            return body_text, "original", None
        body_text = formatted or ocr_text
        if reformatted:
            try:
                model = resolve_model(f"{self._name}/reformat")
            except ValueError:
                model = None
            return body_text, "ai_formatted", model
        return body_text, "ocr", None

    def _filed_envelope(self, doc_id: int, classification: dict, **resolved) -> dict:
        """The `document.filed` envelope for a document that reached Paperless.

        Emitted for every filed document, including the ones we could
        say nothing about. The envelope names *which document a message
        is about*; it is not a report of what the classifier concluded,
        and the document exists either way.

        That distinction is load-bearing. It is what makes the bot's
        reply correctable: the reply-to-correct walker finds a filing by
        its envelope, so a filing without one silently becomes a dead
        end, and the user's correction routes to search instead. A scan
        with no text layer is exactly the case where the family types
        the classification in themselves, so it is the last filing that
        can afford to be uncorrectable.
        """
        return build_document_event(
            doc_id, classification,
            link_base_url=self.link_base_url,
            actor=self.actor,
            ts=utc_now_isoformat(),
            **resolved,
        )

    async def reprocess(
        self, *, doc_id: int, corrections: Sequence[Correction], filed: dict | None,
        changed_by: str | None = None,
    ) -> ReprocessOutcome:
        """Correct a filed document with `corrections`.

        ``corrections`` are the corrections of people, in time order
        (`stack.cards.events.Correction`). ``filed`` is the filing as first
        made: the data of the `document.filed` envelope. It holds the title,
        date, topics, persons, correspondent and document type. ``changed_by``
        is the Matrix id of the person whose reply corrects the document. The
        card's commit is that person's change, not the filer's.

        The correction runs in three steps (`stack.filing.correction.split`):
        the model names what the corrections change, plain code applies it,
        and the model writes the summary again only when a fact in it is
        wrong. `stack.filing.correction.changes` keeps each tag and person
        that no correction names. The type and the correspondent stay as filed.

        The result goes to Paperless and to the card. The card's write uses the
        card's version from before the model call. A change that landed in the
        meantime therefore refuses the write.

        The method returns a ReprocessOutcome, which the archivist turns into a
        reply. Its status is ``reclassified``, ``doc_missing`` or ``llm_error``.
        It is ``not_changed`` with ``model_unreadable`` when an answer is not
        an object, or a needed new summary is empty. The method then writes
        nothing.

            await pipeline.reprocess(doc_id=47, corrections=[Correction(
                "marge", "", 'the title is "Fuel receipt, March"')],
                filed={"title": "Fuel receipt", "topics": ["vehicle"], "persons": ["Homer"]})
            # status 'reclassified', title 'Fuel receipt, March', vehicle and Homer kept
        """
        doc = await self._paperless.get_doc(doc_id)
        if not doc:
            return ReprocessOutcome(status="doc_missing", doc_id=doc_id)

        ontology = self._document_ontology()
        correction = DocumentCorrection.of(filed, title=doc.get("title"))
        people = self._vault.people() or []
        # The card's version before the model answers. A correction that lands
        # in the meantime refuses this write, because it must not be overwritten.
        read_at = await self._mirror.document_version(doc_id) if self._mirror else None
        try:
            corrected = await correction.correct(self._classifier, corrections, people=people,
                                                 language=self.language or "")
        except (LLMUnavailableError, LLMModelNotFoundError, LLMTimeoutError) as e:
            return ReprocessOutcome(status="llm_error", doc_id=doc_id,
                                    llm_error=(type(e).__name__, str(e)))
        if corrected is None:
            return ReprocessOutcome(status="not_changed", doc_id=doc_id,
                                    failure_reason="model_unreadable")
        classification = correction.after(corrected)
        tags, doc_types, correspondents = await asyncio.gather(
            self._paperless.get_tags(), self._paperless.get_doc_types(),
            self._paperless.get_correspondents())
        result = await apply_classification(
            paperless=self._paperless, doc=doc, classification=classification,
            tags=tags, doc_types=doc_types, correspondents=correspondents,
            ontology=ontology, lang=self.language,
            is_reprocess="date" not in corrected.changed, people=people)

        # Refetch so the mirror sees the post-PATCH title/tags.
        refreshed = await self._paperless.get_doc(doc_id) or doc
        paperless_tags = [
            *result.resolved_topics,
            *(f"Person: {p}" for p in result.resolved_persons),
        ]
        card_id = await self.safe_mirror(
            doc_id=doc_id,
            classification=dict(result.classification, **{
                "topics": result.resolved_topics,
                "persons": result.resolved_persons,
                "correspondent": result.resolved_correspondent,
                "document_type": result.resolved_type,
            }),
            body_text=refreshed.get("content", "") or "",
            processing="ai_formatted" if result.classification else "ocr",
            model=None,
            fallback_title=refreshed.get("title") or f"Paperless #{doc_id}",
            paperless_tags=paperless_tags,
            summary=result.summary,
            by=changed_by,
            read_at=read_at,
        )

        title = result.classification.get("title") or refreshed.get("title") or f"#{doc_id}"
        # A fresh envelope so the user can chain another correction by
        # replying to THIS message; type `document.reclassified` lets the
        # deriver tell the corrective pass from the original filing.
        envelope = build_document_event(
            doc_id, result.classification,
            resolved_topics=result.resolved_topics,
            resolved_persons=result.resolved_persons,
            resolved_correspondent=result.resolved_correspondent,
            resolved_type=result.resolved_type,
            link_base_url=self.link_base_url,
            actor=self.actor,
            ts=utc_now_isoformat(),
            card_id=card_id,
        )
        envelope["type"] = "document.reclassified"
        envelope["summary"] = f"{title} reclassified (#{doc_id})"
        envelope["data"]["user_hint"] = "\n".join(c.words for c in corrections)

        return ReprocessOutcome(
            status="reclassified", doc_id=doc_id, title=title,
            resolved_topics=result.resolved_topics,
            resolved_persons=result.resolved_persons,
            resolved_type=result.resolved_type,
            resolved_correspondent=result.resolved_correspondent,
            envelope=envelope,
            classification=result.classification,
            unknown_persons=corrected.unknown,
            date=(result.classification.get("date")
                  or str(refreshed.get("created") or "")[:10] or None),
            link=self._link(doc_id, card_id),
        )

    async def safe_mirror(
        self, *, doc_id, classification, body_text, processing, model,
        fallback_title, paperless_tags, summary=None, by=None, read_at=None,
    ) -> str:
        """Write a filed document to its card in the memory. It never raises and never blocks a reply.

        The method returns the id of the card that the memory wrote, and the
        reply links it. It returns "" when no card was written: the memory is
        not set up, or the write failed.

        The first filing and the correction both call it, because each
        Paperless document has exactly one card. ``by`` is the Matrix id of the
        person who sent or corrected the document. The card's commit is that
        person's (`GitMirror.publish`). ``read_at`` is the card's version that a
        correction read before the model call. The write goes on that version.
        """
        if not self._mirror:
            return ""
        try:
            filed = await self._mirror.publish(
                paperless_id=doc_id,
                classification=classification,
                body_text=body_text,
                processing=processing,
                model=model,
                paperless_url=self.paperless_public_url,
                tags=paperless_tags,
                fallback_title=fallback_title,
                summary=summary,
                by=by,
                read_at=read_at,
            )
        except Exception as e:
            logger.warning("[archivist] Git mirror failed for doc #{}: {}", doc_id, e)
            return ""
        return filed.card_id if filed else ""

    def _link(self, doc_id: int, card_id: str) -> str:
        """The chat link of a filed document: its card's `/go/card/<card id>`,
        else `/go/docs/<n>` while no card was written ("" without a link base).

        A filing reply stays in the chat for good, so it links the card,
        whose page offers "Open in Paperless" at whatever address
        Paperless has when the page is shown.
        """
        return public(go_document(doc_id, card_id), self.link_base_url)
