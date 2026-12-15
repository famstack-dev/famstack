"""A correction in three steps: only what the replies name changes.

`stack.filing.correction.split.correct` is the one runner every card kind
calls. These tests call it as the note, photo and document paths do, with
a stand-in corrector that answers as a model would. Step 1's answer is
read by `extract.read_changes`, applied by `apply.apply_changes`, and step
3 runs only when a fact in the text is wrong. Each case states one rule.
"""

from __future__ import annotations

import asyncio

from stack.filing.correction.apply import apply_changes, substituted
from stack.filing.correction.extract import FactChange, FieldChanges, read_changes
from stack.cards.events import Correction
from stack.filing.correction.note import note_reading
from stack.filing.correction.split import CardCorrection, correct
from stack.filing.refile import Rebuild
from stack.people import Person
from tests.model import whole_changes

SIMPSONS = [Person("homer", "Homer Simpson"), Person("marge", "Marge Simpson"),
            Person("bart", "Bart Simpson"), Person("lisa", "Lisa Simpson")]
DRAWING = {"title": "Meine Familie - Zeichnung von Bart Simpson", "persons": ["Bart"],
           "tags": ["Kunst", "Schule"], "date": "2026-03-02",
           "text": "Eine Zeichnung der Familie, gemalt von Bart."}


class Corrector:
    """Answers the two steps with fixed objects and counts the calls."""

    def __init__(self, changes: object, text: object = None):
        self.changes, self.text = changes, text
        self.calls: list[str] = []

    async def correction_changes(self, messages):
        self.calls.append("extract")
        return self.changes

    async def corrected_text(self, messages):
        self.calls.append("rewrite")
        return self.text if self.text is not None else {}


def run(corrector, card, said, *, writer="Marge", kind="note"):
    return asyncio.run(correct(corrector, card, [f"{writer}: {said}"], said=said,
                               people=SIMPSONS, kind=kind))


# ── Step 1: reading the answer ──

def test_an_empty_or_non_object_answer_is_unreadable():
    assert read_changes({}) is None
    assert read_changes("no") is None
    assert read_changes(["Lisa"]) is None


def test_a_part_of_an_answer_writes_nothing():
    """Given a drawing filed for Bart, when Marge says "nicht Bart, Lisa"
    and the model answers only a plain list of people, then nothing
    changes: applied, the part would add Lisa and keep Bart."""
    assert run(Corrector({"persons": ["Lisa"]}), DRAWING, "nicht Bart, Lisa") is None
    whole = whole_changes({"persons": {"add": ["Lisa"], "remove": ["Bart"]}})
    assert run(Corrector({k: v for k, v in whole.items() if k != "date"}),
               DRAWING, "nicht Bart, Lisa") is None
    assert run(Corrector({**whole, "persons": {"add": "Lisa", "remove": []}}),
               DRAWING, "nicht Bart, Lisa") is None
    assert run(Corrector({**whole, "content_fact_wrong": "yes"}),
               DRAWING, "nicht Bart, Lisa") is None
    assert run(Corrector(whole), DRAWING, "nicht Bart, Lisa").fields["persons"] == ["Lisa"]


def test_a_date_counts_only_in_iso_form():
    said = "das war am Dienstag, dem 3. März"
    assert run(Corrector(whole_changes({"date": "Dienstag"})), DRAWING, said).changed == ()
    assert run(Corrector(whole_changes({"date": "2026-03-03"})), DRAWING, said).changed == ("date",)


# ── Step 2: applying the changes ──

def test_not_me_keeps_only_the_named_person():
    """Given Homer's power bill names Homer, when Homer says it is for
    Marge, not for him, then only Marge stays."""
    bill = {"title": "Stromrechnung", "persons": ["Homer"], "tags": ["Strom"]}
    changes = FieldChanges(persons_add=("Marge",), persons_remove=("Homer",))
    fields = apply_changes(bill, changes, said="Das ist für Marge, nicht für mich",
                           people=SIMPSONS, writers=["Homer"]).fields
    assert fields["persons"] == ["Marge"]
    assert fields["tags"] == ["Strom"]


def test_the_title_follows_a_fact_it_holds():
    facts = [FactChange("Bart", "Lisa")]
    assert substituted("Meine Familie - Zeichnung von Bart Simpson", facts) == \
        "Meine Familie - Zeichnung von Lisa Simpson"
    assert substituted("Barts Zeichnung", facts) == "Lisas Zeichnung"
    assert substituted("Familienzeichnung", facts) == "Familienzeichnung"


def test_an_unknown_person_is_not_added():
    card = {"title": "Zelt", "persons": ["Bart"], "tags": []}
    corrected = apply_changes(card, FieldChanges(persons_add=("Milhouse",)),
                              said="Milhouse war auch dabei", people=SIMPSONS)
    assert corrected.fields["persons"] == ["Bart"]
    assert corrected.unknown == ("Milhouse",)


def test_a_tag_goes_only_when_the_correction_names_it():
    card = {"title": "Zelt", "persons": [], "tags": ["Camping", "Einkauf"]}
    changes = FieldChanges(tags_add=("Reise",), tags_remove=("Einkauf", "Camping"))
    fields = apply_changes(card, changes, said="Einkauf ist falsch, das ist Reise",
                           people=SIMPSONS).fields
    assert fields["tags"] == ["Camping", "Reise"]


# ── The runner ──

def test_not_bart_lisa_changes_only_what_named_bart():
    """Given a drawing filed for Bart, when Marge says "nicht Bart, Lisa",
    then the card names Lisa, the title follows, the tags stay, and the
    text is rewritten once because it named Bart."""
    corrector = Corrector(whole_changes(
        {"persons": {"add": ["Lisa"], "remove": ["Bart"]}, "content_fact_wrong": True,
         "fact_changes": [{"old": "Bart", "new": "Lisa"}]}),
        {"text": "Eine Zeichnung der Familie, gemalt von Lisa."})
    corrected = run(corrector, DRAWING, "nicht Bart, Lisa")
    assert corrected.fields["persons"] == ["Lisa"]
    assert corrected.fields["title"] == "Meine Familie - Zeichnung von Lisa Simpson"
    assert corrected.fields["tags"] == ["Kunst", "Schule"]
    assert corrected.fields["date"] == "2026-03-02"
    assert corrected.text == "Eine Zeichnung der Familie, gemalt von Lisa."
    assert corrector.calls == ["extract", "rewrite"]


def test_a_photo_date_correction_changes_only_the_date_with_one_call():
    corrector = Corrector(whole_changes({"date": "2026-03-03"}))
    corrected = run(corrector, DRAWING, "das war am Dienstag", kind="photo")
    assert corrected.changed == ("date",)
    assert {k: v for k, v in corrected.fields.items() if k != "date"} == \
        {k: v for k, v in DRAWING.items() if k not in ("date", "text")}
    assert corrected.text is None
    assert corrector.calls == ["extract"]


def test_a_question_changes_nothing():
    """Given a drawing filed for Bart, when Marge asks a question and the
    model answers it with changes to every field and the text, then the
    card stays as it is."""
    corrector = Corrector(whole_changes({
        "title": "Lisas Zeichnung", "date": "2026-06-01",
        "persons": {"add": ["Lisa"], "remove": ["Bart"]},
        "tags": {"add": ["Lisa"], "remove": ["Kunst"]}, "content_fact_wrong": True,
        "fact_changes": [{"old": "Bart", "new": "Lisa"}]}),
        {"text": "Eine Zeichnung der Familie, gemalt von Lisa."})
    corrected = run(corrector, DRAWING, "Hat Bart das am 1. Juni gemalt, nicht Lisa?")
    assert corrected.changed == ()
    assert corrected.text is None
    assert corrector.calls == ["extract"]


def test_a_field_the_reply_does_not_name_keeps_its_value():
    """Given a drawing filed for Bart, when Marge says only that the
    drawing is for school and the model also answers another title, date,
    person and fact, then nothing of those changes."""
    corrector = Corrector(whole_changes({
        "title": "Lisas Zeichnung", "date": "2026-06-01",
        "persons": {"add": ["Lisa"], "remove": ["Bart"]}, "content_fact_wrong": True,
        "fact_changes": [{"old": "Bart", "new": "Lisa"}]}),
        {"text": "Eine Zeichnung der Familie, gemalt von Lisa."})
    corrected = run(corrector, DRAWING, "das ist für die Schule")
    assert corrected.changed == ()
    assert corrected.changes.fact_changes == ()
    assert corrected.text is None
    assert corrector.calls == ["extract"]


def test_a_broken_first_answer_gives_none():
    assert run(Corrector({}), DRAWING, "nicht Bart, Lisa") is None


def test_an_empty_rewrite_gives_none():
    corrector = Corrector(whole_changes({"content_fact_wrong": True,
                                         "fact_changes": [{"old": "Bart", "new": "Lisa"}]}),
                          {"text": " "})
    assert run(corrector, DRAWING, "gemalt hat Lisa") is None


# ── The note's text check ──

def test_a_rewrite_may_keep_the_values_of_the_text_it_starts_from():
    """Given a voice memo whose words say "nine to one" and whose card
    says "9 to 1", when a reply fixes the lamps' price, then the rewrite
    that keeps "9 to 1" is filed: those values are no additions."""
    words = ("just talked to ned about the garage sale saturday nine to one he lends us "
             "two tables and lamps are five dollars")
    shown = "Garage sale on Saturday from 9 to 1. Ned lends us 2 tables, and lamps are 5 dollars."
    rebuild = Rebuild("Homer", shown, (Correction("homer", "2026-11-14T10:00:00+00:00",
                                                  "lamps are 10 dollars, not 5"),),
                      {"title": "Garage sale", "persons": ["homer"]}, current=shown)
    rewrite = shown.replace("5 dollars", "10 dollars")
    result = CardCorrection({"title": "Garage sale", "persons": ["homer"]}, (), (), rewrite,
                            FieldChanges(content_fact_wrong=True,
                                         fact_changes=(FactChange("5", "10"),)), "t")
    reading = note_reading(result, rebuild, words=words, prior=shown, todos=False, model=None)
    assert reading.clean == rewrite
