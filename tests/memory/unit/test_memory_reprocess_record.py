"""`stack memory reprocess` replays the changes a note's record holds after the model.

The record of a note (ADR-026) holds what people changed. A refile writes
the card again from its sources. The changes apply after the model.
Its answer therefore never writes over them. A change that no longer fits
is left out, and the report names it.

The command, the bot half and the memory are the real ones. They are the
same as in `test_memory_reprocess_surface`.

- a note with a recorded change keeps it in the proposal and after the apply;
- a change that adds a person who left the family leaves the person out, and the report names the change.
"""

from __future__ import annotations

import json

from tests.memory.unit.test_memory_reprocess_surface import (  # noqa: F401  (the fixtures)
    TRIP, TRIP_CARD, TRIP_SIDE, TRIP_SIDECAR, _Model, _reprocess, stack as stack,
)

ID = "note-26933f6ef8"
ANSWER = {"title": "Trip", "tags": ["trip"], "persons": ["Homer"], "clean": ""}


def _recorded(*ops: dict) -> str:
    """The trip's sidecar with one change by Marge holding `ops`."""
    record = json.loads(TRIP_SIDECAR)
    record["changes"] = [{"by": "marge", "at": "2026-10-21T09:00:00+00:00", "via": "page", "ops": list(ops)}]
    return json.dumps(record, indent=2) + "\n"


def test_a_note_with_a_recorded_change_keeps_it_in_the_proposal_and_after_the_apply(stack, httpserver):
    """Given Marge changed the title and it is recorded. When the note is reprocessed.
    Then the title is hers in the proposal and after the apply.

    The record still holds her change."""
    stck, memory = stack({TRIP: TRIP_CARD, TRIP_SIDE: _recorded({"op": "set", "field": "title", "value": "Our trip"})})
    _Model(httpserver, ANSWER)

    preview = _reprocess(stck, ID)
    applied = _reprocess(stck, "--apply", preview["proposal_id"])

    assert "title: Our trip" in preview["proposed"]["file"]
    assert applied.get("ok"), applied
    assert "title: Our trip" in memory.text(TRIP)
    assert json.loads(memory.text(TRIP_SIDE))["changes"][0]["ops"][0]["value"] == "Our trip"


def test_a_change_that_adds_a_person_who_left_the_family_leaves_the_person_out(stack, httpserver):
    """Given a recorded change that adds a person who left the family.
    When the note is reprocessed. Then the person is not on the card.

    The report names the change."""
    stck, _ = stack({TRIP: TRIP_CARD, TRIP_SIDE: _recorded({"op": "add", "field": "persons", "value": "maggie"})})
    _Model(httpserver, ANSWER)

    preview = _reprocess(stck, ID)

    assert "maggie" not in preview["proposed"]["file"]
    assert any("maggie" in line for line in preview["left_out"]), preview["left_out"]
