"""Benchmark archivist card corrections across every card kind and correction kind.

Runs each case from `tests/e2e/eval/cases/correction_matrix.toml` against a
live OpenAI-compatible model endpoint without chat, containers, or a running
stack. Two variants can be measured on the same cases with the same per-field
checks (`title`, `people`, `date`, `tags`, `text`):

- `--variant current` (default): drives every case through the real shipped
  code of its path:
  1. `document`: `DocumentCorrection` + `build_conversation(..., text=False)`
     + `Classifier.correct_card(..., text=False)` + `DocumentCorrection.after`.
  2. `note_conversation` (`typed_note`, `voice_memo`, `grouped_topic`):
     `card_of` + `build_conversation(..., text=True)` +
     `Classifier.correct_card(..., text=True)` + `reading_after` +
     `People.place_answer` and `captured_at` as `stack.filing.file.file` applies them.
  3. `summary_reclassify` (`photo_note`, `bookmark`):
     `Classifier.classify_capture(..., clean_words=False)` with the exact
     `user_hint`, `initial_classification`, image/body inputs, and
     `People.place_answer` that `CapturePipeline.reprocess` and `CaptureReader`
     produce today.
- `--variant split`: eval-only three-step prototype (`correction_matrix_split.py`):
  narrow extraction call -> plain Python field application -> conditional text
  rewrite only when a content fact is wrong.

Opt-in and report-only, like the rest of `tests/e2e/eval/`: not a pytest module
and nothing collects it.

    AI_DEFAULT_MODEL=<model> EVAL_AI_URL=<base url> EVAL_AI_KEY=<key> \\
        uv run --extra test python tests/e2e/eval/correction_matrix.py \\
        [--variant current|split] [--smoke] [--path document] [-k c1] [--show]

Cost:
- `--smoke`: 6 cases (2 per path), 1 call per case for `current` (plus 1
  one-time vision probe for `photo_note`), 1 to 2 calls per case for `split`.
- Full matrix: 60 cases (~60 calls for `current`, ~72 calls for `split`).
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _path in (_ROOT / "lib", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from stack.stacklet_code import import_stacklets

import_stacklets([_ROOT / "stacklets"])

import httpx
from openai import AsyncOpenAI
from PIL import Image, ImageDraw

from stack.cards.events import Correction
from stack.filing.correction.conversation import build_conversation
from stack.filing.correction.document import DocumentCorrection
from stack.filing.correction.note import card_of, reading_after
from stack.filing.people import People
from stack.filing.refile import Rebuild
from stacklets.docs.bot.pipeline import Classifier, ImageAttachment, LLM

from correction_fold import SIMPSONS, Endpoint
from correction_matrix_score import (
    DEFAULT_CASES_PATH,
    ActualCard,
    CaseScore,
    MatrixCase,
    format_report,
    load_cases,
    score_case,
)
from correction_matrix_split import run_split_case

# Known Simpson family members as `stack.filing.people.People` resolves them
# inside `stack.filing.file._place_people`.
SIMPSON_PEOPLE = People({
    name.lower(): person.first_name
    for person in SIMPSONS
    for name in (*person.all_names(), person.id)
})


# ── Shared LLM client (reuses Endpoint) ──────────────────────────────────


class MatrixEndpoint(Endpoint):
    """`Endpoint` that shares one `LLM` instance so vision capability is
    probed at most once per run and every HTTP request is counted accurately."""

    def __init__(self, url: str, key: str, model: str) -> None:
        super().__init__(url=url, key=key, model=model)
        self._llm: LLM | None = None
        self._http: httpx.AsyncClient | None = None

    def llm(self) -> LLM:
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


def _render_photo_card(title: str, caption: str) -> ImageAttachment:
    """Render a compact synthetic PNG with `title` and `caption` so vision-capable
    models see the same text/image conflict as a real photo note."""
    img = Image.new("RGB", (640, 360), color=(250, 248, 240))
    draw = ImageDraw.Draw(img)
    # Simple house sketch + border so drawing-like photo notes read as an image.
    draw.rectangle([20, 20, 620, 340], outline=(180, 180, 170), width=2)
    draw.polygon([(120, 170), (220, 100), (320, 170)], fill=(200, 65, 55))
    draw.rectangle([140, 170, 300, 265], fill=(235, 225, 195), outline=(90, 80, 70), width=2)
    if title:
        draw.text((40, 40), title, fill=(30, 30, 30))
    if caption:
        draw.text((40, 295), caption, fill=(40, 40, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return ImageAttachment(data=buf.getvalue(), mime="image/png")


def _place_capture_people(classification: dict, *, filed_persons: tuple[str, ...],
                          is_note: bool, sender: str, said: str = "") -> tuple[str, ...]:
    """Apply `stack.filing.file._place_people` (lines 300-319) verbatim."""
    data = dict(classification)
    if filed_persons and not data.get("persons"):
        data["persons"] = list(filed_persons)
    placed = SIMPSON_PEOPLE.place_answer(data, note=is_note, sender=sender, said=said)
    return tuple(placed.names)


# ── Current paths ────────────────────────────────────────────────────────


async def _run_document(endpoint: MatrixEndpoint, case: MatrixCase) -> tuple[ActualCard, object]:
    """Path 1: `DocumentCorrection` + `Classifier.correct_card(text=False)`."""
    corrections = _parse_corrections(case.corrections)
    filed_doc = {
        "title": case.filed.title,
        "topics": list(case.filed.tags),
        "persons": list(case.filed.persons),
        "date": case.filed.date,
        "summary": case.filed.summary,
    }
    doc_corr = DocumentCorrection.of(filed_doc, title=case.filed.title)
    messages = doc_corr.messages(case.original, corrections)
    answer = await endpoint.classifier(case.language).correct_card(messages, text=False)
    classification, _corrected = doc_corr.after(answer, corrections, people=SIMPSONS)
    got = ActualCard(
        title=str(classification.get("title") or ""),
        persons=tuple(classification.get("persons") or ()),
        date=str(classification.get("date") or ""),
        tags=tuple(classification.get("topics") or ()),
        # DocumentCorrection keeps the filed summary untouched.
        text=case.filed.summary,
    )
    return got, answer


async def _run_note_conversation(endpoint: MatrixEndpoint, case: MatrixCase) -> tuple[ActualCard, object]:
    """Path 2: `card_of` + `build_conversation(text=True)` + `reading_after` + `file` post-steps."""
    corrections = _parse_corrections(case.corrections)
    filed_fields = {
        "title": case.filed.title,
        "tags": list(case.filed.tags),
        "persons": list(case.filed.persons),
        "date": case.filed.date,
    }
    rebuild = Rebuild(
        writer=case.writer,
        prior=case.filed.clean,
        events=tuple(corrections),
        fields=filed_fields,
        current=case.filed.clean,
        summary=case.filed.summary,
    )
    card = card_of(rebuild, prefer_tags=None)
    messages = build_conversation(
        writer=rebuild.writer,
        kind="note",
        original=case.original,
        filed={**card, "clean": rebuild.prior},
        events=[e.message() for e in rebuild.events],
        current_list=case.current_list,
    )
    answer = await endpoint.classifier(case.language).correct_card(
        messages, text=True, todos=case.current_list is not None,
    )
    reading = reading_after(
        answer, rebuild, card,
        words=case.own_words or case.original,
        prior=rebuild.prior,
        people=SIMPSONS,
        tag_names={},
        todos=case.current_list is not None,
        model=endpoint.model,
    )
    classification = reading.classification
    persons = _place_capture_people(
        classification,
        filed_persons=case.filed.persons,
        is_note=True,
        sender=case.writer,
        said=reading.said,
    )
    # `stack.filing.file.file` writes `capture.captured_at` (the filed date)
    # rather than `classification["date"]`.
    got = ActualCard(
        title=str(classification.get("title") or case.filed.title),
        persons=persons,
        date=case.filed.date,
        tags=tuple(classification.get("tags") or ()),
        text=reading.clean if reading.clean else case.filed.clean,
    )
    trace = {
        "model": answer,
        "reading_date": classification.get("date"),
        "clean_rejected": reading.clean_rejected,
    }
    return got, trace


async def _run_summary_reclassify(endpoint: MatrixEndpoint, case: MatrixCase) -> tuple[ActualCard, object]:
    """Path 3: `CaptureReader._classify` -> `Classifier.classify_capture(clean_words=False)`."""
    initial = {
        "title": case.filed.title,
        "tags": list(case.filed.tags),
        "persons": list(case.filed.persons),
    }
    if case.card_kind == "photo_note":
        # `_reprocess_note` builds `user_hint` via `corrections_of` (includes writer name)
        # and passes the original caption/words plus the archived photo.
        text = case.original or case.filed.title
        user_hint = "\n".join(case.corrections)
        images = (
            [_render_photo_card(case.image_title, case.image_caption)]
            if (case.image_title or case.image_caption) else None
        )
        kind = "note"
    else:
        # `CapturePipeline.reprocess` non-note branch (bookmark): feeds the prior summary,
        # optional caption, and existing tags line; `user_hint` comes from `_joined_hint`
        # without the writer's name.
        body_parts: list[str] = []
        if case.filed.summary:
            body_parts.append(case.filed.summary)
        if case.caption:
            body_parts.append("The sender's caption: " + case.caption)
        if case.filed.tags:
            body_parts.append("Existing tags on this entry: " + ", ".join(case.filed.tags))
        text = "\n\n".join(body_parts) or case.filed.title
        user_hint = case.said
        images = None
        kind = "bookmark"

    answer = await endpoint.classifier(case.language).classify_capture(
        text=text,
        person_names=[p.first_name for p in SIMPSONS],
        existing_tags=list(case.filed.tags),
        images=images,
        user_hint=user_hint,
        initial_classification=initial,
        extract_action_items=False,
        kind=kind,
        clean_words=False,
    )
    persons = _place_capture_people(
        answer,
        filed_persons=case.filed.persons,
        is_note=(kind == "note"),
        sender=case.writer,
    )
    got = ActualCard(
        title=str(answer.get("title") or case.filed.title),
        persons=persons,
        # Neither `_build_capture_prompt` nor `file.py` updates a capture's date.
        date=case.filed.date,
        tags=tuple(str(t) for t in answer.get("tags") or ()),
        text=str(answer.get("summary") or ""),
    )
    return got, answer


# ── Execution loop ───────────────────────────────────────────────────────


async def run_case(endpoint: MatrixEndpoint, case: MatrixCase, *, variant: str) -> CaseScore:
    """Run one case through `variant` (`current` or `split`) and score it."""
    before_calls = endpoint.requests
    t0 = time.perf_counter()
    try:
        if variant == "split":
            res = await run_split_case(endpoint.llm(), case, people=SIMPSONS)
            got, raw_answer = res.card, res.raw_answer
        elif case.path == "document":
            got, raw_answer = await _run_document(endpoint, case)
        elif case.path == "note_conversation":
            got, raw_answer = await _run_note_conversation(endpoint, case)
        else:
            got, raw_answer = await _run_summary_reclassify(endpoint, case)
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
                     variant: str, runs: int = 1) -> list[CaseScore]:
    """Run every selected case `runs` times against `endpoint`."""
    import stack.ai.models as models

    models._DEFAULT_MODEL, models._MODELS = endpoint.model, {}
    scores: list[CaseScore] = []
    try:
        for case in cases:
            for _ in range(runs):
                sc = await run_case(endpoint, case, variant=variant)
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
    parser.add_argument("--variant", choices=("current", "split"), default="current",
                        help="correction implementation to measure (default: current)")
    parser.add_argument("--smoke", action="store_true",
                        help="run only the smoke subset (2 cases per path)")
    parser.add_argument("--path", default="",
                        help="filter by code path (document, note_conversation, summary_reclassify)")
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
    scores = asyncio.run(run_matrix(endpoint, selected, variant=args.variant, runs=args.runs))
    print(format_report(scores, variant=args.variant, model=model, show_all=args.show))
    return 0


if __name__ == "__main__":
    sys.exit(main())
