"""Eval-only split correction variant (`--variant split`) for the correction matrix.

Tests a three-step architecture against the current correction paths without
modifying anything in `lib/`:

1. Extract: one narrow model call that only reports what the correction
   explicitly names (people to add or remove, an explicit new title, a new
   date, tags to add or remove, and whether a content fact is wrong with its
   old and new value).
2. Apply: plain deterministic Python applies those field changes to the filed
   card. The title changes only when the correction explicitly names a new
   title OR when the filed title contains the old value of a changed fact.
3. Rewrite: only when Step 1 reports a wrong content fact, a separate model
   call rewrites the card's text or summary to fix that fact and keep
   everything else intact. Metadata-only corrections, confirmations ("passt
   so"), and questions take zero rewrite calls.

Pure application logic (`apply_split_fields`) is separated from the two async
LLM calls so it can be unit-tested offline.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
for _path in (_ROOT / "lib", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from stack.people import Person, resolve
from correction_matrix_score import ActualCard, FiledCard, MatrixCase

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_EXTRACT_SYSTEM = """You extract ONLY the explicit changes requested by a reply to a family card.
Return ONLY a valid JSON object matching this exact schema:
{
  "persons": {"add": [], "remove": []},
  "title": null,
  "date": null,
  "tags": {"add": [], "remove": []},
  "content_fact_wrong": false,
  "fact_changes": [{"old": "", "new": ""}]
}

Rules:
- Read who wrote the reply (the name before the colon, e.g. "Homer: ...").
- If the reply is a question (e.g. "Haben wir das schon überwiesen?", "are they open?") or confirms the card is already right ("passt so", "looks good"), return empty add/remove lists, null title, null date, content_fact_wrong: false, fact_changes: [].
- persons:
  - Only add or remove people explicitly named or referenced by pronoun.
  - "nicht für mich" / "not me" / "for X, not me": add X, remove the writer (the name before the colon). Never add the writer when they say "nicht für mich" or "not me".
  - "only me" / "nur ich": add the writer, remove all other current people on the card.
  - "X, nicht Y" / "X, not Y": add X, remove Y. Leave every other current person untouched.
  - Pick names from the household members list only.
- title: ONLY set when the reply explicitly asks for a new title (e.g. "Der Titel soll ... heißen", "the title should be ...", "rename it to ..."). Otherwise set null. Do NOT invent a new title when only a person or fact changes.
- date: ONLY set ("YYYY-MM-DD") when the reply explicitly states a new date for the card. Otherwise set null.
- tags: ONLY add or remove tags the reply explicitly names. Never invent or drop unmentioned tags.
- content_fact_wrong: set true ONLY when the reply says a fact in the card's text or summary is wrong (wrong weekday, time, price, number, author/painter, location) or adds a new content point. Set false when only metadata (persons, title, date, tags) changes and the text does not contradict the reply.
- fact_changes: when content_fact_wrong is true, list each changed value as {"old": "<old value present in card>", "new": "<new value>"}. If the card's title or text attributes something to the wrong person (e.g. "Zeichnung von Bart Simpson" and reply says "Das hat Lisa gemalt, nicht Bart"), set content_fact_wrong: true AND include {"old": "Bart", "new": "Lisa"} in fact_changes. When content_fact_wrong is false, return []."""

_REWRITE_SYSTEM = """You update a family card's text or summary to fix one or more wrong facts.
Return ONLY a JSON object: {"text": "the updated text"}

Rules:
- Keep the card's language, structure, lists, and every unchanged detail verbatim.
- Replace only the wrong fact(s) named in the reply and fact_changes; remove the old wrong value completely.
- Do not append the reply as a new sentence or mention who wrote the reply.
- Do not add new facts, commentary, or headings."""


@dataclass(frozen=True)
class FactChange:
    """One old -> new value change identified in the card's content."""

    old: str
    new: str


@dataclass(frozen=True)
class ExtractedChanges:
    """Structured output of Step 1 (narrow extraction call)."""

    persons_add: tuple[str, ...] = ()
    persons_remove: tuple[str, ...] = ()
    title: str | None = None
    date: str | None = None
    tags_add: tuple[str, ...] = ()
    tags_remove: tuple[str, ...] = ()
    content_fact_wrong: bool = False
    fact_changes: tuple[FactChange, ...] = ()


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return ()
    return tuple(str(v).strip() for v in value if isinstance(v, (str, int)) and str(v).strip())


def parse_extracted(data: object) -> ExtractedChanges:
    """Parse Step 1's JSON dict into `ExtractedChanges`; invalid input yields no-op."""
    if not isinstance(data, dict):
        return ExtractedChanges()
    persons = data.get("persons") if isinstance(data.get("persons"), dict) else {}
    tags = data.get("tags") if isinstance(data.get("tags"), dict) else {}
    raw_title = data.get("title")
    title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else None
    raw_date = data.get("date")
    date = raw_date.strip() if isinstance(raw_date, str) and _ISO_DATE.match(raw_date.strip()) else None
    raw_facts = data.get("fact_changes") if isinstance(data.get("fact_changes"), list) else []
    facts: list[FactChange] = []
    for item in raw_facts:
        if isinstance(item, dict):
            old = str(item.get("old") or "").strip()
            new = str(item.get("new") or "").strip()
            if old or new:
                facts.append(FactChange(old=old, new=new))
    return ExtractedChanges(
        persons_add=_strings(persons.get("add")),
        persons_remove=_strings(persons.get("remove")),
        title=title,
        date=date,
        tags_add=_strings(tags.get("add")),
        tags_remove=_strings(tags.get("remove")),
        content_fact_wrong=bool(data.get("content_fact_wrong", False)),
        fact_changes=tuple(facts),
    )


# ── Step 2: deterministic field application ──────────────────────────────


def _spaced(value: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", value).casefold().split())


def _same_person(name: str, other: str, people: Sequence[Person]) -> bool:
    p1 = resolve(name, list(people)) if people else None
    p2 = resolve(other, list(people)) if people else None
    if p1 is not None and p2 is not None:
        return p1.id == p2.id
    return name.casefold().strip() == other.casefold().strip()


def _substitute_in_title(title: str, changes: Sequence[FactChange]) -> str:
    """Replace `old` with `new` in `title` only when `title` contains `old`."""
    updated = title
    for change in changes:
        if not change.old or not change.new:
            continue
        exact = re.compile(rf"(?<!\w){re.escape(change.old)}(?!\w)", re.IGNORECASE)
        if exact.search(updated):
            updated = exact.sub(change.new, updated)
            continue
        # Handle possessive forms such as "Barts Zeichnung" -> "Lisas Zeichnung".
        possessive = re.compile(rf"(?<!\w){re.escape(change.old)}(s|'s)(?!\w)", re.IGNORECASE)
        if possessive.search(updated):
            updated = possessive.sub(lambda m: f"{change.new}{m.group(1)}", updated)
    return updated


def apply_split_fields(filed: FiledCard, extracted: ExtractedChanges, *,
                       people: Sequence[Person]) -> ActualCard:
    """Step 2: apply `extracted` metadata changes to `filed` in plain code.

    The title changes only if `extracted.title` is set or if `filed.title`
    contains the old value of a changed fact. The text stays as filed until
    Step 3 runs (only when `extracted.content_fact_wrong` is true).
    """
    # People
    kept_people = [
        p for p in filed.persons
        if not any(_same_person(p, r, people) for r in extracted.persons_remove)
    ]
    for name in extracted.persons_add:
        person = resolve(name, list(people)) if people else None
        if person is None:
            continue
        if not any(_same_person(existing, person.first_name, people) for existing in kept_people):
            kept_people.append(person.first_name)

    # Tags
    drop_tags = {_spaced(t) for t in extracted.tags_remove}
    kept_tags = [t for t in filed.tags if _spaced(t) not in drop_tags]
    have_tags = {_spaced(t) for t in kept_tags}
    for tag in extracted.tags_add:
        if _spaced(tag) not in have_tags:
            kept_tags.append(tag)
            have_tags.add(_spaced(tag))

    # Date
    date = extracted.date if extracted.date else filed.date

    # Title: explicit rename wins; otherwise update only when title holds an old fact value.
    if extracted.title:
        title = extracted.title
    elif extracted.fact_changes:
        title = _substitute_in_title(filed.title, extracted.fact_changes)
    else:
        title = filed.title

    return ActualCard(
        title=title,
        persons=tuple(kept_people),
        date=date,
        tags=tuple(kept_tags),
        text=filed.text,
    )


# ── Step 1 & Step 3: async LLM calls ─────────────────────────────────────


def build_extract_messages(case: MatrixCase, people: Sequence[Person]) -> list[dict[str, str]]:
    """Build the Step 1 extraction conversation for `case`."""
    member_names = [p.first_name for p in people]
    card_payload = {
        "kind": case.card_kind,
        "title": case.filed.title,
        "persons": list(case.filed.persons),
        "date": case.filed.date,
        "tags": list(case.filed.tags),
        "text": case.filed.text,
    }
    user_content = (
        f"Household members: {json.dumps(member_names, ensure_ascii=False)}\n"
        f"Filed card:\n{json.dumps(card_payload, ensure_ascii=False, indent=2)}\n\n"
        f"Reply to card:\n" + "\n".join(case.corrections)
    )
    return [
        {"role": "system", "content": _EXTRACT_SYSTEM},
        {"role": "user", "content": user_content},
    ]


def build_rewrite_messages(case: MatrixCase, extracted: ExtractedChanges) -> list[dict[str, str]]:
    """Build the Step 3 text/summary rewrite conversation for `case`."""
    changes = [{"old": fc.old, "new": fc.new} for fc in extracted.fact_changes]
    user_content = (
        f"Card language: {case.language}\n"
        f"Current card text:\n---\n{case.filed.text}\n---\n\n"
        f"Reply:\n" + "\n".join(case.corrections) + "\n\n"
        f"Fact changes to apply: {json.dumps(changes, ensure_ascii=False)}"
    )
    return [
        {"role": "system", "content": _REWRITE_SYSTEM},
        {"role": "user", "content": user_content},
    ]


@dataclass(frozen=True)
class SplitRunResult:
    """Result of running all active steps of the split variant on one case."""

    card: ActualCard
    raw_answer: dict = field(default_factory=dict)
    llm_calls: int = 0


async def run_split_case(llm, case: MatrixCase, *, people: Sequence[Person],
                         max_tokens: int = 1024) -> SplitRunResult:
    """Execute Step 1 -> Step 2 -> conditional Step 3 against `llm`."""
    extract_messages = build_extract_messages(case, people)
    raw_step1 = await llm.converse(
        "classifier", extract_messages, json_mode=True, temperature=0.0, max_tokens=max_tokens,
    )
    calls = 1
    try:
        step1_json = json.loads(raw_step1 or "")
    except json.JSONDecodeError:
        step1_json = {}

    extracted = parse_extracted(step1_json)
    card = apply_split_fields(case.filed, extracted, people=people)
    raw_trace: dict = {"step1": step1_json}

    if extracted.content_fact_wrong and case.filed.text.strip():
        rewrite_messages = build_rewrite_messages(case, extracted)
        raw_step3 = await llm.converse(
            "classifier", rewrite_messages, json_mode=True, temperature=0.0, max_tokens=max_tokens,
        )
        calls += 1
        try:
            step3_json = json.loads(raw_step3 or "")
        except json.JSONDecodeError:
            step3_json = {}
        raw_trace["step3"] = step3_json
        new_text = str(step3_json.get("text") or "").strip() if isinstance(step3_json, dict) else ""
        if new_text:
            card = ActualCard(
                title=card.title,
                persons=card.persons,
                date=card.date,
                tags=card.tags,
                text=new_text,
            )

    return SplitRunResult(card=card, raw_answer=raw_trace, llm_calls=calls)
