"""document: a filed document's correction, in the three steps of `split`.

    correction = DocumentCorrection.of(filed, title="scan-47")
    result = await correction.correct(classifier, corrections, people=people)
    classification = correction.after(result)
    # classification: the filing with the corrected title, topics, persons,
    # date and summary, which the archivist writes to Paperless

A document is corrected from its first filing and every correction in
time order. The first filing is the data of the `document.filed`
envelope. The model sees the filing's fields and its summary, names what
the corrections change (`extract`), and plain code applies it (`apply`).
The summary is written again only when a correction says a fact in it is
wrong (`rewrite`).

`changes.named_changes` keeps the tags and people that the corrections do
not name. The type and the correspondent stay as filed. The module makes
no I/O of its own: the caller's classifier makes the model calls.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from stack.cards.events import Correction, text_of
from stack.people import Person

from . import split
from .split import CardCorrection, Corrector

__all__ = ["DocumentCorrection"]


@dataclass(frozen=True)
class DocumentCorrection:
    """A document's filing as the correction sees it.

    ``first`` is the filing as first made: title, date, topics, persons,
    correspondent, document type and summary. ``card`` holds the fields
    that a correction can change: title, tags, persons and date.

        DocumentCorrection.of({"title": "Fuel receipt", "topics": ["vehicle"]}, title="scan-47").card
        # {'title': 'Fuel receipt', 'tags': ['vehicle'], 'persons': [], 'date': None}
    """

    first: dict
    card: dict

    @classmethod
    def of(cls, filed: dict | None, *, title: str | None) -> DocumentCorrection:
        """The correction of a document filed as `filed`.

        A thread that does not reach the filing gives no `filed`. The
        correction then starts from the document's title alone."""
        first = dict(filed or {"title": title})
        return cls(first, {"title": first.get("title"), "tags": list(first.get("topics") or []),
                           "persons": list(first.get("persons") or []), "date": first.get("date")})

    async def correct(self, corrector: Corrector, corrections: Sequence[Correction], *,
                      people: Sequence[Person], language: str = "") -> CardCorrection | None:
        """The document after `corrections`; None when the model's answer is unreadable.

        The model sees the summary as the document's text, because the
        summary is what the card shows and what a fact correction fixes."""
        summary = str(self.first.get("summary") or "")
        return await split.correct(corrector, {**self.card, "text": summary},
                                   [c.message() for c in corrections], said=text_of(corrections),
                                   people=people, kind="document", language=language)

    def after(self, result: CardCorrection) -> dict:
        """The filing after `result`, a classification that
        `apply_classification` writes to Paperless."""
        fields = result.fields
        corrected = {**self.first, "title": fields["title"], "topics": fields["tags"],
                     "persons": fields["persons"], "date": fields.get("date")}
        if result.text:
            corrected["summary"] = result.text
        return corrected
