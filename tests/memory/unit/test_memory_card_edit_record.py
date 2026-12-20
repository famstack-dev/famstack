"""A change to a note is written into its record, in the commit that changes the card.

A rebuild of a note replays the changes its record holds (ADR-026).
A change that no record holds is lost the next time the note is filed
again. The card write endpoint therefore writes the card and its record
together.

These tests send the change as a person does, with `stack memory card
edit`. They read what the memory holds afterwards: the commits, the card
and its sidecar. The endpoint is the curator's own over memory's test
instance (`running_memory`). The data is the Simpsons'.

- a change of a note is one commit that holds the card and the record;
- a card that no record could keep a change of is refused, and nothing is written;
- an old card that breaks the schema in a field the change does not name still takes the change;
- a tag of a topic that the card's readers may not read is refused with the endpoint's sentence.
"""

from __future__ import annotations

import json

import pytest

from stack.cards.record import changes_of
from stack.frontmatter import parse
from stack.memory import Refused
from tests.memory.unit.dsl import commit
from tests.memory.unit.instance import git
from tests.memory.unit.simpsons_cards import FAMILY_NOTE, ONTOLOGY, VAULT

NOTE = "marge/notes/2026/10/art-supplies.md"
SIDECAR = "marge/notes/2026/10/art-supplies.json"
NOTE_ID = "note-7f3a9c21e4"
BOOKMARK_ID = "bookmark-5c4d3e2f1a"
BOOKMARK = "family/bookmarks/2026/10/krusty-burger.md"
CANNOT_BE_EDITED = "This card cannot be edited yet."


def record_of(memory, path: str = SIDECAR) -> dict:
    return json.loads(memory.page(path))


@pytest.fixture
def marge(memory):
    return memory.person("marge")


def test_a_change_of_a_note_is_one_commit_that_holds_the_card_and_its_record(memory, marge):
    """Given Marge's note. When she adds the tag `paint` with the command.
    Then one commit by her holds the note and its sidecar.

    The sidecar's record names her change."""
    marge.edits(NOTE_ID, "--add", "tags=paint")

    assert memory.new_commits() == [commit(by="marge", saying="edit: Art supplies for next time")]
    assert sorted(git(memory.vault, "show", "--name-only", "--format=", "HEAD").split()) == sorted([NOTE, SIDECAR])
    [change] = changes_of(record_of(memory))
    assert (change.by, change.via) == ("marge", "command")
    assert change.ops == ({"op": "add", "field": "tags", "value": "paint"},)
    assert "paint" in parse(memory.page(NOTE))["tags"]


def test_a_second_change_is_recorded_after_the_first(memory, marge):
    marge.edits(NOTE_ID, "--add", "tags=paint")
    marge.edits(NOTE_ID, "--remove", "tags=paint", "--set", "title=Brushes and paper")

    first, second = changes_of(record_of(memory))
    assert first.ops == ({"op": "add", "field": "tags", "value": "paint"},)
    assert {"op": "remove", "field": "tags", "value": "paint"} in second.ops
    assert {"op": "set", "field": "title", "value": "Brushes and paper"} in second.ops
    assert "# Brushes and paper" in memory.page(NOTE)


def test_a_change_that_changes_nothing_writes_no_record(memory, marge):
    marge.edits(NOTE_ID, "--set", "title=Art supplies for next time")

    assert memory.new_commits() == []
    assert "changes" not in record_of(memory)


def test_a_bookmark_cannot_be_edited_and_nothing_is_written(memory, marge):
    """Given a bookmark, which keeps no record of changes. When Marge changes its title.
    Then she is told the card cannot be edited yet.

    The memory holds no new commit."""
    marge.edits(BOOKMARK_ID, "--set", "title=Krusty menu")

    assert marge.was_told(CANNOT_BE_EDITED)
    assert memory.new_commits() == []
    assert parse(memory.page(BOOKMARK))["title"] == "Krusty Burger menu"


# ── An old card with a problem the change does not touch ─────────────────

OLD = "marge/notes/2026/09/old-note.md"
OLD_ID = "note-9a8b7c6d5e"
OLD_CARD = (f"---\ntype: note\ncard_id: {OLD_ID}\ntitle: Old note\ndate: \"2026-09-01\"\n"
            "persons:\n  - nobody\n---\n\n# Old note\n\nFrom before the family changed.\n\n"
            "## Sources\n\n> old words\n")
OLD_SIDECAR = json.dumps({"card_id": OLD_ID, "filed_by": "marge", "made": {}, "sources": [
    {"role": "original", "person": "marge", "time": "2026-09-01T10:00:00Z", "channel": "chat",
     "kind": "text", "id": "$old:simpson"}]}, indent=2) + "\n"


@pytest.mark.parametrize("memory", [{**VAULT, OLD: OLD_CARD, OLD.replace(".md", ".json"): OLD_SIDECAR}],
                         indirect=True)
def test_a_note_with_an_old_invalid_value_still_saves_a_title(memory, marge):
    """Given a note whose people name someone outside the family. When Marge changes its
    title. Then the title is saved.

    The change does not touch the people."""
    marge.edits(OLD_ID, "--set", "title=A new title")

    assert memory.new_commits() == [commit(by="marge", saying="edit: A new title")]
    assert parse(memory.page(OLD))["title"] == "A new title"


@pytest.mark.parametrize("memory", [{**VAULT, OLD: OLD_CARD, OLD.replace(".md", ".json"): OLD_SIDECAR}],
                         indirect=True)
def test_a_change_to_the_invalid_field_itself_is_still_refused(memory, marge):
    marge.edits(OLD_ID, "--add", "persons=nobody-else")

    assert memory.new_commits() == []
    assert marge.was_told("persons")


# ── A topic of another place ─────────────────────────────────────────────

SURPRISE = {"marge/surprise-party/topic.md": (
    "---\ntype: topic\ncard_id: topic-surprise-party\ntitle: Homers 40th\n---\n\n# Homers 40th\n")}


@pytest.mark.parametrize("memory", [{**VAULT, **FAMILY_NOTE, "ontology.toml": ONTOLOGY, **SURPRISE}],
                         indirect=True)
def test_a_tag_naming_the_private_topic_of_another_place_is_a_422_with_the_endpoints_sentence(memory):
    """Given Marge's own topic. When Homer tags the family's note with it.
    Then the endpoint answers 422 with the field and what it may hold.

    It writes nothing."""
    card, version = memory.api.card("note-1a2b3c4d5e")

    with pytest.raises(Refused) as refused:
        memory.api.edit("note-1a2b3c4d5e", {"tags": ["surprise-party"]}, version=version, by="homer")

    assert refused.value.status == 422
    [problem] = refused.value.errors
    assert problem["field"] == "tags"
    assert "surprise-party" not in json.dumps(problem["allowed"])
    assert memory.new_commits() == []
