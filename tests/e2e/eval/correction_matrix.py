"""Benchmark archivist card corrections across every card kind and correction kind.

Runs each case from `tests/e2e/eval/cases/correction_matrix.toml` against a
live OpenAI-compatible model endpoint without chat, containers, or a running
stack, and checks each field of the corrected card (`title`, `people`,
`date`, `tags`, `text`).

Every case runs through the product code of its path, and every path ends
in `stack.filing.correction.split` (extract, apply, rewrite):

1. `document`: `DocumentCorrection.of(...).correct(...)` and `.after(...)`.
2. `note` (`typed_note`, `voice_memo`, `grouped_topic`): `CaptureReader.read`
   with a `Rebuild`, on the note's clean version.
3. `summary` (`photo_note`, `bookmark`): `CaptureReader.read` with a
   `Rebuild`, on the card's summary.

After the reading, the harness places the people and the date of the
corrected reading by the rules that `stack.filing.file.file` files it by
(`corrected_people`, `corrected_date`).

Opt-in and report-only, like the rest of `tests/e2e/eval/`: not a pytest module
and nothing collects it.

    AI_DEFAULT_MODEL=<model> EVAL_AI_URL=<base url> EVAL_AI_KEY=<key> \\
        uv run --extra test python tests/e2e/eval/correction_matrix.py \\
        [--smoke] [--path document] [-k c1] [--runs 3] [--show]

Cost: 1 model call per case, and 1 more when a fact in the card's text is
wrong. `--smoke` runs 6 cases (2 per path), the full matrix 60 cases
(about 72 calls per run).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[3]
for _path in (_ROOT / "lib", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from stack.stacklet_code import import_stacklets

import_stacklets([_ROOT / "stacklets"])

import httpx
from openai import AsyncOpenAI

from stack.cards.events import Correction
from stack.filing.correction.document import DocumentCorrection
from stack.filing.file import corrected_date, corrected_people
from stack.filing.people import People
from stack.filing.refile import Rebuild
from stack.people import Person
from stacklets.docs.bot.capture_reading import CaptureReader
from stacklets.docs.bot.pipeline import Classifier, ImageAttachment, LLM

from correction_matrix_score import (
    DEFAULT_CASES_PATH,
    ActualCard,
    CaseScore,
    MatrixCase,
    format_report,
    load_cases,
    score_case,
)

# The fabricated family every case is about.
SIMPSONS = [Person("homer", "Homer Simpson"), Person("marge", "Marge Simpson"),
            Person("bart", "Bart Simpson"), Person("lisa", "Lisa Simpson")]

# Known Simpson family members as `stack.filing.people.People` resolves them
# for `stack.filing.file.corrected_people`.
SIMPSON_PEOPLE = People({
    name.lower(): person.first_name
    for person in SIMPSONS
    for name in (*person.all_names(), person.id)
})

# The topic room a case with a to-do list is filed in. The name only has
# to hold a "/", because only a topic room has a list.
_TOPIC_PLACE = "family/topic"


# ── The model server ─────────────────────────────────────────────────────


@dataclass
class MatrixEndpoint:
    """The model server, one shared `LLM` client, and how many requests
    the run sent it."""

    url: str
    key: str
    model: str
    requests: int = 0
    _llm: LLM | None = None
    _http: httpx.AsyncClient | None = None

    def llm(self) -> LLM:
        """The shared client; every HTTP request it sends is counted."""
        if self._llm is None:
            async def count(_request) -> None:
                self.requests += 1

            self._http = httpx.AsyncClient(event_hooks={"request": [count]}, timeout=300.0)
            client = AsyncOpenAI(
                base_url=self.url.rstrip("/"),
                api_key=self.key or "not-needed",
                max_retries=1,
                timeout=300.0,
                http_client=self._http,
            )
            self._llm = LLM(client, namespace="archivist-bot")
        return self._llm

    def classifier(self, language: str) -> Classifier:
        return Classifier(self.llm(), language=language)

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
            self._llm = None


# ── Stand-ins for the vault and the mirror ───────────────────────────────


class _Vault:
    """The vault as `CaptureReader` asks it: the person files, and a
    vocabulary that knows no topic, so each tag is shown by its id."""

    language = "en"

    def people(self) -> list[Person]:
        return SIMPSONS

    def vocabulary(self, _entity: str):
        return SimpleNamespace(current=lambda tag: tag,
                               ontology=SimpleNamespace(topic=lambda _tag: None))


class _Mirror:
    """The mirror as `CaptureReader` asks it: the topic's to-do list."""

    def __init__(self, current_list: str | None) -> None:
        self._list = current_list

    async def read_capture(self, _path: str) -> str:
        return self._list or ""


# ── Helpers ──────────────────────────────────────────────────────────────


def _parse_corrections(raw: tuple[str, ...]) -> list[Correction]:
    """Convert `'Homer: words'` entries into `stack.cards.events.Correction`."""
    parsed: list[Correction] = []
    for item in raw:
        if ": " in item:
            person, words = item.split(": ", 1)
            parsed.append(Correction(person.strip().lower(), "", words.strip()))
        else:
            parsed.append(Correction("someone", "", item.strip()))
    return parsed


class CorrectionNotApplied(Exception):
    """The product wrote nothing: the reading is degraded."""


# ── The paths ────────────────────────────────────────────────────────────


async def _run_document(endpoint: MatrixEndpoint, case: MatrixCase) -> tuple[ActualCard, object]:
    """Path 1: `DocumentCorrection.correct` and `.after`."""
    filed_doc = {
        "title": case.filed.title,
        "topics": list(case.filed.tags),
        "persons": list(case.filed.persons),
        "date": case.filed.date,
        "summary": case.filed.summary,
    }
    correction = DocumentCorrection.of(filed_doc, title=case.filed.title)
    result = await correction.correct(endpoint.classifier(case.language),
                                      _parse_corrections(case.corrections),
                                      people=SIMPSONS, language=case.language)
    if result is None:
        raise CorrectionNotApplied("model_unreadable")
    after = correction.after(result)
    got = ActualCard(
        title=str(after.get("title") or ""),
        persons=tuple(after.get("persons") or ()),
        date=str(after.get("date") or ""),
        tags=tuple(after.get("topics") or ()),
        text=str(after.get("summary") or ""),
    )
    return got, {"changes": result.changes, "text": result.text, "refused": result.refused}


async def _run_capture(endpoint: MatrixEndpoint, case: MatrixCase) -> tuple[ActualCard, object]:
    """Paths 2 and 3: `CaptureReader.read` with a `Rebuild`, then the
    corrected-reading rules of `stack.filing.file.file`."""
    note = case.path == "note"
    rebuild = Rebuild(
        writer=case.writer,
        prior=case.filed.clean,
        events=tuple(_parse_corrections(case.corrections)),
        fields={"title": case.filed.title, "tags": list(case.filed.tags),
                "persons": list(case.filed.persons), "date": case.filed.date},
        current=case.filed.clean,
        summary=case.filed.summary,
    )
    # A photo note is a note with an image; its correction sees no image,
    # only the card's kind.
    images = [ImageAttachment(data=b"", mime="image/png")] if case.card_kind == "photo_note" else None
    reader = CaptureReader(
        SimpleNamespace(text=case.original),
        classifier=endpoint.classifier(case.language), vault=_Vault(), paperless=None,
        mirror=_Mirror(case.current_list), bot_name="archivist", max_chars=12000,
        kind="bookmark" if case.card_kind == "bookmark" else "note", images=images,
        write_in=case.language, extract_action_items=case.current_list is not None,
        clean_words=note, rebuild=rebuild,
        place=_TOPIC_PLACE if case.current_list is not None else "",
        words=case.own_words if note else None,
    )
    reading = await reader.read(entity=case.writer, topics=None)
    if reading.degraded:
        raise CorrectionNotApplied(reading.degraded)
    classification = reading.classification
    text = (reading.clean or case.filed.clean) if note else str(classification.get("summary") or "")
    got = ActualCard(
        title=str(classification.get("title") or case.filed.title),
        persons=tuple(corrected_people(classification, SIMPSON_PEOPLE).names),
        date=corrected_date(classification, filed_on=case.filed.date),
        tags=tuple(str(t) for t in classification.get("tags") or ()),
        text=text,
    )
    return got, {"classification": classification, "clean_rejected": reading.clean_rejected}


# ── Execution loop ───────────────────────────────────────────────────────


async def run_case(endpoint: MatrixEndpoint, case: MatrixCase) -> CaseScore:
    """Run one case through the product path of its card kind and score it."""
    before_calls = endpoint.requests
    t0 = time.perf_counter()
    try:
        if case.path == "document":
            got, raw_answer = await _run_document(endpoint, case)
        else:
            got, raw_answer = await _run_capture(endpoint, case)
    except Exception as exc:  # noqa: BLE001 -- record failed call as failed case, do not crash run
        elapsed = time.perf_counter() - t0
        calls = endpoint.requests - before_calls
        empty = ActualCard("", (), "", (), "")
        return score_case(case, empty, raw_answer={"_error": str(exc)},
                          elapsed_s=elapsed, llm_calls=calls, error=str(exc))

    elapsed = time.perf_counter() - t0
    calls = endpoint.requests - before_calls
    return score_case(case, got, raw_answer=raw_answer, elapsed_s=elapsed, llm_calls=calls)


async def run_matrix(endpoint: MatrixEndpoint, cases: list[MatrixCase], *,
                     runs: int = 1) -> list[CaseScore]:
    """Run every selected case `runs` times against `endpoint`."""
    import stack.ai.models as models

    models._DEFAULT_MODEL, models._MODELS = endpoint.model, {}
    scores: list[CaseScore] = []
    try:
        for case in cases:
            for _ in range(runs):
                sc = await run_case(endpoint, case)
                scores.append(sc)
    finally:
        await endpoint.aclose()
    return scores


def select_cases(cases: list[MatrixCase], *, smoke: bool = False,
                 path: str = "", card_kind: str = "",
                 correction_kind: str = "", match: str = "") -> list[MatrixCase]:
    """Filter cases by CLI flags."""
    selected = cases
    if smoke:
        selected = [c for c in selected if c.smoke]
    if path:
        selected = [c for c in selected if c.path == path]
    if card_kind:
        selected = [c for c in selected if c.card_kind == card_kind]
    if correction_kind:
        selected = [c for c in selected if c.correction_kind == correction_kind]
    if match:
        needle = match.casefold()
        selected = [
            c for c in selected
            if needle in c.id.casefold() or needle in c.card_kind.casefold()
            or needle in c.correction_kind.casefold()
        ]
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--smoke", action="store_true",
                        help="run only the smoke subset (2 cases per path)")
    parser.add_argument("--path", default="",
                        help="filter by code path (document, note, summary)")
    parser.add_argument("--card-kind", default="",
                        help="filter by card kind (document, typed_note, photo_note, bookmark, voice_memo, grouped_topic)")
    parser.add_argument("--correction-kind", default="",
                        help="filter by correction kind")
    parser.add_argument("-k", default="", help="substring filter on case id, card kind, or correction kind")
    parser.add_argument("--runs", type=int, default=1, help="runs per case (default: 1)")
    parser.add_argument("--show", action="store_true", help="print details for passing cases too")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH,
                        help="path to TOML case table")
    args = parser.parse_args()

    model = os.environ.get("AI_DEFAULT_MODEL", "").strip()
    if not model:
        print("AI_DEFAULT_MODEL is not set: name the model to measure.", file=sys.stderr)
        return 2

    all_cases = load_cases(args.cases)
    selected = select_cases(
        all_cases,
        smoke=args.smoke,
        path=args.path,
        card_kind=args.card_kind,
        correction_kind=args.correction_kind,
        match=args.k,
    )
    if not selected:
        print("No cases matched the filters.", file=sys.stderr)
        return 1

    endpoint = MatrixEndpoint(
        os.environ.get("EVAL_AI_URL", "http://localhost:42060/v1"),
        os.environ.get("EVAL_AI_KEY", ""),
        model,
    )
    scores = asyncio.run(run_matrix(endpoint, selected, runs=args.runs))
    print(format_report(scores, model=model, show_all=args.show))
    return 0


if __name__ == "__main__":
    sys.exit(main())
