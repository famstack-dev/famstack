"""DocumentPipeline branching — the upload→file→enrich→mirror flow.

The pipeline does the work (no Matrix, no i18n) and returns a
FilingOutcome the orchestrator renders. These pin the control flow —
which outcome each Paperless result produces, and that the mirror is
always reached for a filed doc — with in-memory fakes of our own
collaborators. The full happy "filed" path (real classify + envelope)
is covered by the archivist e2e against real Paperless/OpenAI.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

from stack.cards.events import Correction  # noqa: E402
from stacklets.docs.bot.archivist_documents import ArchivistDocuments  # noqa: E402
from stacklets.docs.bot.document_pipeline import DocumentPipeline  # noqa: E402
from stacklets.docs.bot.document_pipeline import FilingOutcome  # noqa: E402
from stacklets.docs.bot.git_mirror import Filed  # noqa: E402
from stacklets.docs.bot.pipeline import PaperlessDuplicateError  # noqa: E402
from stacklets.docs.bot.vault_context import VaultContext  # noqa: E402


class FakePaperless:
    """In-memory stand-in for PaperlessAPI's pipeline-facing surface."""

    def __init__(self, *, task_id="task-1", doc_id=1, doc=None, duplicate=None):
        self._task_id = task_id
        self._doc_id = doc_id
        self._doc = doc
        self._duplicate = duplicate
        self.uploads: list[tuple] = []

    async def upload(self, filename, data, content_type=None):
        self.uploads.append((filename, content_type))
        return self._task_id

    async def wait_task(self, task_id):
        if self._duplicate is not None:
            raise self._duplicate
        return self._doc_id

    async def get_doc(self, doc_id):
        return self._doc

    # The classify step reads the vocabulary first. An empty archive has
    # none yet.
    async def get_tags(self):
        return {}

    async def get_doc_types(self):
        return {}

    async def get_correspondents(self):
        return {}

    async def update_doc(self, doc_id, updates):
        self.updated = updates
        return True

    async def list_notes(self, doc_id):
        return []

    async def add_note(self, doc_id, text):
        return None


class FakeMirror:
    """A memory that does not answer: it takes the filing and writes no card."""

    def __init__(self):
        self.published: list[dict] = []

    async def publish(self, **kwargs):
        self.published.append(kwargs)
        return None

    async def document_version(self, paperless_id):
        return None


class WritingMirror(FakeMirror):
    """A memory that writes the document's card, as the curator answers."""

    CARD_ID = "document-3f9a0c1b2d"

    async def publish(self, **kwargs):
        await super().publish(**kwargs)
        return Filed(f"family/documents/2026/10/p{kwargs['paperless_id']}.md", self.CARD_ID)


class FakeClassifier:
    async def has_vision(self):
        return False


class _FakeVault:
    def ontology(self):
        return None
    def ontology_section(self, language=None):
        return ""
    def correspondents_section(self):
        return ""


def _pipeline(paperless, *, mirror=None, classify_enabled=True, reformat_enabled=True,
              classifier=None, vault=None):
    return DocumentPipeline(
        paperless=paperless,
        classifier=classifier or FakeClassifier(),
        mirror=mirror,
        bot_name="archivist-bot",
        language="en",
        classify_enabled=classify_enabled,
        reformat_enabled=reformat_enabled,
        classify_max_chars=10000,
        vision_max_pdf_pages=5,
        reformat_max_pdf_pages=5,
        paperless_public_url="http://paperless",
        link_base_url="http://home.test/go",
        actor="@archivist-bot:test.local",
        vault=vault or _FakeVault(),
    )


async def _process(pipeline, *, filename="note.txt", data=b"hello world this is text"):
    return await pipeline.process(
        filename=filename, display_name=filename, file_data=data,
    )


def _encrypted_pdf(password: str) -> bytes:
    import io

    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    writer.encrypt(password, owner_password="owner")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class TestEarlyExits:

    @pytest.mark.asyncio
    async def test_upload_failure(self):
        out = await _process(_pipeline(FakePaperless(task_id=None)))
        assert out.status == "upload_failed"
        assert out.doc_id is None

    @pytest.mark.asyncio
    async def test_duplicate(self):
        dup = PaperlessDuplicateError(doc_id=42, title="Existing")
        out = await _process(_pipeline(FakePaperless(duplicate=dup)))
        assert out.status == "duplicate"
        assert out.duplicate is dup

    @pytest.mark.asyncio
    async def test_a_pdf_that_needs_a_password_is_not_uploaded(self):
        paperless = FakePaperless()
        out = await _process(
            _pipeline(paperless), filename="payslip.pdf", data=_encrypted_pdf("secret"),
        )
        assert out.status == "password_protected"
        assert paperless.uploads == []

    @pytest.mark.asyncio
    async def test_password_protected_reply_tells_the_sender_how_to_retry(self):
        class ReplyBot:
            def __init__(self):
                self.answers = []

            def t(self, key, **values):
                assert key == "password_protected"
                return (
                    f"Could not file {values['name']}: remove the password "
                    "and send it again."
                )

            async def _react(self, room_id, reply_to, reaction):
                return None

            async def _answer(self, room_id, text, reply_to):
                self.answers.append((room_id, text, reply_to))

        bot = ReplyBot()
        documents = ArchivistDocuments(bot, rooms=None, services=lambda: None)
        await documents.reply(
            "!documents:server",
            FilingOutcome(status="password_protected", display_name="tax.pdf"),
            "$upload",
        )

        room_id, text, reply_to = bot.answers[0]
        assert room_id == "!documents:server"
        assert "tax.pdf" in text
        assert "password" in text
        assert "remove" in text
        assert "send it again" in text
        assert reply_to == "$upload"

    @pytest.mark.asyncio
    async def test_a_pdf_encrypted_with_an_empty_password_is_filed(self):
        paperless = FakePaperless(doc_id=None)
        await _process(_pipeline(paperless), filename="flyer.pdf", data=_encrypted_pdf(""))
        assert paperless.uploads == [("flyer.pdf", None)]

    @pytest.mark.asyncio
    async def test_ocr_failed_when_no_doc_id(self):
        out = await _process(_pipeline(FakePaperless(doc_id=None)))
        assert out.status == "ocr_failed"

    @pytest.mark.asyncio
    async def test_filed_no_details_when_doc_unreadable(self):
        # Upload accepted, doc_id assigned, but get_doc comes back empty.
        mirror = FakeMirror()
        out = await _process(_pipeline(FakePaperless(doc_id=7, doc=None), mirror=mirror))
        assert out.status == "filed_no_details"
        assert out.doc_id == 7
        assert out.link == "http://home.test/go/docs/7"
        # Mirror still reached so Paperless ⇄ mirror stay 1:1.
        assert len(mirror.published) == 1
        assert mirror.published[0]["fallback_title"] == "note.txt"


class TestResumingAnUnfinishedFiling:
    """A re-upload finishes a document whose classification never ran.

    Paperless rejects a re-upload on content hash, and that used to end
    the story. It made the most common real failure unrecoverable: the
    upload succeeds, enrichment dies (a timeout, a model still loading),
    and the document sits in Paperless with no tags, no correspondent
    and no vault entry. Every retry hit the duplicate wall before
    reaching enrichment, so the answer was always "already filed" and
    the document stayed unreadable to search forever.

    Re-uploading is how a family member asks for that job to be
    finished. The pipeline reads the twin: no archivist summary means
    the work never completed, so it resumes on the existing document
    rather than stopping.
    """

    @staticmethod
    def _summarised(doc_id=42):
        """A twin the archivist has already finished with."""
        return {
            "id": doc_id,
            "content": "a fully readable document body here",
            "notes": [{"id": 1, "note": "## Summary\nA gas bill.\n\n<!-- archivist-bot -->"}],
        }

    @staticmethod
    def _naked(doc_id=42):
        """A twin that was filed but never enriched."""
        return {"id": doc_id, "content": "a fully readable document body here"}

    @pytest.mark.asyncio
    async def test_reupload_of_an_unenriched_document_resumes_it(self):
        dup = PaperlessDuplicateError(doc_id=42, title="Existing")
        mirror = FakeMirror()
        out = await _process(_pipeline(
            FakePaperless(duplicate=dup, doc=self._naked()),
            mirror=mirror, classify_enabled=False,
        ))

        assert out.status != "duplicate", "a naked twin must not dead-end"
        assert out.doc_id == 42, "resumes the existing document, no second copy"
        assert len(mirror.published) == 1, "the missing vault entry now exists"

    @pytest.mark.asyncio
    async def test_reupload_of_a_finished_document_is_still_a_duplicate(self):
        # An accidental re-drop of something already filed. Reporting the
        # twin is the whole job; re-running the LLM would cost minutes on
        # the small machines this stack is built for.
        dup = PaperlessDuplicateError(doc_id=42, title="Existing")
        mirror = FakeMirror()
        out = await _process(_pipeline(
            FakePaperless(duplicate=dup, doc=self._summarised()), mirror=mirror,
        ))

        assert out.status == "duplicate"
        assert out.duplicate is dup
        assert mirror.published == [], "no work redone for a finished document"

    @pytest.mark.asyncio
    async def test_duplicate_of_a_deleted_twin_is_still_a_duplicate(self):
        # Paperless named a twin that is no longer there. Nothing to
        # resume, so the honest answer remains the duplicate report.
        dup = PaperlessDuplicateError(doc_id=42, title="Existing")
        out = await _process(_pipeline(
            FakePaperless(duplicate=dup, doc=None), mirror=FakeMirror(),
        ))
        assert out.status == "duplicate"


GLOBEX = Correction("marge", "", "it's from Globex")


class TestReprocess:

    @pytest.mark.asyncio
    async def test_doc_missing(self):
        # The doc the reply targets was deleted — reprocess can't enrich it.
        pipe = _pipeline(FakePaperless(doc=None))
        out = await pipe.reprocess(doc_id=99, corrections=[GLOBEX], filed=None)
        assert out.status == "doc_missing"
        assert out.doc_id == 99


class TestEnrichedOutcomes:

    @pytest.mark.asyncio
    async def test_no_text_skips_classification(self):
        # Doc filed but OCR text is too short to classify.
        doc = {"id": 5, "content": "x"}
        mirror = FakeMirror()
        out = await _process(
            _pipeline(FakePaperless(doc_id=5, doc=doc), mirror=mirror),
            data=b"x",
        )
        assert out.status == "enriched"
        assert out.has_text is False
        assert out.classification == {}
        assert len(mirror.published) == 1  # mirrored regardless

    @pytest.mark.asyncio
    async def test_a_filing_with_nothing_to_say_still_names_its_document(self):
        """A scan with no text layer lands in Paperless and the LLM has
        nothing to add. It still gets an envelope.

        The envelope's job is to say *which document this message is
        about*, not to report what we concluded, and that is true the
        moment the document exists. Withholding it made the reply
        uncorrectable: the archivist could not tell that "classify this
        as a floor plan" was aimed at document #5, so it ran the words
        as a search instead. The document that most needs a human was
        the only one that could not accept one.
        """
        doc = {"id": 5, "content": "x"}
        out = await _process(
            _pipeline(FakePaperless(doc_id=5, doc=doc), mirror=FakeMirror()),
            data=b"x",
        )
        assert out.classification == {}, "nothing was classified"
        assert out.envelope is not None, \
            "a filed document must be correctable even with no details"
        assert out.envelope["type"] == "document.filed"
        assert out.envelope["data"]["paperless_id"] == 5

    @pytest.mark.asyncio
    async def test_an_unreadable_filing_also_names_its_document(self):
        """Same rule one branch earlier: the upload was accepted and the
        document exists, so a reply about it has a target, even though
        Paperless never gave us anything back to read."""
        out = await _process(
            _pipeline(FakePaperless(doc_id=7, doc=None), mirror=FakeMirror()),
        )
        assert out.status == "filed_no_details"
        assert out.envelope is not None, \
            "a filed document must be correctable even when unreadable"
        assert out.envelope["data"]["paperless_id"] == 7

    @pytest.mark.asyncio
    async def test_classify_disabled_files_without_llm(self):
        doc = {"id": 6, "content": "a fully readable document body here"}
        out = await _process(
            _pipeline(FakePaperless(doc_id=6, doc=doc), classify_enabled=False),
        )
        assert out.status == "enriched"
        assert out.classify_enabled is False
        assert out.has_text is True
        assert out.classification == {}  # no classify ran


class _LanguageRecordingClassifier(FakeClassifier):
    def __init__(self):
        self.write_in: list = []

    async def classify(self, **kwargs):
        self.write_in.append(kwargs.get("write_in"))
        return {}

    async def correct_card(self, messages, *, text, todos=False):
        return {"title": "Urlaub Valencia"}


SPANISH_INVOICE = {
    "id": 5, "tags": [], "document_type": None,
    "content": "Factura n.º 2026-118. Hotel Playa Sol, Calle Mayor 4, "
               "Valencia. Total: 412,80 EUR. Gracias por su visita.",
}


class TestTheReplyLinksTheDocumentsCard:
    """A filing reply, its failure replies and its filing event link the
    document's card, `/go/card/<card id>`, once the memory wrote it. Without a
    card they link `/go/docs/<n>`, which lands on the card later."""

    READABLE = {"id": 5, "content": "x"}

    @pytest.mark.asyncio
    async def test_a_filed_document_links_its_card(self):
        out = await _process(
            _pipeline(FakePaperless(doc_id=5, doc=self.READABLE), mirror=WritingMirror()),
            data=b"x",
        )
        assert out.status == "enriched"
        assert out.link == "http://home.test/go/card/document-3f9a0c1b2d"
        assert out.envelope["data"]["url"] == "http://home.test/go/card/document-3f9a0c1b2d"

    @pytest.mark.asyncio
    async def test_an_unreadable_document_links_its_card(self):
        out = await _process(
            _pipeline(FakePaperless(doc_id=7, doc=None), mirror=WritingMirror()),
        )
        assert out.status == "filed_no_details"
        assert out.link == "http://home.test/go/card/document-3f9a0c1b2d"

    @pytest.mark.asyncio
    async def test_without_a_card_the_link_is_the_paperless_number(self):
        out = await _process(
            _pipeline(FakePaperless(doc_id=5, doc=self.READABLE), mirror=FakeMirror()),
            data=b"x",
        )
        assert out.link == "http://home.test/go/docs/5"
        assert out.envelope["data"]["url"] == "http://home.test/go/docs/5"
        assert "card_id" not in out.envelope["data"]

    @pytest.mark.asyncio
    async def test_without_a_memory_the_link_is_the_paperless_number(self):
        out = await _process(_pipeline(FakePaperless(doc_id=5, doc=self.READABLE)), data=b"x")
        assert out.link == "http://home.test/go/docs/5"


class TestTheRoomsLanguageReachesTheClassifier:
    """The room a document is sent to can choose the language it is
    filed in (`!config language`); a correction in that room keeps it.

    The vault is the real one with no vault directory: the shipped seed
    ontology, which is what a classify step reads on a fresh install."""

    @pytest.mark.asyncio
    async def test_a_new_filing(self):
        classifier = _LanguageRecordingClassifier()
        pipeline = _pipeline(FakePaperless(doc_id=5, doc=SPANISH_INVOICE),
                             mirror=FakeMirror(), classifier=classifier,
                             vault=VaultContext(language="en", shared_bucket="family"))
        await pipeline.process(filename="factura.txt", display_name="factura.txt",
                               file_data=SPANISH_INVOICE["content"].encode(),
                               write_in="en")
        assert classifier.write_in == ["en"]

    @pytest.mark.asyncio
    async def test_a_correction_returns_what_its_answer_shows(self):
        """The answer shows the new classification and the document's day.
        The link is the document's, since the fake mirror writes no card."""
        dated = {**SPANISH_INVOICE, "created": "2026-03-15T00:00:00Z"}
        pipeline = _pipeline(FakePaperless(doc_id=5, doc=dated),
                             mirror=FakeMirror(), classifier=_LanguageRecordingClassifier(),
                             vault=VaultContext(language="en", shared_bucket="family"))
        out = await pipeline.reprocess(
            doc_id=5, corrections=[Correction("marge", "", 'the title is "Urlaub Valencia"')],
            filed={"title": "Factura Hotel Playa Sol", "topics": [], "persons": []})
        assert out.status == "reclassified"
        assert out.classification["title"] == "Urlaub Valencia"
        assert out.link.endswith("/go/docs/5")
        assert out.date == "2026-03-15"


class TestRefusedUpload:
    """A refused upload leaves one error line that names the status.

    Paperless refusing every call (a Host check, a wrong token) shows in
    the chat only as "upload failed". The status in the bot's log is what
    tells the admin which of the two it is.
    """

    @pytest.mark.asyncio
    async def test_a_refused_upload_logs_one_error_with_the_status(self, httpserver):
        """Given Paperless answers 400 to the upload, when the pipeline files
        a letter, then the outcome is upload_failed and the log holds one
        error line with the status 400."""
        import aiohttp
        from loguru import logger

        from stacklets.docs.bot.pipeline import PaperlessAPI

        httpserver.expect_request(
            "/api/documents/post_document/", method="POST",
        ).respond_with_data("Bad Request (400)", status=400)
        errors: list = []
        sink = logger.add(lambda m: errors.append(m.record), level="ERROR")
        try:
            async with aiohttp.ClientSession() as http:
                paperless = PaperlessAPI(http, httpserver.url_for(""), "token")
                out = await _process(_pipeline(paperless), filename="letter.pdf",
                                     data=b"%PDF-1.4 not really")
        finally:
            logger.remove(sink)

        assert out.status == "upload_failed"
        assert len(errors) == 1
        assert "400" in errors[0]["message"]
