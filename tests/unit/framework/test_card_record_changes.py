"""A card's record keeps the changes people made, and one module applies them in order.

The record is the card's sidecar. `stack.cards.record` reads and appends
its `changes` and replays them on a card, the latest change winning.
Driven as a caller drives it: a card's text or fields in, the card out.
"""

from __future__ import annotations

import json

from stacklets.memory.card_fields import SCHEMA_DIR
from stacklets.memory.sidecar_schema import sidecar_problems

from stack.cards.fields import FieldValues, with_fields
from stack.cards.record import Change, apply, change_between, changes_of, with_change
from stack.frontmatter import parse
from stack.cards.sources import Source, sidecar_text
from stack.ontology import Ontology

NOTE = ("---\ntype: note\ncard_id: note-3f2a1b9c0d\ntitle: Camping\ntags:\n  - paint\n---\n\n"
        "# Camping\n\nBring the tent.\n\n## Sources\n\n> bring the tent\n")
ORIGINAL = Source("original", "homer", "2026-10-20T08:00:00+00:00", "chat", "text", "$a:simpson",
                  quote="bring the tent")


def replay(text: str, changes, *, values: FieldValues, path: str, bucket: str) -> tuple[str, list[str]]:
    """The card's text with its changes applied, as a note's writer does it."""
    before = parse(text)
    after, left_out = apply(before, changes, values=values)
    return with_fields(text, before, after, path=path, bucket=bucket), left_out


def values(*people: str) -> FieldValues:
    return FieldValues(schemas=SCHEMA_DIR, person_ids=frozenset(people),
                       ontology=Ontology())


def tag(by: str, op: str, value: str, *, at: str, via: str) -> Change:
    return Change(by=by, at=at, via=via, ops=({"op": op, "field": "tags", "value": value},))


class TestReadingAndWritingChanges:

    def test_a_record_without_changes_reads_as_none_and_stays_valid(self):
        record = json.loads(sidecar_text(card_id="note-3f2a1b9c0d", filed_by="homer",
                                         sources=[ORIGINAL], made={}))

        assert changes_of(record) == []
        assert sidecar_problems(record) == []

    def test_a_change_is_kept_in_the_record_and_read_back_in_order(self):
        first = tag("marge", "add", "tent", at="2026-12-20T10:00:00+01:00", via="page")
        second = Change(by="lisa", at="2026-12-20T11:00:00+01:00", via="chat",
                        said="remove the tent tag", source="$r1:simpson",
                        ops=({"op": "remove", "field": "tags", "value": "tent"},))
        record = json.loads(sidecar_text(card_id="note-3f2a1b9c0d", filed_by="homer",
                                         sources=[ORIGINAL], made={}, changes=[first]))

        record = with_change(record, second)

        assert changes_of(record) == [first, second]
        assert sidecar_problems(record) == []

    def test_adding_a_change_leaves_the_given_record_alone(self):
        record = {"card_id": "note-3f2a1b9c0d", "filed_by": "homer", "sources": [], "made": {}}

        with_change(record, tag("marge", "add", "tent", at="2026-12-20T10:00:00+01:00", via="page"))

        assert "changes" not in record

    def test_a_change_of_the_schema_s_shape_only_is_valid(self):
        record = {"card_id": "note-3f2a1b9c0d", "filed_by": "homer", "sources": [], "made": {},
                  "changes": [{"by": "lisa", "at": "yesterday", "via": "page", "ops": []}]}

        assert sidecar_problems(record)


class TestReplay:

    def test_the_latest_change_wins(self):
        changes = [tag("marge", "add", "tent", at="2026-12-20T10:00:00+01:00", via="page"),
                   tag("lisa", "remove", "tent", at="2026-12-20T11:00:00+01:00", via="chat")]

        text, left_out = replay(NOTE, changes, values=values("marge", "lisa"),
                                path="family/notes/camping.md", bucket="family")

        assert "- paint" in text
        assert "tent" not in text.split("---")[1]
        assert left_out == []

    def test_a_change_that_no_longer_fits_is_left_out_and_named(self):
        gone = Change(by="marge", at="2026-12-20T10:00:00+01:00", via="page",
                      ops=({"op": "add", "field": "persons", "value": "bart"},))

        text, left_out = replay(NOTE, [gone], values=values("marge", "lisa"),
                                path="family/notes/camping.md", bucket="family")

        assert text == NOTE
        assert len(left_out) == 1
        assert "marge" in left_out[0] and "bart" in left_out[0]

    def test_a_writer_that_renders_from_fields_gets_fields_back(self):
        changes = [tag("lisa", "add", "tent", at="2026-12-20T10:00:00+01:00", via="page")]

        fields, left_out = apply({"type": "diary", "tags": ["paint"]}, changes, values=values("lisa"))

        assert fields["tags"] == ["paint", "tent"]
        assert left_out == []

    def test_no_changes_return_the_card_as_it_is(self):
        assert replay(NOTE, [], values=values(), path="p.md", bucket="family")[0] == NOTE


class TestChangeBetween:

    def test_one_added_tag_is_one_operation(self):
        before = {"type": "note", "title": "Camping", "tags": ["paint"]}
        after = {"type": "note", "title": "Camping", "tags": ["paint", "tent"]}

        change = change_between(before, after, by="lisa", at="2026-12-20T11:00:00+01:00",
                                via="chat", said="add the tent tag", source="$r1:simpson")

        assert change == Change(by="lisa", at="2026-12-20T11:00:00+01:00", via="chat",
                                said="add the tent tag", source="$r1:simpson",
                                ops=({"op": "add", "field": "tags", "value": "tent"},))

    def test_nothing_that_differs_is_no_change(self):
        card = {"type": "note", "title": "Camping", "tags": ["paint"]}

        assert change_between(card, dict(card), by="lisa", at="2026-12-20T11:00:00+01:00",
                              via="chat") is None

    def test_where_a_card_came_from_is_no_change(self):
        before = {"type": "note", "title": "Camping"}
        after = {**before, "capture_id": "$x", "model": "m"}

        assert change_between(before, after, by="lisa", at="2026-12-20T11:00:00+01:00",
                              via="chat") is None
