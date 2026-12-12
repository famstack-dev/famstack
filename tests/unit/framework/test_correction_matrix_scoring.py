"""Unit tests for the correction matrix case table, per-field scorer, and split Step 2.

Offline only: exercises TOML loading, coverage invariants across every path and
correction kind, the four per-field verdicts (`right`, `wrong`,
`changed_when_should_stay`, `unchanged_when_should_change`), summary table
formatting, and `apply_split_fields` without any network or model calls.

Run only this file:
    uv run --extra test pytest tests/unit/framework/test_correction_matrix_scoring.py -n 2
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
_EVAL = _ROOT / "tests" / "e2e" / "eval"
for _p in (_ROOT / "lib", _EVAL):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from stack.people import Person

from correction_matrix_score import (
    CARD_PATHS,
    FIELDS,
    ActualCard,
    ExpectedCard,
    FiledCard,
    MatrixCase,
    format_report,
    load_cases,
    score_case,
)
from correction_matrix_split import (
    ExtractedChanges,
    FactChange,
    apply_split_fields,
    parse_extracted,
)

SIMPSONS = [
    Person("homer", "Homer Simpson"),
    Person("marge", "Marge Simpson"),
    Person("bart", "Bart Simpson"),
    Person("lisa", "Lisa Simpson"),
]

REQUIRED_CORRECTION_KINDS = {
    "wrong_person",
    "writer_self",
    "add_person",
    "remove_person",
    "new_title",
    "new_date",
    "new_tag",
    "wrong_fact",
    "already_right",
    "two_changes",
    "question",
}


# ── Case table invariants ────────────────────────────────────────────────


def test_case_table_covers_every_path_and_correction_kind() -> None:
    cases = load_cases()
    assert 55 <= len(cases) <= 65

    by_path_and_kind = {(c.path, c.correction_kind) for c in cases}
    for path in set(CARD_PATHS.values()):
        for kind in REQUIRED_CORRECTION_KINDS:
            assert (path, kind) in by_path_and_kind, f"missing ({path}, {kind})"

    languages = {c.language for c in cases}
    assert languages == {"de", "en"}

    smoke_by_path: dict[str, int] = {}
    for c in cases:
        if c.smoke:
            smoke_by_path[c.path] = smoke_by_path.get(c.path, 0) + 1
    assert smoke_by_path == {"document": 2, "note_conversation": 2, "summary_reclassify": 2}


def test_c1_and_c2_regression_cases_present() -> None:
    by_id = {c.id: c for c in load_cases()}
    c1 = by_id["doc_c1_power_bill_marge_not_me"]
    assert c1.card_kind == "document"
    assert c1.filed.persons == ("Marge",)
    assert c1.expected.persons == ("Marge",)
    assert "nicht für mich" in c1.said

    c2 = by_id["photo_c2_bart_drawing_lisa_not_bart"]
    assert c2.card_kind == "photo_note"
    assert set(c2.filed.persons) == {"Bart", "Homer", "Lisa", "Marge"}
    assert set(c2.expected.persons) == {"Homer", "Lisa", "Marge"}
    assert "Lisa" in c2.expected.title_must
    assert "Bart" in c2.expected.title_must_not
    assert c2.expected.text_should_change is True


# ── Per-field 4-way scoring ──────────────────────────────────────────────


def _sample_case() -> MatrixCase:
    return MatrixCase(
        id="sample",
        card_kind="document",
        correction_kind="two_changes",
        language="de",
        writer="Homer",
        original="Stromrechnung Montag 138,20 EUR",
        corrections=("Homer: Der Titel soll Neu heißen und das Datum ist 2026-04-02",),
        filed=FiledCard(
            title="Alt",
            persons=("Marge",),
            date="2026-03-31",
            tags=("Nebenkosten",),
            summary="Stromrechnung vom Montag über 138,20 EUR.",
        ),
        expected=ExpectedCard(
            title="Neu",
            persons=("Marge",),
            date="2026-04-02",
            tags=("Nebenkosten",),
            text_must=("138,20",),
            text_must_not=("Homer",),
            text_should_change=False,
        ),
    )


def test_score_case_distinguishes_all_four_verdicts() -> None:
    case = _sample_case()
    # title: changed to wrong value -> wrong
    # people: changed when it should stay -> changed_when_should_stay
    # date: unchanged when it should change -> unchanged_when_should_change
    # tags: stayed as filed -> right
    # text: stayed as filed -> right
    got = ActualCard(
        title="Ganz anders",
        persons=("Homer",),
        date="2026-03-31",
        tags=("Nebenkosten",),
        text="Stromrechnung vom Montag über 138,20 EUR.",
    )
    sc = score_case(case, got, raw_answer={})
    assert sc.outcomes["title"].verdict == "wrong"
    assert sc.outcomes["people"].verdict == "changed_when_should_stay"
    assert sc.outcomes["date"].verdict == "unchanged_when_should_change"
    assert sc.outcomes["tags"].verdict == "right"
    assert sc.outcomes["text"].verdict == "right"
    assert sc.passed is False


def test_score_case_text_wrong_fact_verdicts() -> None:
    by_id = {c.id: c for c in load_cases()}
    case = by_id["note_wrong_fact_de"]

    # Right rewrite: Tuesday replaces Monday.
    right_got = ActualCard(
        title=case.filed.title,
        persons=case.filed.persons,
        date=case.filed.date,
        tags=case.filed.tags,
        text="Heute mit dem Klempner telefoniert. Er kommt Dienstag früh wegen der Spüle in der Küche, es kostet ca. 120 Euro.",
    )
    assert score_case(case, right_got, raw_answer={}).passed is True

    # Unchanged when it should change.
    unchanged_got = ActualCard(
        title=case.filed.title,
        persons=case.filed.persons,
        date=case.filed.date,
        tags=case.filed.tags,
        text=case.filed.clean,
    )
    assert score_case(case, unchanged_got, raw_answer={}).outcomes["text"].verdict == "unchanged_when_should_change"

    # Changed, but still mentions Montag -> wrong.
    both_days = ActualCard(
        title=case.filed.title,
        persons=case.filed.persons,
        date=case.filed.date,
        tags=case.filed.tags,
        text=case.filed.clean + " Der Termin ist am Dienstag, nicht Montag.",
    )
    assert score_case(case, both_days, raw_answer={}).outcomes["text"].verdict == "wrong"


def test_format_report_renders_tables_and_failures() -> None:
    case = _sample_case()
    got = ActualCard("Neu", ("Homer",), "2026-04-02", ("Nebenkosten",), case.filed.summary)
    sc = score_case(case, got, raw_answer={"persons": {"add": ["Homer"], "remove": ["Marge"]}},
                    elapsed_s=2.5, llm_calls=1)
    report = format_report([sc], variant="current", model="test-model")
    assert "Per path:" in report
    assert "Per correction kind:" in report
    assert "Failing cases (1/1):" in report
    assert "changed_when_should_stay" in report
    for field_name in FIELDS:
        assert field_name in report


# ── Split variant Step 2 (pure application) ──────────────────────────────


def test_split_step2_c1_keeps_marge_when_writer_negated() -> None:
    by_id = {c.id: c for c in load_cases()}
    c1 = by_id["doc_c1_power_bill_marge_not_me"]
    extracted = parse_extracted({
        "persons": {"add": ["Marge"], "remove": ["Homer"]},
        "title": None,
        "date": None,
        "tags": {"add": [], "remove": []},
        "content_fact_wrong": False,
        "fact_changes": [],
    })
    got = apply_split_fields(c1.filed, extracted, people=SIMPSONS)
    assert got.persons == ("Marge",)
    assert got.title == c1.filed.title
    assert got.tags == c1.filed.tags
    assert got.date == c1.filed.date
    assert got.text == c1.filed.summary


def test_split_step2_c2_replaces_old_value_in_title_and_keeps_other_people() -> None:
    by_id = {c.id: c for c in load_cases()}
    c2 = by_id["photo_c2_bart_drawing_lisa_not_bart"]
    extracted = ExtractedChanges(
        persons_add=("Lisa",),
        persons_remove=("Bart",),
        content_fact_wrong=True,
        fact_changes=(FactChange(old="Bart", new="Lisa"),),
    )
    got = apply_split_fields(c2.filed, extracted, people=SIMPSONS)
    assert got.title == "Meine Familie - Zeichnung von Lisa Simpson"
    assert got.persons == ("Homer", "Lisa", "Marge")
    assert got.tags == c2.filed.tags


def test_split_step2_only_changes_title_when_it_contains_old_value() -> None:
    filed = FiledCard(
        title="Klempner Termin Küche",
        persons=("Marge",),
        date="2026-11-16",
        tags=("haus",),
        clean="Er kommt Montag.",
    )
    extracted = ExtractedChanges(
        content_fact_wrong=True,
        fact_changes=(FactChange(old="Montag", new="Dienstag"),),
    )
    got = apply_split_fields(filed, extracted, people=SIMPSONS)
    assert got.title == "Klempner Termin Küche"

    possessive = FiledCard(
        title="Barts Zeichnung: Meine Familie",
        persons=("Bart",),
        date="2026-12-11",
        tags=("kunst",),
        summary="Zeichnung von Bart.",
    )
    got_poss = apply_split_fields(
        possessive,
        ExtractedChanges(fact_changes=(FactChange(old="Bart", new="Lisa"),)),
        people=SIMPSONS,
    )
    assert got_poss.title == "Lisas Zeichnung: Meine Familie"


def test_split_step2_ignores_unknown_people_and_bad_dates() -> None:
    filed = FiledCard("Title", ("Homer",), "2026-05-01", ("tag1",), clean="Body")
    extracted = parse_extracted({
        "persons": {"add": ["Ned", "Marge"], "remove": []},
        "date": "next Tuesday",
        "tags": {"add": ["tag2"], "remove": ["tag1"]},
    })
    got = apply_split_fields(filed, extracted, people=SIMPSONS)
    assert got.persons == ("Homer", "Marge")
    assert got.date == "2026-05-01"
    assert got.tags == ("tag2",)
