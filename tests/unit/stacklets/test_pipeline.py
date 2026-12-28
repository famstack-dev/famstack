"""Unit tests for the archivist enrichment pipeline.

The pipeline is the shared classify + apply-to-Paperless + reformat core
used by the archivist bot (live uploads) and the `stack docs reprocess`
CLI (reprocessing filed documents). Tests use in-memory stub versions of
PaperlessAPI and Classifier so the unit exercises matching + update
assembly without HTTP or LLM calls.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "lib"))

from stack.people import Person  # noqa: E402
from stacklets.docs.bot.pipeline import (  # noqa: E402
    DEFERRAL_MARKER,
    LLMModelNotFoundError,
    LLMTimeoutError,
    LLMUnavailableError,
    PaperlessAPI,
    PaperlessDuplicateError,
    _DUPLICATE_RE,
    _build_synthesize_prompt,
    _format_evidence_block,
    _task_document_id,
    _task_duplicate_id,
    _to_search_query,
    enrich_document,
    extract_bot_summary,
    reformat_document,
)


# ── Synthesis prompt ──────────────────────────────────────────────────────

class TestFormatEvidenceBlock:
    """Render the evidence list the synthesis prompt feeds the LLM."""

    def test_includes_number_kind_date_title(self):
        out = _format_evidence_block([
            {"kind": "Paperless", "date": "2026-03-22",
             "title": "Anthropic Max Plan Invoice",
             "summary": "€90 due 2026-03-22."},
        ])
        assert "[1] Paperless · 2026-03-22 · Anthropic Max Plan Invoice" in out
        assert "€90 due 2026-03-22" in out

    def test_persons_line_when_present(self):
        out = _format_evidence_block([
            {"title": "T", "persons": ["Homer", "Marge"], "summary": "s"},
        ])
        assert "Persons: Homer, Marge" in out

    def test_persons_line_omitted_when_empty(self):
        out = _format_evidence_block([
            {"title": "T", "persons": [], "summary": "s"},
        ])
        assert "Persons:" not in out

    def test_missing_summary_renders_placeholder(self):
        # Without an explicit "(no summary)" marker the model might
        # quietly skip the hit; the placeholder tells it the hit
        # exists but has no body to lean on.
        out = _format_evidence_block([{"title": "T"}])
        assert "(no summary available)" in out

    def test_multi_hit_separated_by_blank_lines(self):
        out = _format_evidence_block([
            {"title": "A", "summary": "alpha"},
            {"title": "B", "summary": "beta"},
        ])
        # Each hit ends with a blank line so the model sees clear
        # boundaries between numbered stanzas.
        assert "alpha\n\n[2]" in out


class TestBuildSynthesizePrompt:
    """The synthesis prompt template."""

    def test_question_and_evidence_embedded(self):
        prompt = _build_synthesize_prompt(
            "When was the last invoice?",
            [{"title": "Invoice", "date": "2026-03-22", "summary": "due"}],
            "en",
            today="2026-05-23",
        )
        assert "When was the last invoice?" in prompt
        assert "[1]" in prompt
        assert "2026-03-22" in prompt

    def test_language_hint_passed_through(self):
        # The household language drives the response language so a
        # German family doesn't get an English answer from an
        # English-speaking model.
        prompt = _build_synthesize_prompt(
            "x?", [{"title": "y", "summary": "z"}], "de",
            today="2026-05-23",
        )
        assert "language: de" in prompt or "Respond in" in prompt

    def test_deferral_marker_in_rules_for_every_language(self):
        # The deferral marker is the contract the bot keys off to start
        # the deep dive. It must be asked for in a German prompt too,
        # where the deferral sentence itself comes back in German.
        prompt = _build_synthesize_prompt(
            "x?", [{"title": "y", "summary": "z"}], "de",
            today="2026-05-23",
        )
        assert f"{DEFERRAL_MARKER} [1]" in prompt

    def test_today_embedded_for_relative_time(self):
        # The model can't resolve "the last" / "this month" without
        # knowing today's date -- otherwise it answers from its
        # training cutoff and confidently picks the wrong record.
        prompt = _build_synthesize_prompt(
            "Was the last invoice this month?",
            [{"title": "x", "summary": "y"}],
            "en",
            today="2026-05-23",
        )
        assert "2026-05-23" in prompt


# ── Bot-summary extraction from Paperless doc dicts ───────────────────────

class TestExtractBotSummary:
    """Pull the classifier-written note out of a Paperless doc.

    The note shape is set by `_format_classifier_summary`: prose,
    blank line, bulleted facts, blank line, parties, trailing
    `<!-- archivist-bot -->` marker. Tests pin that the marker is
    stripped and non-bot notes are ignored.
    """

    @staticmethod
    def _bot_note(body: str) -> dict:
        return {
            "id": 1,
            "note": body + "\n\n<!-- archivist-bot -->",
        }

    def test_returns_summary_text(self):
        doc = {"notes": [self._bot_note(
            "Invoice from Anthropic for €90.00.\n\n- Number: MDIIDNBM-0006",
        )]}
        out = extract_bot_summary(doc)
        # Marker is gone; trailing whitespace trimmed.
        assert "<!-- archivist-bot -->" not in out
        assert "Invoice from Anthropic" in out
        assert "MDIIDNBM-0006" in out

    def test_returns_empty_when_no_notes(self):
        assert extract_bot_summary({}) == ""
        assert extract_bot_summary({"notes": []}) == ""

    def test_returns_empty_when_only_user_notes(self):
        # A free-text user note (no marker) must NOT be returned --
        # synthesis would otherwise pull arbitrary human prose into
        # the LLM context.
        doc = {"notes": [{"id": 99, "note": "remember to call Marge"}]}
        assert extract_bot_summary(doc) == ""

    def test_skips_user_note_picks_bot_note(self):
        # Mixed list: the bot note must win regardless of position.
        doc = {"notes": [
            {"id": 99, "note": "free text from a user"},
            self._bot_note("Bot summary body"),
        ]}
        assert "Bot summary body" in extract_bot_summary(doc)

    def test_legacy_summary_heading_still_recognised(self):
        # Pre-marker bot notes used `## Summary` etc; the bot-note
        # detector recognises both shapes so old vaults keep working.
        doc = {"notes": [{
            "id": 1,
            "note": "## Summary\nLegacy summary text.",
        }]}
        out = extract_bot_summary(doc)
        assert "Legacy summary text" in out


# ── Whoosh query translation ──────────────────────────────────────────────

class TestToWhooshQuery:
    """Translate chat search input into Whoosh syntax.

    The bug this guards against: a user types `pangasius` expecting the
    doc titled "Pangasiusfilet" to surface, but Whoosh requires either
    a full-token match or an explicit prefix wildcard. Bare-term
    queries miss anything where the token is a compound the analyzer
    doesn't split.
    """

    def test_appends_wildcard_to_bare_token(self):
        # The whole point: "pangasius" alone won't hit the index, but
        # "pangasius*" will prefix-match "pangasiusfilet".
        assert _to_search_query("pangasius") == "pangasius*"

    def test_a_bag_of_words_requires_every_word(self):
        # The parser ORs bare terms, so an unjoined query answers "any of
        # these" when the user meant "all of these". Measured on a real
        # 3.0.4 archive of 24 documents, `homer* car* insurance*` matched
        # 18 of them; the AND form is what makes a second word narrow.
        assert _to_search_query("radlager auto") == "radlager* AND auto*"

    def test_passes_through_existing_wildcard(self):
        # If the caller already wrote query syntax we trust them and
        # don't double-wildcard.
        assert _to_search_query("pangasius*") == "pangasius*"

    def test_an_explicit_operator_is_left_to_the_caller(self):
        # Injecting AND around a caller's own operator produces
        # `fisch* AND OR AND pangasius*`, which the parser rejects with
        # an error rather than a bad result. Keep their structure.
        assert _to_search_query("fisch OR pangasius") == "fisch* OR pangasius*"
        assert _to_search_query("fisch AND NOT pangasius") == "fisch* AND NOT pangasius*"

    def test_passes_through_field_query(self):
        # `field:value` is intentional syntax for restricting a search to
        # one indexed field -- leave it alone.
        assert _to_search_query("title:rezept") == "title:rezept"

    def test_a_quoted_phrase_stays_one_phrase(self):
        # A phrase splits on whitespace like anything else, so joining
        # with AND would emit `"fisch AND rezept"` -- a phrase query for
        # words in that literal order, which matched nothing on a real
        # 3.0.4 archive. Spaces keep the phrase intact.
        assert _to_search_query('"fisch rezept"') == '"fisch rezept"'
        assert _to_search_query('"fisch rezept" pangasius') == '"fisch rezept" pangasius*'

    def test_empty_input_unchanged(self):
        # Defensive: a stray "" must NOT become "*" -- a wildcard alone
        # matches every doc, which is the opposite of a no-op.
        assert _to_search_query("") == ""
        assert _to_search_query("   ") == "   "


# ── Stub collaborators ────────────────────────────────────────────────────

class StubPaperless:
    """In-memory PaperlessAPI stand-in. Records calls for assertions."""

    def __init__(self, tags=None, doc_types=None, correspondents=None,
                 user_id: int | None = 7):
        self.tags = dict(tags or {})
        self.doc_types = dict(doc_types or {})
        self.correspondents = dict(correspondents or {})
        self._next_id = 1000
        self.updates: list[tuple[int, dict]] = []
        self.created_tags: list[tuple[str, str]] = []  # (name, color)
        self.created_doc_types: list[str] = []
        self.created_correspondents: list[str] = []
        # Notes ledger: {doc_id: [{"id": int, "note": str, "user": int}]}.
        # `user_id` is "whoami" for the bot's token — set to None to
        # simulate /users/me/ being unavailable.
        self.user_id = user_id
        self.notes: dict[int, list[dict]] = {}
        self._next_note_id = 5000

    async def get_tags(self):
        return dict(self.tags)

    async def get_doc_types(self):
        return dict(self.doc_types)

    async def get_correspondents(self):
        return dict(self.correspondents)

    async def update_doc(self, doc_id, updates):
        self.updates.append((doc_id, dict(updates)))
        return True

    async def create_tag(self, name, color="#4caf50"):
        tid = self._next_id
        self._next_id += 1
        self.tags[name] = tid
        self.created_tags.append((name, color))
        return tid

    async def create_doc_type(self, name):
        tid = self._next_id
        self._next_id += 1
        self.doc_types[name] = tid
        self.created_doc_types.append(name)
        return tid

    async def create_correspondent(self, name):
        tid = self._next_id
        self._next_id += 1
        self.correspondents[name] = tid
        self.created_correspondents.append(name)
        return tid

    # ── Notes (used by the summary sink) ─────────────────────────────

    async def get_current_user_id(self):
        return self.user_id

    async def list_notes(self, doc_id):
        return [dict(n) for n in self.notes.get(doc_id, [])]

    async def add_note(self, doc_id, text):
        entry = {"id": self._next_note_id, "note": text, "user": self.user_id}
        self._next_note_id += 1
        self.notes.setdefault(doc_id, []).append(entry)
        return True

    async def delete_note(self, doc_id, note_id):
        bucket = self.notes.get(doc_id, [])
        self.notes[doc_id] = [n for n in bucket if n["id"] != note_id]
        return True

    def seed_note(self, doc_id: int, text: str, user: int | None) -> int:
        """Insert a pre-existing note with an explicit owner. Returns its id."""
        nid = self._next_note_id
        self._next_note_id += 1
        self.notes.setdefault(doc_id, []).append(
            {"id": nid, "note": text, "user": user},
        )
        return nid


class StubClassifier:
    """Returns a pre-canned classify/reformat payload or raises."""

    def __init__(self, payload=None, classify_raises=None,
                 reformat_text=None, reformat_raises=None):
        self.payload = payload
        self.classify_raises = classify_raises
        self.reformat_text = reformat_text
        self.reformat_raises = reformat_raises
        self.classify_calls: list[dict] = []
        self.reformat_calls: list[str] = []

    async def classify(self, *, ocr_text, tags, doc_types, correspondents,
                       images=None, ontology_section="",
                       correspondents_section="", persons_section="",
                       date_filed=None, user_hint=None,
                       initial_classification=None, write_in=None):
        self.classify_calls.append({
            "ocr_text": ocr_text, "tags": tags,
            "doc_types": doc_types, "correspondents": correspondents,
            "images": images, "ontology_section": ontology_section,
            "correspondents_section": correspondents_section,
            "persons_section": persons_section,
            "date_filed": date_filed,
            "user_hint": user_hint,
            "initial_classification": initial_classification,
            "write_in": write_in,
        })
        if self.classify_raises:
            raise self.classify_raises
        return self.payload or {}

    async def reformat(self, ocr_text):
        self.reformat_calls.append(ocr_text)
        if self.reformat_raises:
            raise self.reformat_raises
        return self.reformat_text


# ── Fixtures ──────────────────────────────────────────────────────────────

@pytest.fixture
def seeded_paperless():
    """Paperless with a small Springfield-themed taxonomy pre-seeded.

    Tags carry both categories and the closed-set "Person: X" tags so
    enrich_document's topic/person split has something real to match.
    """
    return StubPaperless(
        tags={
            "Insurance": 1, "Shopping": 2, "Medical": 3,
            "Person: Homer": 10, "Person: Marge": 11, "Person: Bart": 12,
        },
        doc_types={"Invoice": 100, "Receipt": 101, "Letter": 102},
        correspondents={"Duff Insurance": 200, "Kwik-E-Mart": 201},
    )


def _doc(doc_id=42, content="Invoice text from Duff Insurance for car insurance.",
         tags=None, document_type=None):
    """Build a Paperless doc dict in the shape the pipeline expects."""
    return {
        "id": doc_id,
        "content": content,
        "tags": list(tags or []),
        "document_type": document_type,
    }


# ── Happy path ────────────────────────────────────────────────────────────

class TestEnrichHappyPath:
    """A well-formed LLM classification flows through to Paperless."""

    @pytest.mark.asyncio
    async def test_the_rooms_language_reaches_the_classifier(self, seeded_paperless):
        """The room a document was sent to can choose the language it is
        filed in (`!config language`). Enrichment hands that choice on."""
        classifier = StubClassifier(payload={"title": "t"})
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            write_in="en",
        )
        assert classifier.classify_calls[0]["write_in"] == "en"

    @pytest.mark.asyncio
    async def test_full_classification_applied(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "Duff Insurance - Kfz-Versicherung 2026 EUR 340",
            "date": "2026-03-15",
            "topics": ["Insurance"],
            "persons": ["Homer"],
            "correspondent": "Duff Insurance",
            "document_type": "Invoice",
            "summary": "Annual renewal.",
            "facts": ["EUR 340.00"],
            "action_items": [],
        })
        doc = _doc(doc_id=42, tags=[])

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        assert result.resolved_topics == ["Insurance"]
        assert result.resolved_persons == ["Homer"]
        assert result.resolved_correspondent == "Duff Insurance"
        assert result.resolved_type == "Invoice"
        assert result.created_new == []
        assert result.llm_error is None

        # One PATCH to Paperless with the full update set
        assert len(seeded_paperless.updates) == 1
        doc_id, updates = seeded_paperless.updates[0]
        assert doc_id == 42
        assert updates["title"] == "Duff Insurance - Kfz-Versicherung 2026 EUR 340"
        assert updates["created"] == "2026-03-15"
        assert updates["correspondent"] == 200  # Duff Insurance id
        assert updates["document_type"] == 100  # Invoice id
        # Tag ids — Insurance + Person: Homer
        assert set(updates["tags"]) == {1, 10}

    @pytest.mark.asyncio
    async def test_multiple_topics_and_persons(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "Family health insurance receipt",
            "topics": ["Insurance", "Medical"],
            "persons": ["Homer", "Marge"],
        })
        doc = _doc(doc_id=43)

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        assert result.resolved_topics == ["Insurance", "Medical"]
        assert sorted(result.resolved_persons) == ["Homer", "Marge"]
        _, updates = seeded_paperless.updates[0]
        assert set(updates["tags"]) == {1, 3, 10, 11}  # Insurance, Medical, Homer, Marge


# ── Empty / missing inputs ────────────────────────────────────────────────

class TestEnrichEmptyContent:
    """Empty or tiny OCR text short-circuits without calling the LLM."""

    @pytest.mark.asyncio
    async def test_empty_content_skips_classify(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "ignored"})
        doc = _doc(content="")

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        assert result.classification == {}
        assert result.resolved_topics == []
        assert classifier.classify_calls == []
        assert seeded_paperless.updates == []

    @pytest.mark.asyncio
    async def test_whitespace_only_skips_classify(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "ignored"})
        doc = _doc(content="   \n\t  ")

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        assert result.classification == {}
        assert classifier.classify_calls == []


class TestEnrichEmptyClassification:
    """Classifier returned {} — no updates, no mistaken creations."""

    @pytest.mark.asyncio
    async def test_empty_payload_applies_nothing(self, seeded_paperless):
        classifier = StubClassifier(payload={})
        doc = _doc()

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        assert result.classification == {}
        assert result.resolved_topics == []
        assert result.resolved_correspondent is None
        assert seeded_paperless.updates == []
        assert seeded_paperless.created_tags == []


# ── LLM errors ────────────────────────────────────────────────────────────

class TestEnrichLLMErrors:
    """Each LLM exception maps to a structured llm_error tuple."""

    @pytest.mark.asyncio
    async def test_unavailable(self, seeded_paperless):
        classifier = StubClassifier(
            classify_raises=LLMUnavailableError("HTTP 502"),
        )
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.llm_error == ("unavailable", "HTTP 502")
        assert result.classification == {}
        assert seeded_paperless.updates == []

    @pytest.mark.asyncio
    async def test_model_missing(self, seeded_paperless):
        classifier = StubClassifier(
            classify_raises=LLMModelNotFoundError("qwen3.5:14b"),
        )
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.llm_error == ("model_missing", "qwen3.5:14b")

    @pytest.mark.asyncio
    async def test_timeout(self, seeded_paperless):
        classifier = StubClassifier(
            classify_raises=LLMTimeoutError("qwen3.5:14b timed out"),
        )
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.llm_error == ("timeout", "qwen3.5:14b timed out")


# ── Fuzzy matching at the apply step ──────────────────────────────────────

class TestEnrichFuzzyMatching:
    """LLM output goes through matching.py before Paperless touches."""

    @pytest.mark.asyncio
    async def test_correspondent_fuzzy_match_avoids_duplicate(self, seeded_paperless):
        # LLM says "Duff Insurance e.V." — should match existing "Duff Insurance", not create new
        classifier = StubClassifier(payload={
            "title": "Invoice", "correspondent": "Duff Insurance e.V.",
        })
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.resolved_correspondent == "Duff Insurance"
        assert seeded_paperless.created_correspondents == []
        _, updates = seeded_paperless.updates[0]
        assert updates["correspondent"] == 200

    @pytest.mark.asyncio
    async def test_topic_fuzzy_match(self, seeded_paperless):
        # "Shopping Groceries" wouldn't fuzzy-match "Shopping" at word boundary
        # with the prefix semantics — but "Insurance" vs "Insurance" is exact.
        classifier = StubClassifier(payload={"topics": ["insurance"]})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.resolved_topics == ["Insurance"]
        assert seeded_paperless.created_tags == []


class TestEnrichCreateNew:
    """Unknown tags/types/correspondents get created — except persons."""

    @pytest.mark.asyncio
    async def test_new_topic_tag_created(self, seeded_paperless):
        classifier = StubClassifier(payload={"topics": ["School"]})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.resolved_topics == ["School"]
        assert seeded_paperless.created_tags == [("School", "#4caf50")]
        assert 'tag "School"' in result.created_new

    @pytest.mark.asyncio
    async def test_new_correspondent_created(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "x", "correspondent": "Springfield Elementary",
        })
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.resolved_correspondent == "Springfield Elementary"
        assert seeded_paperless.created_correspondents == ["Springfield Elementary"]
        assert 'correspondent "Springfield Elementary"' in result.created_new

    @pytest.mark.asyncio
    async def test_new_document_type_created(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "x", "document_type": "Certificate",
        })
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.resolved_type == "Certificate"
        assert seeded_paperless.created_doc_types == ["Certificate"]

    @pytest.mark.asyncio
    async def test_unknown_person_not_created(self, seeded_paperless):
        """Persons are a closed set seeded from users.toml — never mint new."""
        classifier = StubClassifier(payload={"persons": ["Maggie"]})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert result.resolved_persons == []
        # No new "Person: Maggie" tag
        assert all(not name.startswith("Person: ") for name, _ in seeded_paperless.created_tags)


# ── Fresh-reprocess semantics ─────────────────────────────────────────────

class TestEnrichWithThePersonFiles:
    """With person files, people are filed by who they are, not by spelling.

    The files declare everyone the family knows, accounts or not, with
    the names the family uses. A name resolves through those; a person
    who has no `Person:` tag yet (no account, so none was seeded) gets
    one the first time a document names them. Without the files nothing
    changes.
    """

    PEOPLE = [
        Person("homer", "Homer Simpson", account="homer"),
        Person("marge", "Marge Simpson", account="marge"),
        Person("bart", "Bart Simpson", ("Bartholomew",), account="bart"),
        Person("maggie", "Maggie Simpson", ("Margaret",)),
    ]

    @pytest.mark.asyncio
    async def test_an_alias_files_under_the_persons_tag(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "t", "persons": ["Bartholomew"]})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            people=self.PEOPLE,
        )
        assert result.resolved_persons == ["Bart"]

    @pytest.mark.asyncio
    async def test_a_person_without_an_account_gets_a_tag_when_first_named(
            self, seeded_paperless):
        """Maggie has no account and so no seeded tag; she is still family."""
        classifier = StubClassifier(payload={"title": "t", "persons": ["Margaret"]})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            people=self.PEOPLE,
        )
        assert result.resolved_persons == ["Maggie"]
        assert ("Person: Maggie", "#2196f3") in seeded_paperless.created_tags
        assert 'tag "Person: Maggie"' in result.created_new

    @pytest.mark.asyncio
    async def test_a_name_nobody_answers_to_gets_no_person_tag(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "t", "persons": ["Simpson"]})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            people=self.PEOPLE,
        )
        assert result.resolved_persons == []
        assert not seeded_paperless.created_tags

    @pytest.mark.asyncio
    async def test_without_person_files_no_tag_is_created(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "t", "persons": ["Margaret"]})
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert not seeded_paperless.created_tags


class TestEnrichFreshReprocess:
    """enrich_document treats each run as a full fresh classification:
    prior tags are dropped, prior document_type is overwritten."""

    @pytest.mark.asyncio
    async def test_prior_tags_cleared(self, seeded_paperless):
        """Old classified tags don't accumulate on reprocess."""
        classifier = StubClassifier(payload={
            "title": "x", "topics": ["Insurance"], "persons": ["Homer"],
        })
        # Doc had an old classification ("Shopping" + Person: Marge) plus a
        # tag id the user added by hand (#999). All three should go; only
        # the new classification remains.
        doc = _doc(tags=[2, 11, 999])  # Shopping, Person: Marge, stray

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        _, updates = seeded_paperless.updates[0]
        assert set(updates["tags"]) == {1, 10}  # Insurance, Person: Homer
        assert result.resolved_topics == ["Insurance"]
        assert result.resolved_persons == ["Homer"]

    @pytest.mark.asyncio
    async def test_tags_cleared_when_llm_returns_no_categories(self, seeded_paperless):
        """LLM returned a classification but no topics/persons — doc ends
        up with no tags. Matches what a fresh upload with the same LLM
        output would produce."""
        classifier = StubClassifier(payload={"title": "x"})
        doc = _doc(tags=[2, 11])  # had old classification

        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )
        _, updates = seeded_paperless.updates[0]
        assert updates["tags"] == []

    @pytest.mark.asyncio
    async def test_document_type_overwritten(self, seeded_paperless):
        """A prior document_type is replaced with the LLM's pick, not preserved."""
        classifier = StubClassifier(payload={
            "title": "x", "document_type": "Letter",
        })
        doc = _doc(document_type=100)  # Invoice id

        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        _, updates = seeded_paperless.updates[0]
        assert updates["document_type"] == 102  # Letter id
        assert result.resolved_type == "Letter"


# ── Title / date edge cases ───────────────────────────────────────────────

class TestEnrichTitleAndDate:

    @pytest.mark.asyncio
    async def test_title_truncated_to_paperless_limit(self, seeded_paperless):
        from stacklets.docs.bot.pipeline import MAX_TITLE_LENGTH
        long_title = "A" * (MAX_TITLE_LENGTH + 50)
        classifier = StubClassifier(payload={"title": long_title})
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        _, updates = seeded_paperless.updates[0]
        assert len(updates["title"]) == MAX_TITLE_LENGTH

    @pytest.mark.asyncio
    async def test_bad_date_ignored(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "x", "date": "March 2026",  # not ISO
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        _, updates = seeded_paperless.updates[0]
        assert "created" not in updates

    @pytest.mark.asyncio
    async def test_reprocess_does_not_overwrite_created(self, seeded_paperless):
        # On reprocess the LLM's date is ignored — the doc's existing
        # `created` is either the previous pipeline pass's verdict or a
        # human correction, both better than a fresh hallucinated guess.
        classifier = StubClassifier(payload={
            "title": "x", "date": "2015-02-14",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            is_reprocess=True,
        )
        # Either no update at all, or one with no `created` key.
        for _, updates in seeded_paperless.updates:
            assert "created" not in updates

    @pytest.mark.asyncio
    async def test_initial_classify_still_writes_created(self, seeded_paperless):
        # Initial classification path is unchanged — the LLM date
        # replaces Paperless's auto-set upload timestamp.
        classifier = StubClassifier(payload={
            "title": "x", "date": "2026-02-14",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        assert any(
            updates.get("created") == "2026-02-14"
            for _, updates in seeded_paperless.updates
        )

    @pytest.mark.asyncio
    async def test_date_filed_flows_to_classifier(self, seeded_paperless):
        # The caller-supplied anchor (Matrix message timestamp for live
        # uploads, doc.added for reprocess) must reach the classifier so
        # the LLM resolves partial dates against the right reference.
        classifier = StubClassifier(payload={"title": "x"})
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            date_filed="2026-02-15",
        )
        (call,) = classifier.classify_calls
        assert call["date_filed"] == "2026-02-15"

    @pytest.mark.asyncio
    async def test_user_hint_flows_to_classifier(self, seeded_paperless):
        # The user's reply-correction must reach the classifier so the
        # reply-to-reprocess flow actually changes the LLM's output.
        classifier = StubClassifier(payload={"title": "x"})
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            user_hint="this is Marge's, not Homer's",
        )
        (call,) = classifier.classify_calls
        assert call["user_hint"] == "this is Marge's, not Homer's"


# ── Submitter fallback ────────────────────────────────────────────────────

class TestEnrichSubmitterFallback:
    """When the classifier returns no persons, the document is attributed
    to whoever uploaded it. Honours the prompt's `never invent names`
    rule — the uploader is real, the LLM's guess is not.
    """

    @pytest.mark.asyncio
    async def test_falls_back_to_submitter_when_persons_empty(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "Bergchalet Refugium Martius",
            "persons": [],  # doc has no names, classifier obeys the rule
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            submitter_mxid="@homer:test.local",
        )
        # Paperless updates carry the Homer person tag from the fallback.
        _, updates = seeded_paperless.updates[0]
        assert seeded_paperless.tags["Person: Homer"] in updates["tags"]

    @pytest.mark.asyncio
    async def test_no_fallback_when_classifier_named_persons(self, seeded_paperless):
        # Classifier produced explicit names — the submitter fallback
        # does NOT override the LLM's correct identification.
        classifier = StubClassifier(payload={
            "title": "x",
            "persons": ["Marge"],
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            submitter_mxid="@homer:test.local",  # different from Marge
        )
        _, updates = seeded_paperless.updates[0]
        assert seeded_paperless.tags["Person: Marge"] in updates["tags"]
        assert seeded_paperless.tags["Person: Homer"] not in updates["tags"]

    @pytest.mark.asyncio
    async def test_no_fallback_when_submitter_unknown(self, seeded_paperless):
        # No submitter_mxid (CLI reprocess, legacy archivist) — empty
        # persons stays empty rather than guessing.
        classifier = StubClassifier(payload={
            "title": "x",
            "persons": [],
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
        )
        _, updates = seeded_paperless.updates[0]
        # No Person tags in the update set.
        person_tag_ids = {
            seeded_paperless.tags[t] for t in seeded_paperless.tags
            if t.startswith("Person: ")
        }
        assert not (person_tag_ids & set(updates["tags"]))

    @pytest.mark.asyncio
    async def test_submitter_unrecognised_passes_through(self, seeded_paperless):
        # An mxid for a non-family-member (e.g., a guest user with no
        # Person tag) — the fallback returns None and persons stays empty.
        classifier = StubClassifier(payload={
            "title": "x",
            "persons": [],
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(),
            submitter_mxid="@milhouse:test.local",
        )
        _, updates = seeded_paperless.updates[0]
        person_tag_ids = {
            seeded_paperless.tags[t] for t in seeded_paperless.tags
            if t.startswith("Person: ")
        }
        assert not (person_tag_ids & set(updates["tags"]))


# ── Classify input cap ────────────────────────────────────────────────────

class TestEnrichClassifyMaxChars:
    """The classify input cap is configurable and enforced in enrich_document.

    Truncation used to live silently inside Classifier.classify at a
    hardcoded 3000 chars, which quietly chopped long docs (contracts,
    research papers) before the LLM ever saw the bulk of the content.
    The cap is now a pipeline-level concern with a generous default, so
    a deployment with a bigger-context model can lift it in bot.toml.
    """

    @pytest.mark.asyncio
    async def test_long_content_truncated_to_explicit_cap(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "x"})
        doc = _doc(content="y" * 10000)

        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
            classify_max_chars=500,
        )

        (call,) = classifier.classify_calls
        assert len(call["ocr_text"]) == 500

    @pytest.mark.asyncio
    async def test_short_content_passes_through_unchanged(self, seeded_paperless):
        classifier = StubClassifier(payload={"title": "x"})
        doc = _doc(content="Invoice from Duff Insurance")

        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
            classify_max_chars=500,
        )

        (call,) = classifier.classify_calls
        assert call["ocr_text"] == "Invoice from Duff Insurance"

    @pytest.mark.asyncio
    async def test_default_cap_is_generous(self, seeded_paperless):
        """Default must be well above the old 3000 so typical contracts and
        multi-page receipts reach the classifier whole."""
        classifier = StubClassifier(payload={"title": "x"})
        doc = _doc(content="z" * 15000)

        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=doc,
        )

        (call,) = classifier.classify_calls
        assert len(call["ocr_text"]) == 15000


# ── Classify prompt construction ──────────────────────────────────────────

class TestClassifyPromptDateAnchor:
    """The classify prompt carries a `Date filed:` anchor and a
    date-resolution rule so the LLM resolves partial dates from
    documents like a chalet booking that only prints "14 FEBRUAR"
    without a year. Callers feed the relevant date — Matrix message
    timestamp for live uploads, Paperless `added` for reprocess —
    so reprocessing weeks later doesn't shift the anchor."""

    def test_date_filed_appears_when_supplied(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
            date_filed="2026-02-15",
        )
        assert "Date filed: 2026-02-15" in prompt

    def test_date_filed_defaults_to_today(self):
        # No `date_filed=` → the prompt falls back to the system
        # date so the LLM still has an anchor. Callers should pass a
        # specific date when one is available.
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
        )
        assert "Date filed:" in prompt

    def test_date_resolution_rule_present(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
            date_filed="2026-05-20",
        )
        # Rule must tell the LLM to use the reference date for missing
        # years and to consider forward-looking documents (bookings,
        # reservations) vs. backward-looking ones (invoices, receipts).
        assert "DATE:" in prompt
        assert "forward-looking" in prompt
        assert "backward-looking" in prompt


class TestClassifyPromptUserHint:
    """The user's accompanying note -- a fresh upload caption, a scan
    session opener, or a reply-to-correct on a prior filing -- rides
    on the prompt as a `User context` block. It is treated as
    supplementary evidence that shapes the summary, disambiguates
    persons/correspondent, and steers the title -- without
    overriding direct document evidence."""

    def test_hint_appears_when_supplied(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
            user_hint="actually this is for Marge, not Homer",
        )
        assert "User context" in prompt
        assert "actually this is for Marge, not Homer" in prompt
        # The framing must steer the LLM toward weaving the note into
        # the summary rather than treating it as a verbatim quote.
        assert "SUMMARY" in prompt
        assert "supplementary evidence" in prompt

    def test_no_block_when_hint_is_missing(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
        )
        # Default classification path produces the same prompt as before;
        # the user-context section only appears when the human spoke.
        assert "User context — what the human" not in prompt

    def test_blank_hint_is_treated_as_missing(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
            user_hint="   \n  ",
        )
        assert "User context — what the human" not in prompt


class TestClassifyPromptVisionRule:
    """When the bot attaches an image, the OCR text may contain template
    footers or hidden text layers that conflict with what the model sees.
    The prompt directs the model to prefer the image for conflicts."""

    def test_vision_over_ocr_rule_present(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
        )
        assert "VISION VS OCR" in prompt
        assert "prefer the image" in prompt


class TestClassifyPromptPersonsRule:
    """The persons rule forbids inventing names. When the document
    specifies a group only by count or role (e.g., '2 Erwachsene,
    2 Kinder') the LLM must return []; the system falls back to the
    submitter rather than letting the model guess."""

    def test_no_invention_rule_present(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        prompt = _build_classify_prompt(
            ocr_text="x", person_names=[], category_tags=[],
            doc_types=[], correspondents=[],
        )
        # Must explicitly forbid guessing, with a headcount as the
        # canonical "do not invent" case. The worked example is now
        # supplied in the household's language, so this asserts the rule
        # rather than the wording of the example.
        assert "NEVER guess" in prompt
        assert "headcount" in prompt
        # Mentions the submitter fallback so the model knows empty
        # is the right answer when names aren't in the text.
        assert "fallback" in prompt.lower()

    def test_the_headcount_example_follows_the_household_language(self):
        from stacklets.docs.bot.pipeline import _build_classify_prompt
        common = dict(ocr_text="x", person_names=[], category_tags=[],
                      doc_types=[], correspondents=[])
        assert "2 adults, 2 children" in _build_classify_prompt(**common, lang="en")
        assert "2 Erwachsene, 2 Kinder" in _build_classify_prompt(**common, lang="de")


# ── Reformat ──────────────────────────────────────────────────────────────

class TestReformatDocument:

    @pytest.mark.asyncio
    async def test_reformat_success_patches_content(self, seeded_paperless):
        classifier = StubClassifier(reformat_text="# Clean markdown\n\nbody")
        updated = await reformat_document(
            paperless=seeded_paperless, classifier=classifier,
            doc_id=42, ocr_text="messy\nOCR",
        )
        assert updated == "# Clean markdown\n\nbody"
        assert seeded_paperless.updates == [(42, {"content": "# Clean markdown\n\nbody"})]

    @pytest.mark.asyncio
    async def test_reformat_returns_none_leaves_content_alone(self, seeded_paperless):
        classifier = StubClassifier(reformat_text=None)
        updated = await reformat_document(
            paperless=seeded_paperless, classifier=classifier,
            doc_id=42, ocr_text="original",
        )
        assert updated is None
        assert seeded_paperless.updates == []

    @pytest.mark.asyncio
    async def test_reformat_too_short_treated_as_failure(self, seeded_paperless):
        """LLM occasionally returns a token or empty string — guard against it."""
        classifier = StubClassifier(reformat_text="ok")
        updated = await reformat_document(
            paperless=seeded_paperless, classifier=classifier,
            doc_id=42, ocr_text="original",
        )
        assert updated is None
        assert seeded_paperless.updates == []


# ── Summary formatter ─────────────────────────────────────────────────────

class TestSummaryFormatter:
    """_format_classifier_summary is a pure function: classification dict
    plus resolved-parties context → Markdown or None.
    """

    def _fmt(self, classification, *, persons=None, correspondent=None):
        from stacklets.docs.bot.pipeline import _format_classifier_summary
        return _format_classifier_summary(
            classification,
            resolved_persons=persons or [],
            resolved_correspondent=correspondent,
        )

    def test_full_payload_renders_all_sections(self):
        text = self._fmt(
            {
                "summary": "Kfz-Versicherung Jahresbeitrag.",
                "facts": ["Total: EUR 340", "Policy: #12345"],
                # action_items deliberately included — must NOT appear in output.
                "action_items": [{"action": "pay", "due": "2026-04-30"}],
            },
            persons=["Homer"],
            correspondent="Duff Insurance",
        )
        # No section headings — prose, bulleted facts, parties line all
        # separated by blank lines. The structure is obvious from shape.
        assert "Kfz-Versicherung Jahresbeitrag." in text
        assert "- Total: EUR 340\n- Policy: #12345" in text
        assert "Duff Insurance → Homer" in text
        # Headings the old format used must NOT appear — they forced an
        # English label onto non-English content.
        assert "## Summary" not in text
        assert "## Facts" not in text
        assert "## Parties" not in text
        # Action items never made it into the Paperless note.
        assert "Action" not in text
        assert "pay" not in text

    def test_summary_only(self):
        text = self._fmt({"summary": "Kurze Notiz."})
        # Prose first, marker last. Nothing else.
        assert text == "Kurze Notiz.\n\n<!-- archivist-bot -->"

    def test_facts_skip_empty_strings(self):
        text = self._fmt({"summary": "x", "facts": ["Total: EUR 5", "", "  "]})
        # Only the real fact gets a bullet — empty strings drop out.
        # Counting bullet lines in the body before the marker (the
        # marker itself contains a dash-space and would otherwise be
        # counted).
        body = text.rsplit("\n\n<!--", 1)[0]
        assert body.count("\n- ") == 1
        assert "Total: EUR 5" in text

    def test_parties_correspondent_only(self):
        text = self._fmt({"summary": "x"}, correspondent="Duff Insurance")
        assert "Duff Insurance" in text
        assert "→" not in text

    def test_parties_persons_only(self):
        text = self._fmt({"summary": "x"}, persons=["Homer", "Marge"])
        assert "Homer, Marge" in text
        assert "→" not in text

    def test_returns_none_when_nothing_to_say(self):
        assert self._fmt({}) is None
        assert self._fmt({"summary": "", "facts": []}) is None

    def test_parties_alone_still_writes(self):
        """Even with no summary prose, a sender → recipient line is useful
        context on a bare doc."""
        text = self._fmt({}, persons=["Homer"], correspondent="Duff Insurance")
        assert text == "Duff Insurance → Homer\n\n<!-- archivist-bot -->"

    def test_sections_separated_by_blank_lines(self):
        # Without headings, blank lines do the work of section
        # boundaries. Two newlines between every block.
        text = self._fmt(
            {"summary": "Prose.", "facts": ["A", "B"]},
            persons=["Homer"], correspondent="Duff Insurance",
        )
        # Prose → blank → facts → blank → parties → blank → marker.
        assert text == (
            "Prose.\n\n"
            "- A\n- B\n\n"
            "Duff Insurance → Homer\n\n"
            "<!-- archivist-bot -->"
        )

    def test_marker_trails_the_note(self):
        # The sweep on next reprocess looks for the marker anywhere
        # in the note (it lives on the last line in current output).
        text = self._fmt({"summary": "x"})
        assert text.endswith("<!-- archivist-bot -->")


# ── Summary write path ────────────────────────────────────────────────────

class TestSummaryWrite:
    """enrich_document writes the summary as a Paperless note and replaces
    the bot's prior summary on reclassify without touching human notes.
    """

    @pytest.mark.asyncio
    async def test_summary_written_on_classify(self, seeded_paperless):
        classifier = StubClassifier(payload={
            "title": "x",
            "summary": "Annual premium renewal.",
            "facts": ["Total: EUR 340"],
            "correspondent": "Duff Insurance",
            "persons": ["Homer"],
        })
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )
        assert result.summary is not None
        assert "Annual premium renewal." in result.summary
        assert "- Total: EUR 340" in result.summary
        assert "Duff Insurance → Homer" in result.summary
        notes = seeded_paperless.notes[42]
        assert len(notes) == 1
        assert notes[0]["note"] == result.summary

    @pytest.mark.asyncio
    async def test_no_summary_when_formatter_returns_none(self, seeded_paperless):
        """Thin classification (no summary, no facts, no parties) writes nothing."""
        classifier = StubClassifier(payload={"title": "x"})
        result = await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )
        assert result.summary is None
        assert seeded_paperless.notes.get(42, []) == []

    @pytest.mark.asyncio
    async def test_reclassify_replaces_bot_summary(self, seeded_paperless):
        """A prior classifier-shaped note is deleted; the new one lands fresh."""
        old_id = seeded_paperless.seed_note(
            42, "## Summary\nOld take.", user=7,
        )

        classifier = StubClassifier(payload={
            "title": "x", "summary": "New take.",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )

        notes = seeded_paperless.notes[42]
        assert len(notes) == 1
        assert notes[0]["id"] != old_id
        assert "New take." in notes[0]["note"]

    @pytest.mark.asyncio
    async def test_reclassify_sweeps_multiple_prior_bot_notes(self, seeded_paperless):
        """Every classifier-shaped note is removed — not just one — so
        repeated reprocessing can't accumulate stale summaries."""
        first = seeded_paperless.seed_note(42, "## Summary\nFirst pass.", user=7)
        second = seeded_paperless.seed_note(42, "## Facts\n- old", user=7)

        classifier = StubClassifier(payload={
            "title": "x", "summary": "Third pass.",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )

        ids = {n["id"] for n in seeded_paperless.notes[42]}
        assert first not in ids
        assert second not in ids
        # New summary lands.
        assert any("Third pass." in n["note"] for n in seeded_paperless.notes[42])

    @pytest.mark.asyncio
    async def test_reclassify_leaves_human_notes(self, seeded_paperless):
        """A free-text user note (no `##` heading) survives reprocessing
        regardless of who Paperless says wrote it. The content signature
        is the source of truth, not ownership."""
        human_id = seeded_paperless.seed_note(42, "My personal note.", user=99)
        bot_old_id = seeded_paperless.seed_note(
            42, "## Summary\nOld bot summary.", user=7,
        )

        classifier = StubClassifier(payload={
            "title": "x", "summary": "Fresh summary.",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )

        ids = {n["id"] for n in seeded_paperless.notes[42]}
        assert human_id in ids          # human note survived
        assert bot_old_id not in ids    # bot's prior summary was swept

    @pytest.mark.asyncio
    async def test_sweep_is_independent_of_user_field(self, seeded_paperless):
        """Even when Paperless returns no usable user_id (the ownership
        check is offline), classifier-shaped notes are still swept.
        That's the fix for the bug where repeated reprocessing piled
        up stale summaries."""
        seeded_paperless.user_id = None
        seeded_paperless.seed_note(42, "## Summary\nOld summary.", user=99)

        classifier = StubClassifier(payload={
            "title": "x", "summary": "New summary.",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )

        notes = seeded_paperless.notes[42]
        # Old swept, new added — exactly one note remains.
        assert len(notes) == 1
        assert "New summary." in notes[0]["note"]

    @pytest.mark.asyncio
    async def test_marker_tagged_notes_are_swept(self, seeded_paperless):
        """A note carrying the marker is removed even when its content
        doesn't match the legacy heading shape — the marker is the
        forward-compatible signal."""
        marker_id = seeded_paperless.seed_note(
            42,
            "Some new shape we might add later.\n\n<!-- archivist-bot -->",
            user=7,
        )
        classifier = StubClassifier(payload={
            "title": "x", "summary": "Fresh take.",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )
        ids = {n["id"] for n in seeded_paperless.notes[42]}
        assert marker_id not in ids

    @pytest.mark.asyncio
    async def test_new_notes_carry_the_marker(self, seeded_paperless):
        """Fresh classifier notes ship with the marker so the next
        reprocess can identify and sweep them."""
        classifier = StubClassifier(payload={
            "title": "x", "summary": "First pass.",
        })
        await enrich_document(
            paperless=seeded_paperless, classifier=classifier, doc=_doc(doc_id=42),
        )
        (note,) = seeded_paperless.notes[42]
        assert note["note"].endswith("<!-- archivist-bot -->")


# ── Classify-with-images decision logic ───────────────────────────────────
#
# Whether `classify()` passes its images through to the LLM depends on the
# cached vision-capability answer for the resolved model. The wire-format
# specifics (data: URL encoding, multipart content shape) and the probe
# itself live in `stack.ai.client` and are covered by `test_ai_client.py`
# — we test only the Classifier-side decision here.


from stacklets.docs.bot.pipeline import DEFAULT_CLASSIFY_MAX_CHARS, Classifier, ImageAttachment  # noqa: E402
from stack.ai.client import ModelCapabilities  # noqa: E402


class _StubLLM:
    """Records each `complete()` call and returns a canned response.

    Stands in for `stack.ai.client.LLM` so the Classifier tests can
    assert what was passed without spinning up an httpserver. Vision
    answers come from the injected `capabilities` cache so tests can
    pre-seed True/False to skip the probe entirely.
    """

    def __init__(self, *, response: str = '{"title": "t"}',
                 capabilities: ModelCapabilities | None = None,
                 model: str = "stub-model"):
        self.capabilities = capabilities or ModelCapabilities()
        self._response = response
        self._model = model
        self.calls: list[dict] = []

    async def complete(self, role, prompt, *, images=None,
                       json_mode=False, model_override=None, temperature=None,
                       max_tokens=None, timeout=None):
        self.calls.append({
            "role": role, "prompt": prompt, "images": images,
            "json_mode": json_mode, "model_override": model_override,
            "temperature": temperature, "max_tokens": max_tokens,
        })
        return self._response

    async def has_vision(self, *, role="classifier", model_override=None):
        # Mirror the real LLM: cache-only here, never probe — tests that
        # need a probe outcome should pre-record on `capabilities`.
        cached = self.capabilities.supports_vision(self._model)
        return bool(cached) if cached is not None else False

    async def aclose(self) -> None:
        pass


def _make_classifier(*, response: str = '{"title": "t"}',
                     capabilities: ModelCapabilities | None = None) -> Classifier:
    stub = _StubLLM(response=response, capabilities=capabilities)
    c = Classifier(stub)  # type: ignore[arg-type]
    c._stub = stub  # type: ignore[attr-defined]  exposed for assertions
    return c


class TestClassifierFromEndpoint:
    """Constructor guards — must not silently fall through to api.openai.com."""

    def test_empty_url_raises_unavailable(self):
        # If the bot env didn't render an [ai] endpoint, the SDK would
        # default base_url to api.openai.com. The family server's whole
        # premise is "stays on the LAN unless I told it not to" — bail
        # loudly with a setup hint instead of silently routing OCR off-host.
        with pytest.raises(LLMUnavailableError):
            Classifier.from_endpoint("")

    def test_whitespace_only_url_raises_unavailable(self):
        # Same guard, defending against a trailing-slash-only config value
        # that strips down to empty.
        with pytest.raises(LLMUnavailableError):
            Classifier.from_endpoint("/")

    def test_waits_as_long_as_every_other_model_call(self):
        # Given a large document, when the model reads it for longer than
        # the SDK's 600 s default, then the classifier still waits, as long
        # as every client LLM.from_env builds (see #74).
        classifier = Classifier.from_endpoint("http://omlx.local/v1")
        assert classifier.llm._client.timeout == 900.0


class TestClassifyWithImage:
    """`classify` attaches images only when the cached vision answer is True."""

    @pytest.mark.asyncio
    async def test_text_only_when_no_images(self):
        c = _make_classifier()
        await c.classify(
            ocr_text="some text", tags={}, doc_types={}, correspondents={},
        )
        call = c._stub.calls[0]
        assert call["images"] is None
        assert "some text" in call["prompt"]

    @pytest.mark.asyncio
    async def test_images_attached_when_vision_supported(self):
        caps = ModelCapabilities()
        caps.record_vision("stub-model", True)
        c = _make_classifier(capabilities=caps)
        img = ImageAttachment(data=b"\x89PNG\r\n", mime="image/png")
        await c.classify(
            ocr_text="some text", tags={}, doc_types={}, correspondents={},
            images=[img],
        )
        assert c._stub.calls[0]["images"] == [img]

    @pytest.mark.asyncio
    async def test_multiple_images_all_attached(self):
        caps = ModelCapabilities()
        caps.record_vision("stub-model", True)
        c = _make_classifier(capabilities=caps)
        imgs = [
            ImageAttachment(data=b"p1", mime="image/png"),
            ImageAttachment(data=b"p2", mime="image/png"),
        ]
        await c.classify(
            ocr_text="some text", tags={}, doc_types={}, correspondents={},
            images=imgs,
        )
        assert c._stub.calls[0]["images"] == imgs

    @pytest.mark.asyncio
    async def test_images_dropped_when_vision_unsupported(self):
        # Cached vision=False → images are silently dropped, request is
        # text-only. The intent is degradation, not error.
        caps = ModelCapabilities()
        caps.record_vision("stub-model", False)
        c = _make_classifier(capabilities=caps)
        await c.classify(
            ocr_text="some text", tags={}, doc_types={}, correspondents={},
            images=[ImageAttachment(data=b"\x89PNG\r\n", mime="image/png")],
        )
        assert c._stub.calls[0]["images"] is None

    @pytest.mark.asyncio
    async def test_non_image_mime_filtered(self):
        # Defensive: caller passes an attachment but mime says it isn't
        # an image — that single attachment is filtered out, falling back
        # to text-only rather than risk a malformed multimodal payload.
        caps = ModelCapabilities()
        caps.record_vision("stub-model", True)
        c = _make_classifier(capabilities=caps)
        await c.classify(
            ocr_text="some text", tags={}, doc_types={}, correspondents={},
            images=[ImageAttachment(data=b"binary", mime="application/pdf")],
        )
        assert c._stub.calls[0]["images"] is None


# Pessimistic on purpose, as for the transcript polish: German compounds
# and OCR noise tokenize denser than English prose. A cap measured with
# this ratio fits the answer under any real tokenizer.
_CHARS_PER_TOKEN = 3


def _itemised_receipt_answer(line_items: int) -> str:
    """The classify answer for a long till receipt, one fact per item."""
    import json
    return json.dumps({
        "title": "Kwik-E-Mart Kassenbon",
        "date": "2026-09-14",
        "correspondent": "Kwik-E-Mart",
        "document_type": "Kassenbon",
        "tags": ["Einkauf", "Lebensmittel"],
        "persons": ["Marge"],
        "correspondent_facts": [
            "Adresse: 742 Evergreen Terrace, Springfield",
            "Telefon: +1 555 0100",
        ],
        "summary": "Kassenbon von Kwik-E-Mart vom 14.09.2026 für Marge "
                   "über EUR 412,80. Wocheneinkauf mit Getränken und "
                   "Haushaltswaren.",
        "facts": ["Summe: EUR 412,80", "Bon-Nr.: 0042-1187"] + [
            f"Artikel Nr. {i} Squishee Kirsch groß 2x EUR 3,49"
            for i in range(line_items)
        ],
        "action_items": [],
    }, ensure_ascii=False, indent=2)


class TestAnswersAreBounded:
    """Every answer the archivist asks for has a size known in advance,
    so every call carries an output cap. Without one, a model that
    repeats itself generates until the client timeout, and the server
    plans memory for its own default, which on oMLX is the whole context
    window. The cap must still fit the largest correct answer: one set
    too low truncates the JSON, and the document is filed unclassified."""

    @pytest.mark.asyncio
    async def test_classify_has_room_for_a_receipt_with_150_line_items(self):
        c = _make_classifier()
        await c.classify(
            ocr_text="Kassenbon", tags={}, doc_types={}, correspondents={},
        )
        answer = _itemised_receipt_answer(line_items=150)
        cap = c._stub.calls[0]["max_tokens"]
        assert cap is not None
        assert cap >= len(answer) / _CHARS_PER_TOKEN

    @pytest.mark.asyncio
    async def test_capture_has_room_for_a_full_article_digest(self):
        """The capture prompt asks for up to 400 words of summary on a
        long article, and facts without a count limit."""
        import json
        c = _make_classifier()
        await c.classify_capture(text="article", person_names=["Lisa"])
        answer = json.dumps({
            "title": "Saxophon-Wartung: Blätter, Polster und Korken",
            "summary": " ".join(["Holzblasinstrument"] * 400),
            "facts": [f"Fakt {i}: Rico-Blatt Stärke 2,5 kostet EUR 3,20 "
                      f"pro Stück im Zehnerpack" for i in range(30)],
            "tags": ["saxophon", "instrumentenpflege", "blaetter"],
            "persons": ["Lisa"],
        }, ensure_ascii=False, indent=2)
        cap = c._stub.calls[0]["max_tokens"]
        assert cap is not None
        assert cap >= len(answer) / _CHARS_PER_TOKEN

    @pytest.mark.asyncio
    async def test_reformat_has_room_for_the_longest_document_it_is_given(self):
        """Reformat returns the whole text again, with Markdown added."""
        c = _make_classifier(response="text")
        ocr = "Rechnung Nr. 4711 Springfield Kraftwerk " * 600
        await c.reformat(ocr)
        cap = c._stub.calls[0]["max_tokens"]
        assert cap is not None
        assert cap >= DEFAULT_CLASSIFY_MAX_CHARS / _CHARS_PER_TOKEN

    @pytest.mark.asyncio
    async def test_reformat_cap_follows_the_document_length(self):
        """A one-page letter must not reserve room for a 20-page contract."""
        c = _make_classifier(response="text")
        await c.reformat("Lieber Homer, " * 20)
        await c.reformat("Lieber Homer, " * 1000)
        short_cap, long_cap = (call["max_tokens"] for call in c._stub.calls)
        assert short_cap < long_cap

    @pytest.mark.asyncio
    async def test_a_recall_answer_is_bounded(self):
        c = _make_classifier(response="answer")
        await c.synthesize_answer(
            "Wann ist die Kfz-Versicherung fällig?",
            [{"title": "Kfz-Versicherung 2026", "summary": "Fällig 01.10."}],
        )
        # The prompt asks for one sentence when that answers it. This is
        # a long answer: about 330 words that cite their sources.
        answer = "Die Kfz-Versicherung für den Wagen ist am 1. Oktober fällig [1]. " * 30
        cap = c._stub.calls[0]["max_tokens"]
        assert cap is not None
        assert cap >= len(answer) / _CHARS_PER_TOKEN


class TestTheClassifierPicksTheLanguage:
    """The classifier writes in the household language unless the room
    chose another (`write_in`): a language code, or "source" to keep the
    content's own language. "default" and no choice both mean the
    household language."""

    @staticmethod
    def _german_household():
        stub = _StubLLM()
        return Classifier(stub, language="de"), stub  # type: ignore[arg-type]

    @pytest.mark.asyncio
    async def test_a_capture_is_written_in_the_household_language(self):
        c, stub = self._german_household()
        await c.classify_capture(text="", person_names=["Homer"])
        assert "in German, whatever language" in stub.calls[0]["prompt"]

    @pytest.mark.asyncio
    async def test_default_is_the_household_language(self):
        c, stub = self._german_household()
        await c.classify_capture(text="x", person_names=[], write_in="default")
        assert "in German, whatever language" in stub.calls[0]["prompt"]

    @pytest.mark.asyncio
    async def test_a_room_language_wins_and_brings_its_own_examples(self):
        """English output with German examples would undo #86: a model
        copies the examples it is shown."""
        c, stub = self._german_household()
        await c.classify_capture(text="x", person_names=[], write_in="en")
        prompt = stub.calls[0]["prompt"]
        assert "in English, whatever language" in prompt
        assert "wäschesack" not in prompt

    @pytest.mark.asyncio
    async def test_source_keeps_the_contents_language(self):
        c, stub = self._german_household()
        await c.classify_capture(text="x", person_names=[], write_in="source")
        assert "the content's own language" in stub.calls[0]["prompt"]

    @pytest.mark.asyncio
    async def test_a_document_is_filed_in_the_household_language(self):
        c, stub = self._german_household()
        await c.classify(ocr_text="Factura", tags={}, doc_types={}, correspondents={})
        assert "in German, whatever language" in stub.calls[0]["prompt"]

    @pytest.mark.asyncio
    async def test_a_document_room_can_choose_another_language(self):
        c, stub = self._german_household()
        await c.classify(ocr_text="Factura", tags={}, doc_types={},
                         correspondents={}, write_in="en")
        assert "in English, whatever language" in stub.calls[0]["prompt"]


# The recall-mode query rewrite used to be tested here. It now lives in
# memory, which owns the vault it searches, and so do its tests:
# tests/memory/unit/test_memory_query_rewrite.py.


# ── PaperlessAPI.wait_task — task-status polling ──────────────────────
#
# Paperless-ngx changed the /api/tasks/ response shape (paginated
# envelope, lowercase status, related_document_ids). wait_task must read
# the doc id out of the current shape AND stay tolerant of the older one,
# since the image tag isn't guaranteed across upgrades.


class _FakeTasksResp:
    """One aiohttp response, usable as an async context manager."""

    def __init__(self, status: int, payload):
        self.status = status
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self):
        return self._payload


class _FakeTasksSession:
    """Minimal aiohttp stand-in: every GET returns the same task payload."""

    def __init__(self, payload, status: int = 200):
        self._payload = payload
        self._status = status
        self.calls = 0

    def get(self, _url, headers=None):
        self.calls += 1
        return _FakeTasksResp(self._status, self._payload)


def _api(session) -> PaperlessAPI:
    return PaperlessAPI(session, "http://paperless", "tok")


class TestWaitTask:
    """wait_task resolves a finished task to its document id."""

    async def test_current_shape_paginated_lowercase(self):
        # The shape a live Paperless-ngx returns today: a paginated
        # envelope, status "success", doc id under related_document_ids.
        payload = {
            "count": 1,
            "results": [{
                "task_id": "abc",
                "status": "success",
                "result_data": {"document_id": 6},
                "related_document_ids": [6],
            }],
        }
        api = _api(_FakeTasksSession(payload))
        assert await api.wait_task("abc", timeout=5) == 6

    async def test_legacy_shape_bare_list_uppercase(self):
        # Older Paperless: a bare list, uppercase SUCCESS, doc id under
        # related_document. Still supported so an upgrade can't strand us.
        payload = [{
            "task_id": "abc",
            "status": "SUCCESS",
            "related_document": 42,
        }]
        api = _api(_FakeTasksSession(payload))
        assert await api.wait_task("abc", timeout=5) == 42

    async def test_a_2x_duplicate_is_a_failed_task_naming_the_twin(self):
        # Paperless 2.20.15 (documents/consumer.py, pre_check_duplicate)
        # fails the task with the literal text
        #   "Not consuming {filename}: It is a duplicate of {title} (#{pk})."
        # and the 2.x tasks endpoint returned a bare, unpaginated list.
        payload = [{
            "task_id": "abc",
            "status": "FAILURE",
            "result": "Not consuming dupe.pdf: It is a duplicate of Prior (#7).",
        }]
        api = _api(_FakeTasksSession(payload))
        with pytest.raises(PaperlessDuplicateError) as exc:
            await api.wait_task("abc", timeout=5)
        assert exc.value.doc_id == 7
        assert exc.value.title == "Prior"


# ── Duplicate rejection across the 3.0 redesign ──────────────────────────
#
# Paperless 3.0 replaced the free-text duplicate rejection with a
# structured one. The default API version (v10) serves a paginated
# envelope and defines no `result` field at all, so the twin is named
# only by `result_data.duplicate_of`.
#
# The sharp edge is `related_document_ids`: on a *rejected* upload it
# holds the id of the document already on file. Read a document id
# before checking for a duplicate and the caller silently files the
# user's upload under a document they never uploaded.
#
# The payload below is not written from the upstream source. It was
# captured from a real Paperless-ngx 3.0.4 by uploading the same file
# twice and dumping `/api/tasks/?task_id=...` verbatim. That distinction
# is not academic: reading the source suggested a duplicate task ends as
# `status: "success"` with no related documents, and the live server
# reports `failure` with the twin's id present. The e2e in
# tests/e2e/test_archivist_paperless_api_e2e.py::TestTaskApiShape
# is what keeps this honest when upstream moves again.
_V3_DUPLICATE_TASK = {
    "count": 1,
    "next": None,
    "previous": None,
    "results": [{
        "id": 19,
        "task_id": "abc",
        "task_type": "consume_file",
        "task_type_display": "Consume File",
        "trigger_source": "api_upload",
        "status": "failure",
        "status_display": "Failure",
        "input_data": {"filename": "probe.txt", "mime_type": "text/plain"},
        "result_data": {"duplicate_of": 7, "duplicate_in_trash": False},
        "related_document_ids": [7],
        "acknowledged": False,
        "owner": 2,
    }],
}


@pytest.fixture
async def paperless_over_http(httpserver):
    """A PaperlessAPI talking to a real HTTP server over real aiohttp.

    The duplicate path makes a second call (it looks the twin's title up
    to name it in chat), so a stub that only answers /api/tasks/ would
    quietly mask a broken lookup.
    """
    import aiohttp
    async with aiohttp.ClientSession() as session:
        yield PaperlessAPI(session, httpserver.url_for("").rstrip("/"), "tok")


class TestPaperlessDuplicateAcross3xShapes:
    """wait_task recognises a duplicate however the running image reports it."""

    async def test_a_3x_duplicate_is_a_successful_task_carrying_result_data(
        self, httpserver, paperless_over_http,
    ):
        httpserver.expect_request("/api/tasks/").respond_with_json(
            _V3_DUPLICATE_TASK)
        httpserver.expect_request("/api/documents/7/").respond_with_json(
            {"id": 7, "title": "Duff Insurance 2026"})

        with pytest.raises(PaperlessDuplicateError) as exc:
            await paperless_over_http.wait_task("abc", timeout=5)
        assert exc.value.doc_id == 7
        assert exc.value.title == "Duff Insurance 2026"

    async def test_a_duplicate_still_reports_when_the_title_cannot_be_read(
        self, httpserver, paperless_over_http,
    ):
        """The title is decoration; the id is the answer. A document the
        bot cannot read back must still produce "already filed" rather
        than degrade into a generic upload failure."""
        httpserver.expect_request("/api/tasks/").respond_with_json(
            _V3_DUPLICATE_TASK)
        httpserver.expect_request("/api/documents/7/").respond_with_data(
            "", status=404)

        with pytest.raises(PaperlessDuplicateError) as exc:
            await paperless_over_http.wait_task("abc", timeout=5)
        assert exc.value.doc_id == 7
        assert exc.value.title is None

    async def test_the_3x_duplicate_is_invisible_to_the_2x_text_match(self):
        """Guards the guard.

        The sibling tests would also pass if the old failure-text path
        were quietly catching the 3.x payload, and we would believe the
        migration was a no-op. It is not: the task is still a failure,
        but there is no message left to scrape, so the structured
        `result_data` read is doing all the work.
        """
        task = _V3_DUPLICATE_TASK["results"][0]
        assert "result" not in task, "v10 tasks carry no free-text result to scrape"
        assert not _DUPLICATE_RE.search(str(task.get("result") or ""))
        assert _task_duplicate_id(task) == 7

    async def test_a_rejected_duplicate_never_reads_back_as_a_filed_document(self):
        """The reason the duplicate check runs before any doc-id read.

        3.x sets `related_document_ids` to the twin on a *rejected*
        upload. Nothing in the payload distinguishes that from a
        successful filing except `result_data`, so a caller that reads
        the id first would report the user's upload as filed under a
        document that was already there.
        """
        task = _V3_DUPLICATE_TASK["results"][0]
        assert _task_document_id(task) == 7, (
            "the twin's id really is sitting where a filed doc id would be"
        )
        assert _task_duplicate_id(task) == 7

    async def test_a_normal_filing_is_not_mistaken_for_a_duplicate(
        self, httpserver, paperless_over_http,
    ):
        """A successful consume carries result_data too. Reading
        `duplicate_of` off it must not fire on `document_id`."""
        httpserver.expect_request("/api/tasks/").respond_with_json({
            "count": 1,
            "results": [{
                "task_id": "abc",
                "status": "success",
                "result_data": {"document_id": 6},
                "related_document_ids": [6],
            }],
        })
        assert await paperless_over_http.wait_task("abc", timeout=5) == 6


class TestACaptureAnswerSaysWhichPromptTemplateMadeIt:
    """The card's sidecar records a short hash of the prompt's skeleton
    (ADR-018 §3, `made.prompt_template`): the same for every note, day and
    to-do list the same template is used for, another when the template's
    wording changes or the prompt takes another of its branches."""

    NOTE = dict(person_names=["Marge"], extract_action_items=True, clean_words=True)

    async def _template(self, **call) -> str:
        c = _make_classifier()
        return (await c.classify_capture(**{**self.NOTE, **call}))["prompt_template"]

    @pytest.mark.asyncio
    async def test_other_notes_and_to_do_lists_have_the_same_template(self):
        one = await self._template(text="buy milk b4 sat", current_list="- [ ] Eier",
                                   existing_tags=["groceries"], user_hint="for the party")
        two = await self._template(text="call Moe abt the tab", current_list="- [ ] Zelt\n- [x] Grill",
                                   existing_tags=["bar", "moe"], user_hint="Marge: it is Friday",
                                   person_names=["Homer", "Bart"])
        assert one == two

    def test_another_day_has_the_same_template(self):
        from stacklets.docs.bot.pipeline import capture_prompt_template
        args = dict(text="buy milk", person_names=["Marge"], clean_words=False)
        assert (capture_prompt_template(**args, today="2026-10-21")
                == capture_prompt_template(**args, today="2026-12-24"))

    @pytest.mark.asyncio
    async def test_a_change_to_the_templates_wording_is_another_template(self, monkeypatch):
        from stacklets.docs.bot import pipeline
        before = await self._template(text="buy milk")
        monkeypatch.setattr(pipeline, "_CLEAN_RULE", pipeline._CLEAN_RULE + " Keep it short.")
        assert await self._template(text="buy milk") != before

    @pytest.mark.asyncio
    async def test_another_branch_of_the_prompt_is_another_template(self):
        clean = await self._template(text="buy milk")
        digest = await self._template(text="buy milk", clean_words=False)
        hinted = await self._template(text="buy milk", user_hint="for the party")
        assert len({clean, digest, hinted}) == 3

    @pytest.mark.asyncio
    async def test_no_answer_has_no_template(self):
        c = _make_classifier(response="")
        assert await c.classify_capture(text="x", person_names=[]) == {}


class TestPastDueTodos:
    """A to-do whose deadline passed before the filing day is not filed."""

    ITEMS = ('{"title": "t", "action_items": ['
             '{"action": "Cancel policy", "due": "2026-11-30"},'
             '{"action": "Renew", "due": "2027-02-20"},'
             '{"action": "Call", "due": null}]}')

    @pytest.mark.asyncio
    async def test_a_document_keeps_only_open_todos(self):
        c = _make_classifier(response=self.ITEMS)
        got = await c.classify(ocr_text="x", tags={}, doc_types={}, correspondents={},
                               date_filed="2026-12-19")
        assert [i["action"] for i in got["action_items"]] == ["Renew", "Call"]

    @pytest.mark.asyncio
    async def test_a_note_keeps_only_open_todos(self, monkeypatch):
        monkeypatch.setenv("STACK_TODAY", "2026-12-19")
        c = _make_classifier(response=self.ITEMS)
        got = await c.classify_capture(text="x", person_names=[], extract_action_items=True)
        assert [i["action"] for i in got["action_items"]] == ["Renew", "Call"]


class TestAnAnswerThatIsNotAnObject:
    """A model can answer valid JSON that is not an object, for example a list.

    Such an answer passed the empty check and reached the first `.get()`, and
    the document was filed without a card or a reply. It now counts as a
    failed classification, the same as invalid JSON.
    """

    @pytest.mark.parametrize("response", ["[]", '[{"title": "x"}]', '"a title"'])
    async def test_classify_returns_nothing(self, response):
        c = _make_classifier(response=response)
        got = await c.classify(ocr_text="Invoice", tags={}, doc_types={}, correspondents={})
        assert got == {}

    @pytest.mark.parametrize("response", ["[]", '[{"title": "x"}]'])
    async def test_a_capture_returns_nothing(self, response):
        c = _make_classifier(response=response)
        assert await c.classify_capture(text="x", person_names=[]) == {}

    async def test_the_document_gets_the_classify_failed_reply(self, tmp_path, monkeypatch):
        """Given the model answers a list with an item, when the document is filed,
        then the room reads the "could not classify" reply with its link. An empty
        list never crashed, because it is falsy; a list with an item reached `.get()`."""
        monkeypatch.setenv("OPENAI_URL", "http://host.docker.internal:42060/v1")
        from stacklets.docs.bot.archivist import ArchivistBot
        from stacklets.docs.bot.document_pipeline import FilingOutcome

        classification = await _make_classifier(response='[{"title": "x"}]').classify(
            ocr_text="Invoice", tags={}, doc_types={}, correspondents={})
        bot = ArchivistBot(homeserver="http://h", user_id="@archivist-bot:simpson", password="x",
                           session_dir=tmp_path, documents_room_alias="documents")
        said: list[str] = []

        async def answer(room, text, *args, **kwargs):
            said.append(text)

        async def react(*args, **kwargs):
            pass

        bot._answer, bot._react = answer, react

        await bot._documents.reply("!documents:simpson", FilingOutcome(
            status="enriched", display_name="Invoice.pdf", doc_id=7,
            link="http://localhost:42020/documents/7", has_text=True, classify_enabled=True,
            classification=classification), None)

        assert "Could not classify it automatically" in said[0]
        assert "http://localhost:42020/documents/7" in said[0]
