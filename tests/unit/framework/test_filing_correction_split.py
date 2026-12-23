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
from stack.filing.correction.document import DocumentCorrection
from stack.filing.correction.split import correct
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


# ── The rewrite's check ──

GARAGE_SALE = {"title": "Garage sale", "persons": ["Homer"], "tags": [],
               "text": "Garage sale on Saturday from 9 to 1. Lamps are 5 dollars."}
LAMPS = whole_changes({"content_fact_wrong": True, "fact_changes": [{"old": "5", "new": "10"}]})


def test_a_rewrite_keeps_the_values_of_the_text_it_starts_from():
    """Given a card that says "9 to 1" and lamps at 5 dollars, when Homer
    says they are 10 and the rewrite keeps "9 to 1", then the rewrite is
    filed: the card's own values are no additions."""
    rewrite = "Garage sale on Saturday from 9 to 1. Lamps are 10 dollars."
    corrected = run(Corrector(LAMPS, {"text": rewrite}), GARAGE_SALE,
                    "lamps are 10 dollars, not 5", writer="Homer")
    assert corrected.text == rewrite


def test_a_rewrite_that_puts_another_value_of_the_text_in_the_corrected_place_keeps_the_text():
    """Given the same card, when the rewrite gives the lamps the 9 of
    "9 to 1" instead of the 10 Homer said, then the card keeps its text
    and the reason names the missing 10, also when the model named no
    fact."""
    rewrite = "Garage sale on Saturday from 9 to 1. Lamps are 9 dollars."
    no_facts = whole_changes({"content_fact_wrong": True})
    for changes in (LAMPS, no_facts):
        corrected = run(Corrector(changes, {"text": rewrite}), GARAGE_SALE,
                        "lamps are 10 dollars, not 5", writer="Homer")
        assert corrected.text is None and "missed 10" in corrected.refused


def test_a_rewrite_without_named_facts_may_replace_a_value_the_reply_gives():
    """Given a card that says "Saturday", when Marge writes "it was actually
    on sunday" and the model names no fact, then the rewrite with "Sunday"
    is taken: the new value the reply gives replaces the old one."""
    card = {"title": "Kite flight", "persons": ["Bart"], "tags": [],
            "text": "The kite flight is on Saturday at the park, and Bart brings the tail."}
    rewrite = card["text"].replace("Saturday", "Sunday")
    corrected = run(Corrector(whole_changes({"content_fact_wrong": True}), {"text": rewrite}),
                    card, "it was actually on sunday")
    assert corrected.text == rewrite and corrected.refused == ""


def test_a_rewrite_that_drops_a_value_a_person_added_by_hand_keeps_the_text():
    """Given a note whose shown text has hand-edited values (4 pm, lane 12,
    2 towels), when Marge moves it to Tuesday and the rewrite drops them,
    then the card keeps its text and the reason names what was lost."""
    card = {"title": "Swimming", "persons": ["Lisa"], "tags": [],
            "text": "Swimming on Monday at 4 pm, lane 12, bring 2 towels."}
    changes = whole_changes({"content_fact_wrong": True,
                             "fact_changes": [{"old": "Monday", "new": "Tuesday"}]})
    corrected = run(Corrector(changes, {"text": "Swimming on Tuesday."}), card, "it is tuesday")
    assert corrected.text is None
    assert corrected.refused == "lost 4; lost 12; lost 2"


def test_a_document_summary_rewritten_to_the_corrected_value_alone_keeps_the_summary():
    """Given a power bill's summary with its amount, date and account,
    when Homer says it is 48, not 84, and the rewrite answers "48 euros.",
    then the document keeps its summary, and its other fields still
    follow the correction."""
    summary = "Power bill of 84 euros for March, due on 2026-04-15, account 4711."
    filed = {"title": "Stromrechnung", "topics": ["strom"], "persons": ["homer"],
             "date": "2026-03-01", "summary": summary}
    correction = DocumentCorrection.of(filed, title="scan")
    changes = whole_changes({"content_fact_wrong": True, "fact_changes": [{"old": "84", "new": "48"}],
                             "title": "Stromrechnung März"})
    result = asyncio.run(correction.correct(
        Corrector(changes, {"text": "48 euros."}),
        [Correction("homer", "", "der Titel ist Stromrechnung März, es sind 48 Euro, nicht 84")],
        people=SIMPSONS))
    after = correction.after(result)
    assert after["summary"] == summary and result.refused
    assert after["title"] == "Stromrechnung März"


def test_a_photo_summary_rewritten_to_a_name_alone_keeps_the_summary():
    """Given a photo's summary of Bart's painting of the Springfield
    lighthouse, when Marge says Lisa painted it and the rewrite answers
    "Lisa.", then the card keeps its summary; the whole rewrite is taken."""
    card = {"title": "Leuchtturm", "persons": ["Bart"], "tags": [],
            "text": "Bart painted the Springfield lighthouse at the shore in 2025."}
    changes = whole_changes({"content_fact_wrong": True,
                             "fact_changes": [{"old": "Bart", "new": "Lisa"}]})
    short = run(Corrector(changes, {"text": "Lisa."}), card, "gemalt hat Lisa", kind="photo")
    assert short.text is None and "lost Springfield" in short.refused
    whole = "Lisa painted the Springfield lighthouse at the shore in 2025."
    assert run(Corrector(changes, {"text": whole}), card, "gemalt hat Lisa", kind="photo").text == whole
