"""apply: step 2 of a correction, the named field changes applied in plain code.

    changes = FieldChanges(persons_add=("Lisa",), persons_remove=("Bart",),
                           content_fact_wrong=True, fact_changes=(FactChange("Bart", "Lisa"),))
    corrected = apply_changes({"title": "Barts Zelt", "persons": ["Bart"], "tags": ["camping"]},
                              changes, said="nicht Bart, Lisa", people=SIMPSONS)
    corrected.fields    # {'title': 'Lisas Zelt', 'persons': ['Lisa'], 'tags': ['camping']}

Step 1 (`extract`) says what the corrections name. This module turns that
into the card's new fields, with no model call. A field that the changes
do not name keeps its value, because nothing else writes it.

| Field | After the correction |
|---|---|
| title | The explicit new title, when the correction names it. Otherwise the card's title, with each named fact's old value replaced by the new one ("Barts Zelt" becomes "Lisas Zelt"). |
| date | The new date, when the correction names a date, else the card's date. |
| tags, persons | The card's list with the additions and removals, after the guard of `changes.named_changes`. |

Every field keeps the guard of `changes`: it changes only when the
correction names it. A fact change counts only when the correction holds
a word of its old or new value (`named_facts`). A model can answer a
change that nobody asked for, for example to a question, and a value
that a person set would then be lost without notice. The module is pure.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from stack.filing.correction.changes import Corrected, named_changes
from stack.filing.correction.extract import FactChange, FieldChanges
from stack.people import Person

__all__ = ["apply_changes", "named_facts", "substituted"]


def apply_changes(card: Mapping, changes: FieldChanges, *, said: str,
                  people: Sequence[Person] = (),
                  tag_names: Mapping[str, Sequence[str]] | None = None,
                  writers: Sequence[str] = ()) -> Corrected:
    """The fields of `card` after `changes`, and which of them changed.

    ``card`` holds the card's ``title``, ``tags``, ``persons`` and
    ``date``; other keys pass through. ``said`` is the text of the
    corrections without their writers. ``people``, ``tag_names`` and
    ``writers`` are as for `named_changes`. The fact changes must be named
    ones already (`named_facts`).

        apply_changes({"title": "BBQ", "tags": ["grill"]}, FieldChanges(date="2026-05-02"),
                      said="it was on Saturday").changed     # ('date',)
    """
    answer = {
        "title": changes.title,
        "date": changes.date,
        "tags": {"add": list(changes.tags_add), "remove": list(changes.tags_remove)},
        "persons": {"add": list(changes.persons_add), "remove": list(changes.persons_remove)},
    }
    corrected = named_changes(card, answer, said=said, people=people, tag_names=tag_names,
                              writers=writers)
    title = str(card.get("title") or "")
    followed = substituted(title, changes.fact_changes)
    if "title" in corrected.changed or followed == title:
        return corrected
    changed = tuple(k for k in ("title", "tags", "persons", "date")
                    if k == "title" or k in corrected.changed)
    return Corrected({**corrected.fields, "title": followed}, changed, corrected.unknown)


def named_facts(facts: Sequence[FactChange], said: str) -> tuple[FactChange, ...]:
    """The fact changes of `facts` that the correction `said` names.

    A fact change counts when `said` holds a word of its old or its new
    value: a number, or a word of three letters or more. The model may
    answer a fact change to a question, or to a reply about another
    fact, and its rewrite would then change the text.

        named_facts([FactChange("5 dollars", "10 dollars")], "lamps are 10 now")
        # (FactChange(old='5 dollars', new='10 dollars'),)
        named_facts([FactChange("Bart", "Lisa")], "Did Marge paint it?")     # ()
    """
    words = {w.casefold() for w in re.findall(r"\w+", said)}

    def named(value: str) -> bool:
        return any(w.casefold() in words for w in re.findall(r"\w+", value)
                   if w.isdigit() or len(w) >= 3)

    return tuple(f for f in facts if named(f.old) or named(f.new))


def substituted(text: str, facts: Sequence[FactChange]) -> str:
    """`text` with each old fact value replaced by its new one, as a word of its own.

    A possessive form of the old value counts too ("Barts", "Bart's"), so a
    title that names a person by its possessive follows the correction. A
    value that `text` does not hold changes nothing.

        substituted("Barts Zeichnung", [FactChange("Bart", "Lisa")])    # 'Lisas Zeichnung'
        substituted("Tuesday 7 pm", [FactChange("Monday", "Tuesday")])  # 'Tuesday 7 pm'
    """
    for fact in facts:
        if not fact.old or not fact.new:
            continue
        exact = re.compile(rf"(?<!\w){re.escape(fact.old)}(?!\w)", re.IGNORECASE)
        if exact.search(text):
            text = exact.sub(lambda _m, new=fact.new: new, text)
            continue
        possessive = re.compile(rf"(?<!\w){re.escape(fact.old)}(s|'s)(?!\w)", re.IGNORECASE)
        text = possessive.sub(lambda m, new=fact.new: f"{new}{m.group(1)}", text)
    return text
