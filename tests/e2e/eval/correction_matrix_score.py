"""Scoring and case loader for the archivist correction matrix benchmark.

Reads the benchmark cases from a TOML file (`cases/correction_matrix.toml`),
scores each corrected card per field (`title`, `people`, `date`, `tags`,
`text`) into four outcomes (`right`, `wrong`, `changed_when_should_stay`,
`unchanged_when_should_change`), and formats summary tables per path, per
card kind, and per correction kind alongside failing-case details.

Pure logic and TOML reading only: no network calls and no live model.
Used by `tests/e2e/eval/correction_matrix.py` and tested offline by
`tests/unit/framework/test_correction_matrix_scoring.py`.
"""

from __future__ import annotations

import re
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

_ROOT = Path(__file__).resolve().parents[3]
for _path in (_ROOT / "lib", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from stack.filing.clean_words import same_words

# Every card kind maps to one of the three correction paths.
CARD_PATHS: dict[str, str] = {
    "document": "document",
    "typed_note": "note",
    "voice_memo": "note",
    "grouped_topic": "note",
    "photo_note": "summary",
    "bookmark": "summary",
}

FIELDS: tuple[str, ...] = ("title", "people", "date", "tags", "text")

Verdict = Literal[
    "right",
    "wrong",
    "changed_when_should_stay",
    "unchanged_when_should_change",
]

VERDICTS: tuple[Verdict, ...] = (
    "right",
    "wrong",
    "changed_when_should_stay",
    "unchanged_when_should_change",
)

DEFAULT_CASES_PATH = Path(__file__).resolve().parent / "cases" / "correction_matrix.toml"


def mentions(text: str, token: str) -> bool:
    """Whether `token` stands in `text` as a word or phrase of its own, in any case."""
    edge, tail = (r"(?<!\d)", r"(?!\d)") if token.isdigit() else (r"(?<!\w)", r"(?!\w)")
    return re.search(edge + re.escape(token) + tail, text, re.IGNORECASE) is not None


# ── Data model ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FiledCard:
    """The card state as first filed before any correction arrives."""

    title: str
    persons: tuple[str, ...]
    date: str
    tags: tuple[str, ...]
    clean: str = ""
    summary: str = ""

    @property
    def text(self) -> str:
        """The card's displayed text: clean version for clean notes, else summary."""
        return self.clean if self.clean else self.summary


@dataclass(frozen=True)
class ExpectedCard:
    """What each field should hold after the correction runs."""

    persons: tuple[str, ...]
    date: str
    tags: tuple[str, ...]
    title: str | None = None
    title_must: tuple[str, ...] = ()
    title_must_not: tuple[str, ...] = ()
    title_should_change: bool = False
    text_must: tuple[str, ...] = ()
    text_must_not: tuple[str, ...] = ()
    text_should_change: bool = False


@dataclass(frozen=True)
class MatrixCase:
    """One row of the correction benchmark matrix."""

    id: str
    card_kind: str
    correction_kind: str
    language: str
    writer: str
    original: str
    corrections: tuple[str, ...]
    filed: FiledCard
    expected: ExpectedCard
    smoke: bool = False
    caption: str = ""
    image_title: str = ""
    image_caption: str = ""
    current_list: str | None = None
    own_words: str | None = None

    @property
    def path(self) -> str:
        """Which correction code path handles this card kind."""
        return CARD_PATHS[self.card_kind]

    @property
    def said(self) -> str:
        """Correction bodies without the leading 'Person: ' prefix."""
        return "\n".join(c.split(": ", 1)[1] if ": " in c else c for c in self.corrections)


@dataclass(frozen=True)
class ActualCard:
    """The card state returned by a correction path."""

    title: str
    persons: tuple[str, ...]
    date: str
    tags: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class FieldOutcome:
    """The 4-way score of a single field on one case."""

    field: str
    verdict: Verdict
    detail: str = ""


@dataclass(frozen=True)
class CaseScore:
    """Full scoring record for one case run."""

    case: MatrixCase
    got: ActualCard
    outcomes: dict[str, FieldOutcome]
    raw_answer: object
    elapsed_s: float = 0.0
    llm_calls: int = 0
    error: str = ""

    @property
    def passed(self) -> bool:
        return not self.error and all(o.verdict == "right" for o in self.outcomes.values())


# ── Loading TOML ─────────────────────────────────────────────────────────


def load_cases(path: Path = DEFAULT_CASES_PATH) -> list[MatrixCase]:
    """Load and validate all `[[case]]` entries from `path`."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    cases: list[MatrixCase] = []
    seen_ids: set[str] = set()
    for entry in raw.get("case", []):
        case_id = str(entry["id"])
        if case_id in seen_ids:
            raise ValueError(f"Duplicate case id: {case_id!r}")
        seen_ids.add(case_id)
        card_kind = str(entry["card_kind"])
        if card_kind not in CARD_PATHS:
            raise ValueError(f"Unknown card_kind {card_kind!r} in case {case_id!r}")
        f = entry["filed"]
        e = entry["expected"]
        filed = FiledCard(
            title=str(f.get("title") or ""),
            persons=tuple(str(p) for p in f.get("persons") or ()),
            date=str(f.get("date") or ""),
            tags=tuple(str(t) for t in f.get("tags") or ()),
            clean=str(f.get("clean") or ""),
            summary=str(f.get("summary") or ""),
        )
        expected = ExpectedCard(
            title=str(e["title"]) if "title" in e else None,
            title_must=tuple(str(x) for x in e.get("title_must") or ()),
            title_must_not=tuple(str(x) for x in e.get("title_must_not") or ()),
            title_should_change=bool(e.get("title_should_change", False)),
            persons=tuple(str(p) for p in e.get("persons") or ()),
            date=str(e.get("date") or ""),
            tags=tuple(str(t) for t in e.get("tags") or ()),
            text_must=tuple(str(x) for x in e.get("text_must") or ()),
            text_must_not=tuple(str(x) for x in e.get("text_must_not") or ()),
            text_should_change=bool(e.get("text_should_change", False)),
        )
        cases.append(MatrixCase(
            id=case_id,
            card_kind=card_kind,
            correction_kind=str(entry["correction_kind"]),
            language=str(entry["language"]),
            writer=str(entry["writer"]),
            original=str(entry["original"]),
            corrections=tuple(str(c) for c in entry["corrections"]),
            filed=filed,
            expected=expected,
            smoke=bool(entry.get("smoke", False)),
            caption=str(entry.get("caption") or ""),
            image_title=str(entry.get("image_title") or ""),
            image_caption=str(entry.get("image_caption") or ""),
            current_list=str(entry["current_list"]) if "current_list" in entry else None,
            own_words=str(entry["own_words"]) if "own_words" in entry else None,
        ))
    return cases


# ── Per-field scoring ────────────────────────────────────────────────────


def _norm_person(name: str) -> str:
    return " ".join(name.casefold().split())


def _norm_tag(tag: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", tag).casefold().split())


def _classify(should_change: bool, did_change: bool, matches: bool) -> Verdict:
    """Map (should_change, did_change, matches) to one of the four verdicts."""
    if should_change:
        if matches:
            return "right"
        return "unchanged_when_should_change" if not did_change else "wrong"
    if not did_change:
        return "right" if matches else "wrong"
    return "changed_when_should_stay"


def _score_title(filed: FiledCard, got: ActualCard, expected: ExpectedCard) -> FieldOutcome:
    did_change = got.title.strip().casefold() != filed.title.strip().casefold()
    if expected.title is not None:
        should_change = expected.title.strip().casefold() != filed.title.strip().casefold()
        matches = got.title.strip().casefold() == expected.title.strip().casefold()
        verdict = _classify(should_change, did_change, matches)
        detail = "" if verdict == "right" else f"got {got.title!r}, want {expected.title!r}"
        return FieldOutcome("title", verdict, detail)
    should_change = expected.title_should_change
    missing = [tok for tok in expected.title_must if not mentions(got.title, tok)]
    forbidden = [tok for tok in expected.title_must_not if mentions(got.title, tok)]
    matches = bool(got.title.strip()) and not missing and not forbidden
    verdict = _classify(should_change, did_change, matches)
    parts: list[str] = []
    if missing:
        parts.append(f"missing {missing!r}")
    if forbidden:
        parts.append(f"still mentions {forbidden!r}")
    detail = "" if verdict == "right" else f"got {got.title!r}" + (f" ({'; '.join(parts)})" if parts else "")
    return FieldOutcome("title", verdict, detail)


def _score_people(filed: FiledCard, got: ActualCard, expected: ExpectedCard) -> FieldOutcome:
    filed_set = {_norm_person(p) for p in filed.persons if p.strip()}
    got_set = {_norm_person(p) for p in got.persons if p.strip()}
    want_set = {_norm_person(p) for p in expected.persons if p.strip()}
    verdict = _classify(want_set != filed_set, got_set != filed_set, got_set == want_set)
    detail = "" if verdict == "right" else f"got {list(got.persons)!r}, want {list(expected.persons)!r}"
    return FieldOutcome("people", verdict, detail)


def _score_date(filed: FiledCard, got: ActualCard, expected: ExpectedCard) -> FieldOutcome:
    f_date, g_date, w_date = filed.date.strip(), got.date.strip(), expected.date.strip()
    verdict = _classify(w_date != f_date, g_date != f_date, g_date == w_date)
    detail = "" if verdict == "right" else f"got {g_date!r}, want {w_date!r}"
    return FieldOutcome("date", verdict, detail)


def _score_tags(filed: FiledCard, got: ActualCard, expected: ExpectedCard) -> FieldOutcome:
    filed_set = {_norm_tag(t) for t in filed.tags if t.strip()}
    got_set = {_norm_tag(t) for t in got.tags if t.strip()}
    want_set = {_norm_tag(t) for t in expected.tags if t.strip()}
    verdict = _classify(want_set != filed_set, got_set != filed_set, got_set == want_set)
    detail = "" if verdict == "right" else f"got {list(got.tags)!r}, want {list(expected.tags)!r}"
    return FieldOutcome("tags", verdict, detail)


def _score_text(filed: FiledCard, got: ActualCard, expected: ExpectedCard) -> FieldOutcome:
    filed_text, got_text = filed.text, got.text
    did_change = not same_words(filed_text, got_text)
    missing = [tok for tok in expected.text_must if not mentions(got_text, tok)]
    forbidden = [tok for tok in expected.text_must_not if mentions(got_text, tok)]
    matches = bool(got_text.strip()) and not missing and not forbidden
    if expected.text_should_change:
        if matches and did_change:
            verdict: Verdict = "right"
        elif not did_change:
            verdict = "unchanged_when_should_change"
        else:
            verdict = "wrong"
    else:
        if not did_change and matches:
            verdict = "right"
        elif not did_change:
            verdict = "wrong"
        else:
            verdict = "changed_when_should_stay"
    if verdict == "right":
        return FieldOutcome("text", verdict)
    reasons: list[str] = []
    if not got_text.strip():
        reasons.append("empty text")
    if missing:
        reasons.append(f"missing {missing!r}")
    if forbidden:
        reasons.append(f"still mentions {forbidden!r}")
    if verdict == "changed_when_should_stay" and not reasons:
        reasons.append("text rewritten when it should stay unchanged")
    if verdict == "unchanged_when_should_change" and not reasons:
        reasons.append("text stayed as filed")
    return FieldOutcome("text", verdict, "; ".join(reasons))


def score_case(case: MatrixCase, got: ActualCard, *, raw_answer: object,
               elapsed_s: float = 0.0, llm_calls: int = 0, error: str = "") -> CaseScore:
    """Score `got` against `case.expected` on all five fields."""
    if error:
        outcomes = {f: FieldOutcome(f, "wrong", f"error: {error}") for f in FIELDS}
        return CaseScore(case, got, outcomes, raw_answer, elapsed_s, llm_calls, error)
    outcomes = {
        "title": _score_title(case.filed, got, case.expected),
        "people": _score_people(case.filed, got, case.expected),
        "date": _score_date(case.filed, got, case.expected),
        "tags": _score_tags(case.filed, got, case.expected),
        "text": _score_text(case.filed, got, case.expected),
    }
    return CaseScore(case, got, outcomes, raw_answer, elapsed_s, llm_calls)


# ── Report formatting ────────────────────────────────────────────────────


def field_counts(scores: list[CaseScore]) -> dict[str, Counter[Verdict]]:
    """Count the four verdicts per field across `scores`."""
    counts: dict[str, Counter[Verdict]] = {f: Counter() for f in FIELDS}
    for sc in scores:
        for f in FIELDS:
            counts[f][sc.outcomes[f].verdict] += 1
    return counts


def format_field_table(scores: list[CaseScore]) -> str:
    """Per-field breakdown of right, wrong, changed-when-stay, unchanged-when-change."""
    counts = field_counts(scores)
    total = len(scores)
    lines = [
        f"{'field':<8}  {'right':>5}  {'wrong':>5}  {'chg!':>5}  {'unchg!':>6}  {'pass':>6}",
        "-" * 46,
    ]
    for f in FIELDS:
        c = counts[f]
        pct = f"{100.0 * c['right'] / total:5.1f}%" if total else "  n/a"
        lines.append(
            f"{f:<8}  {c['right']:>5}  {c['wrong']:>5}  "
            f"{c['changed_when_should_stay']:>5}  {c['unchanged_when_should_change']:>6}  {pct}"
        )
    passed_cases = sum(1 for sc in scores if sc.passed)
    case_pct = f"{100.0 * passed_cases / total:5.1f}%" if total else "  n/a"
    lines.append("-" * 46)
    lines.append(f"all 5 fields right: {passed_cases}/{total} cases ({case_pct.strip()})")
    return "\n".join(lines)


def _group_table(scores: list[CaseScore], key_name: str, key_fn) -> str:
    """Group `scores` by `key_fn` and print case pass + per-field right/total."""
    groups: dict[str, list[CaseScore]] = {}
    for sc in scores:
        groups.setdefault(key_fn(sc), []).append(sc)
    width = max(len(key_name), *(len(k) for k in groups)) if groups else len(key_name)
    header = (
        f"{key_name:<{width}}  {'cases':>7}  {'title':>7}  {'people':>7}  "
        f"{'date':>7}  {'tags':>7}  {'text':>7}  {'chg!':>4}  {'unchg!':>6}  {'wrong':>5}"
    )
    lines = [header, "-" * len(header)]
    for name, items in groups.items():
        n = len(items)
        ok = sum(1 for s in items if s.passed)
        fc = field_counts(items)
        chg = sum(fc[f]["changed_when_should_stay"] for f in FIELDS)
        unchg = sum(fc[f]["unchanged_when_should_change"] for f in FIELDS)
        wrg = sum(fc[f]["wrong"] for f in FIELDS)
        cols = "  ".join(f"{fc[f]['right']}/{n}".rjust(7) for f in FIELDS)
        lines.append(
            f"{name:<{width}}  {f'{ok}/{n}':>7}  {cols}  {chg:>4}  {unchg:>6}  {wrg:>5}"
        )
    return "\n".join(lines)


def format_report(scores: list[CaseScore], *, model: str,
                  show_all: bool = False) -> str:
    """Full benchmark report: field breakdown, per-path, per-card-kind,
    per-correction-kind, timing estimate, and failing cases with model answers."""
    sections = [
        f"=== Correction Matrix Report (model={model}, cases={len(scores)}) ===",
        "\nPer field (chg! = changed when should stay, unchg! = unchanged when should change):",
        format_field_table(scores),
        "\nPer path:",
        _group_table(scores, "path", lambda s: s.case.path),
        "\nPer card kind:",
        _group_table(scores, "card_kind", lambda s: s.case.card_kind),
        "\nPer correction kind:",
        _group_table(scores, "correction_kind", lambda s: s.case.correction_kind),
    ]
    total_calls = sum(s.llm_calls for s in scores)
    total_time = sum(s.elapsed_s for s in scores)
    avg_call = total_time / total_calls if total_calls else 0.0
    sections.append(
        f"\nTiming: {len(scores)} cases, {total_calls} LLM calls, "
        f"{total_time:.1f}s total ({avg_call:.2f}s/call)"
    )

    detail_items = scores if show_all else [s for s in scores if not s.passed]
    if detail_items:
        label = "All cases:" if show_all else f"Failing cases ({len(detail_items)}/{len(scores)}):"
        lines = [f"\n{label}"]
        for sc in detail_items:
            status = "PASS" if sc.passed else "FAIL"
            lines.append(
                f"\n-- [{status}] {sc.case.id} "
                f"({sc.case.card_kind} / {sc.case.path} / {sc.case.correction_kind} / {sc.case.language}) "
                f"[{sc.llm_calls} call(s), {sc.elapsed_s:.1f}s]"
            )
            lines.append(f"   correction: {'; '.join(sc.case.corrections)}")
            for f in FIELDS:
                o = sc.outcomes[f]
                if o.verdict != "right" or show_all:
                    suffix = f" -- {o.detail}" if o.detail else ""
                    lines.append(f"   {f:<7}: {o.verdict}{suffix}")
            lines.append(f"   answer : {sc.raw_answer}")
        sections.append("\n".join(lines))
    return "\n".join(sections)
