"""Migration memory/0014 moves the changes people made to notes and diary cards into their records.

Until the update, a note's hand edits lived only in git history, and a
diary card a person changed was frozen by its `digest:` line. The
migration appends one change per hand edit to the note's sidecar, with
`via: migration` and the commit's sha. It gives a diary card a person
changed one change with its current fields, and takes the digest line off
every diary card. Then a rebuild can stop reading git history and lose no
edit.

The notes: Marge added a tag by hand, Lisa later changed the title. A
second note nobody edited, a bookmark and a diary entry stay as they are.
The diary cards: one the compile wrote and nobody changed, one Marge
changed in Forgejo, and one whose record already holds a change of Lisa's.

The memory is memory's test instance (`running_memory`): Forgejo, the
curator's clone and the curator, which commits the files. The data is the
Simpsons'.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from stack.cards.record import changes_of
from stack.cards.sources import ORIGINAL, Source, render_sources, sidecar_path, sidecar_text
from stack.digest import signed
from stack.migrations import MigrationContext, Migrations
from stacklets.memory.bot.diary.card import Card, card_path, render, render_sidecar
from stacklets.memory.record_changes import record_changes
from tests.household import HOUSEHOLD_FILES
from tests.memory.unit.diary_cards import diary_card_of
from tests.memory.unit.instance import RunningMemory, git, running_memory

MEMORY_STACKLET = Path(__file__).resolve().parent.parent.parent.parent / "stacklets" / "memory"
TRAILER = "Migration: memory/0014"
TENT = "family/notes/2026/12/tent-3f2a1b.md"
PLAIN = "family/notes/2026/12/milk-9c1d2e.md"
BOOKMARK = "family/bookmarks/2026/12/recipe-c0ffee.md"
DIARY = "family/diary/entries/2026/12/2026-12-01-b48902f590.md"
MARGE_AT = "2026-12-02T09:00:00Z"
LISA_AT = "2026-12-03T18:30:00Z"


# ── Notes ────────────────────────────────────────────────────────────────────


def _note(path: str, card_id: str, title: str, tags: list[str]) -> tuple[str, str, str]:
    """A note filed with its sources, as the card and its sidecar hold them."""
    source = Source(ORIGINAL, "homer", "2026-12-01T08:00:00+00:00", "chat", "text", f"${card_id}",
                    quote="we need a tent")
    listed = "".join(f"  - {t}\n" for t in tags)
    card = (f"---\ntype: note\ncard_id: {card_id}\ntitle: {title}\ntags:\n{listed}"
            f"timestamp: \"2026-12-01T08:00:00Z\"\n---\n\n# {title}\n\nWe need a tent.\n\n"
            f"{render_sources([source])}\n")
    side = sidecar_text(card_id=card_id, filed_by="homer", sources=[source],
                        made={"at": "2026-12-01T08:00:01+00:00"})
    return path, card, side


_TENT, TENT_TEXT, TENT_SIDE = _note(TENT, "note-3f2a1b9c0d", "Tent", ["camping"])
_MILK, MILK_TEXT, MILK_SIDE = _note(PLAIN, "note-9c1d2e0f11", "Milk", ["groceries"])
BOOKMARK_TEXT = ("---\ntype: bookmark\ncard_id: bookmark-c0ffee0001\ntitle: Recipe\n---\n\n# Recipe\n")
DIARY_TEXT = ("---\ntype: diary\ncard_id: diary-b48902f590\ntitle: A day\ntags:\n  - camping\n---\n\n# A day\n")

FILED = {**HOUSEHOLD_FILES, TENT: TENT_TEXT, sidecar_path(TENT): TENT_SIDE,
         PLAIN: MILK_TEXT, sidecar_path(PLAIN): MILK_SIDE,
         BOOKMARK: BOOKMARK_TEXT, DIARY: DIARY_TEXT}


@pytest.fixture
def edited(tmp_path) -> Iterator[tuple[RunningMemory, str, str]]:
    """The memory after Marge's tag edit and Lisa's title edit, with the sha of each edit."""
    with running_memory(tmp_path / "data", FILED, seeded_by="memory-bot",
                        seeded_as="capture: Tent") as memory:
        marge = memory.edited_in_forgejo(
            {TENT: TENT_TEXT.replace("  - camping\n", "  - camping\n  - tent\n")},
            by="marge", at=MARGE_AT)
        lisa = memory.edited_in_forgejo(
            {TENT: TENT_TEXT.replace("  - camping\n", "  - camping\n  - tent\n")
             .replace("title: Tent", "title: Tent for the lake")},
            by="lisa", at=LISA_AT)
        yield memory, marge, lisa


def _note_record(memory: RunningMemory, path: str) -> dict:
    return json.loads(memory.page(sidecar_path(path)))


def test_each_hand_edit_of_a_note_becomes_a_change_in_its_record(edited):
    """Given Marge added a tag and Lisa changed the title by hand.
    When the migration runs.
    Then the record holds both changes in commit order, each with its sha.
    And the card's text is as it was."""
    memory, marge, lisa = edited
    text_before = memory.page(TENT)

    record_changes(memory.api, memory.vault, trailer=TRAILER)

    changes = changes_of(_note_record(memory, TENT))
    assert [(c.by, c.at, c.via, c.commit) for c in changes] == [
        ("marge", MARGE_AT, "migration", marge), ("lisa", LISA_AT, "migration", lisa)]
    assert changes[0].ops == ({"op": "add", "field": "tags", "value": "tent"},)
    assert changes[1].ops == ({"op": "set", "field": "title", "value": "Tent for the lake"},)
    assert memory.page(TENT) == text_before


def test_a_second_run_adds_nothing_to_a_note_and_commits_nothing(edited):
    """Given the migration ran.
    When it runs again.
    Then it adds no change and makes no commit."""
    memory, _, _ = edited
    record_changes(memory.api, memory.vault, trailer=TRAILER)
    memory.wait_until_pushed()
    head = git(memory.vault, "rev-parse", "HEAD")
    record = _note_record(memory, TENT)

    found, sha = record_changes(memory.api, memory.vault, trailer=TRAILER)

    assert (sha, found.links.changes) == (None, {})
    assert git(memory.vault, "rev-parse", "HEAD") == head
    assert _note_record(memory, TENT) == record



def test_a_note_nobody_edited_a_bookmark_and_a_diary_entry_stay_as_they_are(edited):
    """Given a note, a bookmark and a diary entry nobody edited by hand.
    When the migration runs.
    Then their files are unchanged."""
    memory, _, _ = edited
    before = {p: memory.page(p) for p in (PLAIN, sidecar_path(PLAIN), BOOKMARK, DIARY)}

    found, _ = record_changes(memory.api, memory.vault, trailer=TRAILER)

    assert set(found.links.changes) == {sidecar_path(TENT)}
    assert {p: memory.page(p) for p in before} == before


def test_the_update_runs_it_as_migration_0014(edited, tmp_path):
    """Given the migrations run as `stack up memory` runs them.
    When the update reaches 0014.
    Then it commits a note's changes with its trailer."""
    memory, marge, lisa = edited
    migrations = Migrations("memory", MEMORY_STACKLET, tmp_path / "data" / "memory")

    outcome = migrations.run(
        lambda m: MigrationContext(m, stack=memory.stack, stacklet_id="memory", env={}),
        lambda msg: None)

    assert not outcome.get("failed"), outcome
    assert [c.commit for c in changes_of(_note_record(memory, TENT))] == [marge, lisa]
    assert "memory/0014" in memory.trailers("Migration")


# ── Diary cards ──────────────────────────────────────────────────────────────


def _card(n: int, title: str, tags: list[str]) -> Card:
    return diary_card_of(f"b4890000{n:02}", sender="homer", at=1_790_000_000_000 + n,
                         event_ids=[f"$e{n}"], body=f"Entry {n}.", on=date(2026, 12, n),
                         kind="text", title=title, tags=tags, card_id=f"diary-b4890000{n:02}")


UNTOUCHED, EDITED, KEPT = _card(1, "A walk", ["camping"]), _card(2, "A swim", ["camping"]), \
    _card(3, "A hike", ["camping"])
PATH = {c.entry_id: card_path(c, bucket="family") for c in (UNTOUCHED, EDITED, KEPT)}


def _path(card: Card) -> str:
    return PATH[card.entry_id]


def _signed_vault() -> dict[str, str]:
    files = dict(HOUSEHOLD_FILES)
    for card in (UNTOUCHED, EDITED, KEPT):
        files[_path(card)] = signed(render(card))
        files[sidecar_path(_path(card))] = render_sidecar(card)
    files[sidecar_path(_path(KEPT))] = json.dumps(
        {**json.loads(render_sidecar(KEPT)),
         "changes": [{"by": "lisa", "at": "2026-12-01T10:00:00Z", "via": "page",
                      "ops": [{"op": "set", "field": "title", "value": "A hike"}]}]}, indent=2) + "\n"
    return files


@pytest.fixture
def memory(tmp_path) -> Iterator[RunningMemory]:
    """The memory after the older release wrote three signed cards and Marge changed one."""
    with running_memory(tmp_path / "data", _signed_vault(), seeded_by="memory-bot",
                        seeded_as="diary: 3 cards") as running:
        text = running.page(_path(EDITED))
        running.edited_in_forgejo({_path(EDITED): text.replace("# A swim", "# A swim in the lake")
                                   .replace("title: A swim", "title: A swim in the lake")},
                                  by="marge", at=MARGE_AT)
        yield running


def _diary_record(memory: RunningMemory, card: Card) -> dict:
    return json.loads(memory.page(sidecar_path(_path(card))))


def test_a_card_a_person_changed_holds_one_change_with_its_fields_and_no_digest(memory):
    """Given Marge changed a signed card's title in Forgejo.
    When the migration runs.
    Then the card's record holds one change of hers with the card's fields.
    And the card has no digest line."""
    record_changes(memory.api, memory.vault, trailer=TRAILER)

    [change] = changes_of(_diary_record(memory, EDITED))
    assert (change.by, change.via) == ("marge", "migration")
    assert {"op": "set", "field": "title", "value": "A swim in the lake"} in change.ops
    assert "digest:" not in memory.page(_path(EDITED))
    assert "A swim in the lake" in memory.page(_path(EDITED))


def test_a_card_nobody_changed_loses_the_digest_and_gets_no_change(memory):
    """Given a signed card nobody changed.
    When the migration runs.
    Then it has no digest line and its record has no change."""
    record_changes(memory.api, memory.vault, trailer=TRAILER)

    assert "digest:" not in memory.page(_path(UNTOUCHED))
    assert "changes" not in _diary_record(memory, UNTOUCHED)


def test_a_digest_of_digits_with_a_leading_zero_is_compared_as_written(tmp_path):
    """Given a signed card nobody changed, whose digest is all digits and starts with 0.
    When the migration runs.
    Then the card gets no change, only its digest line goes."""
    # The title makes the digest 0124090575012644, which a parser reads as a number.
    text = render(UNTOUCHED).replace("A walk", "A walk 2656", 1)
    files = {**HOUSEHOLD_FILES, _path(UNTOUCHED): signed(text),
             sidecar_path(_path(UNTOUCHED)): render_sidecar(UNTOUCHED)}
    assert "digest: 0124090575012644\n" in files[_path(UNTOUCHED)]

    with running_memory(tmp_path / "data", files, seeded_by="memory-bot", seeded_as="diary: 1 card") as running:
        record_changes(running.api, running.vault, trailer=TRAILER)

        assert "digest:" not in running.page(_path(UNTOUCHED))
        assert "changes" not in _diary_record(running, UNTOUCHED)


def test_a_card_whose_record_holds_changes_keeps_them_and_loses_the_digest(memory):
    """Given a card whose record already holds Lisa's change.
    When the migration runs.
    Then the record is as it was and the digest line is gone."""
    record = _diary_record(memory, KEPT)

    record_changes(memory.api, memory.vault, trailer=TRAILER)

    assert _diary_record(memory, KEPT) == record
    assert "digest:" not in memory.page(_path(KEPT))


def test_a_second_run_changes_no_diary_card_and_commits_nothing(memory):
    """Given the migration ran.
    When it runs again.
    Then it changes no file and makes no commit."""
    record_changes(memory.api, memory.vault, trailer=TRAILER)
    memory.wait_until_pushed()
    head = git(memory.vault, "rev-parse", "HEAD")
    record = _diary_record(memory, EDITED)

    found, sha = record_changes(memory.api, memory.vault, trailer=TRAILER)

    assert (sha, found.links.changes, found.report) == (None, {}, [])
    assert git(memory.vault, "rev-parse", "HEAD") == head
    assert _diary_record(memory, EDITED) == record



def test_the_update_takes_the_digest_off_as_migration_0014(memory, tmp_path):
    """Given the migrations run as `stack up memory` runs them.
    When the update reaches 0014.
    Then it commits the diary cards without their digest, with its trailer."""
    migrations = Migrations("memory", MEMORY_STACKLET, tmp_path / "data" / "memory")

    outcome = migrations.run(
        lambda m: MigrationContext(m, stack=memory.stack, stacklet_id="memory", env={}),
        lambda msg: None)

    assert not outcome.get("failed"), outcome
    assert "digest:" not in memory.page(_path(EDITED))
    assert "memory/0014" in memory.trailers("Migration")
