"""Move the changes people made to notes and diary cards into their records: the pass of migration memory/0014.

    found, sha = record_changes(memory, vault, trailer="Migration: memory/0014")
    found.report   # ["family/notes/2026/12/tent-3f2a1b.md: 2 change(s) from the history: ...",
                   #  "family/diary/entries/2026/10/2026-10-01-ab12.md: kept as 1 change by marge"]
    found.left     # a card whose history or record cannot be read, for the admin

A card's record now holds its changes (ADR-026). Before, two other places
held them, one for each kind:

| Kind | Where the changes were | What the pass appends to the record |
|---|---|---|
| note | its hand edits in git history | one change for each commit by hand, with its sha |
| note | its replies, which no change named | one change with no operations that names them |
| diary | a card that no longer matched its `digest:` line | one change with the card's current fields |

Every change has `via: migration`. The pass also takes the `digest:` line
off every diary card. A diary card with no digest line is a person's when
its history holds a change by hand.

A reply from before the update corrected the note, but no change names it.
A later correction would read it again for fields and bring back what a
person removed since. The change with no operations marks it as read.

A second run changes nothing. A commit or a reply the record names is
skipped, no diary card has a digest line, and a changed diary card holds
its change. The pass only adds to records and removes digest lines. A note
with nothing to record, a bookmark and a document stay byte for byte.

It makes one commit by the memory bot through the curator. Each file is
written on the version the pass read. An edit made meanwhile makes the
curator refuse the commit and write nothing.

It lives beside the memory's lib, as `place_tags` does. A module in
`migrations/` runs on the host (ADR-019).
"""

from dataclasses import dataclass, field
from pathlib import Path

from stack.cards.history import Version, hand_field_ops
from stack.cards.record import (Change, change_between, changes_of, op_record, record_text, replies_read,
                                with_change)
from stack.cards.sources import NOTE as SAID_IN_A_NOTE, REPLY, read_sidecar, sidecar_path
from stack.digest import DIGEST, digest_of
from stack.memory import MemoryAPI, Refused

from .bot.diary.card import DIARY_TYPE, fields_of
from .bot.diary.card import parse as parse_card
from .lib import CardLinks, _markdown_files, _parse_frontmatter, _read_with_version, commit_found
from .note_card import card_sources

__all__ = ["RecordedChanges", "changes_for", "record_changes"]

NOTE = "note"
_CLOSING = "\n---\n"


@dataclass
class RecordedChanges:
    """What the pass found: the new files, one line for each card it changes, and what it left.

    `links.changes` maps a file's path to its new text, `links.versions`
    holds the version each was read at. `left` names a card the pass could
    not read, for the admin.
    """

    links: CardLinks = field(default_factory=CardLinks)
    report: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)


def changes_for(memory: MemoryAPI, vault: Path) -> RecordedChanges:
    """The files of `vault`'s notes and diary cards with their changes recorded and the digest lines gone.

    A card the pass has nothing to do for is not in the result.
    """
    found = RecordedChanges()
    for path, text in sorted(_markdown_files(vault).items()):
        fields = _parse_frontmatter(text, path)
        if fields.get("type") == NOTE:
            _note(memory, vault, path, text, fields, found)
        elif fields.get("type") == DIARY_TYPE:
            _diary(memory, vault, path, text, fields, found)
    return found


def record_changes(memory: MemoryAPI, vault: Path, *, trailer: str = "") -> tuple[RecordedChanges, str | None]:
    """Record the changes of every note and diary card (`changes_for`).

    One commit by the memory bot. Returns what the pass found and the
    commit's sha, None when nothing changed.
    """
    found = changes_for(memory, vault)
    title = f"record the changes of {len(found.report)} card(s)"
    return found, commit_found(memory, vault, found.links, title=title, trailer=trailer)


# ── Notes: hand edits and replies ─────────────────────────────────────────────

def _note(memory: MemoryAPI, vault: Path, path: str, text: str, fields: dict, found: RecordedChanges) -> None:
    """Append a note's hand edits and its unread replies to its record, in `found`."""
    card_id = str(fields.get("card_id") or "")
    side_path = sidecar_path(path)
    if not card_id:
        found.left.append(f"{path}: the note has no card_id")
        return
    if not (vault / side_path).is_file():
        found.left.append(f"{path}: the note has no sidecar, its hand edits stay in its history")
        return
    try:
        versions = [Version.from_json(v) for v in memory.versions(card_id).versions]
    except Refused:
        found.left.append(f"{path}: the curator gives no history of the card")
        return
    side_text, version = _read_with_version(vault, side_path)
    record = read_sidecar(side_text)
    new = _hand_edits(versions, record)
    replies = _replies_change(text, record)
    if not new and not replies:
        return
    for change in (*new, *([replies] if replies else [])):
        record = with_change(record, change)
    found.links.changes[side_path] = record_text(record)
    found.links.versions[side_path] = version
    found.report.append(_note_line(path, new, replies))


def _hand_edits(versions: list[Version], record: dict) -> list[Change]:
    """The hand edits in `versions` that no change of `record` names yet, one change for each commit."""
    known = {c.commit for c in changes_of(record) if c.commit}
    changes: list[Change] = []
    for op in hand_field_ops(versions, read_sources=card_sources):
        sha = _commit_of(versions, op.person, op.at)
        if not sha or sha in known:
            continue
        if changes and (changes[-1].by, changes[-1].at) == (op.person, op.at):
            last = changes.pop()
            changes.append(Change(by=last.by, at=last.at, via=last.via, commit=last.commit,
                                  ops=(*last.ops, op_record(op))))
        else:
            changes.append(Change(by=op.person, at=op.at, via="migration", commit=sha,
                                  ops=(op_record(op),)))
    return changes


def _replies_change(text: str, record: dict) -> Change | None:
    """One change with no operations that names the replies no change of `record` names yet.

    None when there is no such reply. The change is by the last reply's
    writer, at its time.
    """
    read = replies_read(changes_of(record))
    said = sorted((s for s in card_sources(text, record)
                   if s.role in (REPLY, SAID_IN_A_NOTE) and s.words and s.id not in read),
                  key=lambda s: s.time)
    if not said:
        return None
    return Change(by=said[-1].person, at=said[-1].time, via="migration",
                  source=" ".join(s.id for s in said))


def _note_line(path: str, new: list[Change], replies: Change | None) -> str:
    """The pass's line for one note: its hand edits by commit, and the replies it marks as read."""
    parts = []
    if new:
        parts.append(f"{len(new)} change(s) from the history: "
                     + ", ".join(f"{c.by} {c.at} ({c.commit[:8]})" for c in new))
    if replies:
        parts.append(f"{len(replies.source.split())} reply(ies) marked as read")
    return f"{path}: " + "; ".join(parts)


def _commit_of(versions: list[Version], person: str, at: str) -> str:
    """The commit a person's hand edit made at `at`: `hand_field_ops` stamps each edit with its commit's author and time."""
    return next((v.sha for v in versions if v.by_hand and v.author == person and v.at == at), "")


# ── Diary cards: a person's change and the digest line ───────────────────────

def _diary(memory: MemoryAPI, vault: Path, path: str, text: str, fields: dict, found: RecordedChanges) -> None:
    """Record the change a person made to a diary card and take its digest line off, in `found`."""
    has_digest = DIGEST in fields
    side_path = sidecar_path(path)
    if not (vault / side_path).is_file():
        if has_digest:
            found.left.append(f"{path}: the card has no sidecar, so its digest line stays")
        return
    side_text, side_version = _read_with_version(vault, side_path)
    record = read_sidecar(side_text)
    if not has_digest and changes_of(record):
        return
    change = None
    if not changes_of(record):
        change_or_left = _diary_change(memory, path, text, side_text, fields)
        if isinstance(change_or_left, str):
            found.left.append(change_or_left)
            return
        change = change_or_left
    if not has_digest and change is None:
        return
    if has_digest:
        _, card_version = _read_with_version(vault, path)
        found.links.changes[path] = _without_digest(text)
        found.links.versions[path] = card_version
    if change is not None:
        found.links.changes[side_path] = record_text(with_change(record, change))
        found.links.versions[side_path] = side_version
        found.report.append(f"{path}: kept as 1 change by {change.by}")
    else:
        found.report.append(f"{path}: digest line removed")


def _diary_change(memory: MemoryAPI, path: str, text: str, side_text: str, fields: dict) -> "Change | None | str":
    """The change that holds the card's fields when a person changed it, else None.

    A line for `left` when the history cannot be read. The digest line is
    the proof while it is there. Without one, the history says whether
    anyone changed the card by hand.
    """
    try:
        versions = [Version.from_json(v)
                    for v in memory.versions(str(fields.get("card_id") or "")).versions]
    except Refused:
        return f"{path}: the curator gives no history of the card"
    stored = _stored_digest(text)
    if not (stored != digest_of(text) if stored else any(v.by_hand for v in versions)):
        return None
    by, at = _author_of(versions, fields)
    return change_between({}, fields_of(parse_card(text, side_text)), by=by, at=at, via="migration")


def _author_of(versions: list[Version], fields: dict) -> tuple[str, str]:
    """Who changed the card last and when: the newest version by hand, else the newest version.

    A card with no history is the family's, dated by its day.
    """
    ordered = sorted(versions, key=lambda v: v.at)
    latest = next((v for v in reversed(ordered) if v.by_hand), ordered[-1] if ordered else None)
    if latest is None:
        return "family", str(fields.get("date") or "")
    return latest.author, latest.at


def _stored_digest(text: str) -> str:
    """The digest line's value as written in the file, "" without one.

    Read from the raw line, because the frontmatter parser turns a digest
    of digits only into a number and drops its leading zero.
    """
    head = text.partition(_CLOSING)[0]
    return next((line.partition(": ")[2].strip() for line in head.split("\n")
                 if line.startswith(f"{DIGEST}: ")), "")


def _without_digest(text: str) -> str:
    """`text` without its digest line, every other byte as it was."""
    head, sep, rest = text.partition(_CLOSING)
    kept = [line for line in head.split("\n") if not line.startswith(f"{DIGEST}: ")]
    return "\n".join(kept) + sep + rest
