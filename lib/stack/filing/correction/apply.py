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
| title | The explicit new title. Otherwise the card's title, with each old fact value replaced by the new one ("Barts Zelt" becomes "Lisas Zelt"). |
| date | The new date, else the card's date. |
| tags, persons | The card's list with the additions and removals, after the guard of `changes.named_changes`. |

The guard of `changes` stays: a tag goes only when the correction names
it, and the people change only when the correction is about people. A
model can name a removal that nobody asked for, and a person-set tag
would then be lost without notice. The module is pure.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from stack.filing.correction.changes import Corrected, named_changes
from stack.filing.correction.extract import FactChange, FieldChanges
from stack.people import Person

__all__ = ["apply_changes", "substituted"]


def apply_changes(card: Mapping, changes: FieldChanges, *, said: str,
                  people: Sequence[Person] = (),
                  tag_names: Mapping[str, Sequence[str]] | None = None) -> Corrected:
    """The fields of `card` after `changes`, and which of them changed.

    ``card`` holds the card's ``title``, ``tags``, ``persons`` and
    ``date``; other keys pass through. ``said`` is the text of the
    corrections without their writers. ``people`` and ``tag_names`` are as
    for `named_changes`.

        apply_changes({"title": "BBQ", "tags": ["grill"]}, FieldChanges(date="2026-05-02"),
                      said="it was on Saturday").changed     # ('date',)
    """
    title = changes.title or substituted(str(card.get("title") or ""), changes.fact_changes)
    answer = {
        "title": title,
        "date": changes.date,
        "tags": {"add": list(changes.tags_add), "remove": list(changes.tags_remove)},
        "persons": {"add": list(changes.persons_add), "remove": list(changes.persons_remove)},
    }
    return named_changes(card, answer, said=said, people=people, tag_names=tag_names)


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
