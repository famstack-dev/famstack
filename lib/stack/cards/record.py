"""A card's record: the changes people made to it, and the one place that applies them.

A card is a projection of its record, the sidecar `<stem>.json` beside it
(ADR-018). The record holds the sources of the card and the changes people
made (ADR-026). A change is one person's correction at one time.
It names who, when and how (`page`, `chat`, `command`, `migration`).
A chat correction also holds the words said.
The field operations name values, never positions.

A rebuild writes the card from its sources.
It then replays the changes in order, and the latest wins.

    record = with_change(record, Change(by="lisa", at="2026-12-20T11:02:00+01:00", via="page",
                                        ops=({"op": "remove", "field": "tags", "value": "paint"},)))
    fields, left_out = apply(card_fields, changes_of(record), values=values)

Only this module applies changes. A change that no longer fits the card
stays in the record and is named in `left_out`. The operations and their
schema check are in `stack.cards.fields`. This module adds the record's
format and its serializer (`record_text`). Pure, no I/O.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .fields import FieldOp, FieldValues, apply_to_fields, ops_between

# The fields that say where a record came from and how it was made. They
# live in the sidecar, not in the frontmatter people read (ADR-018 §3).
MACHINE_FIELDS = frozenset({
    "capture_id", "paperless_id", "paperless_url", "entry_id", "event_ids", "timestamp",
    "model", "resource", "media", "digest", "filed_by", "duration_ms", "mode",
    "date_basis", "processing", "source",
})
# Whether each record type (ADR-017 §9) keeps a person's changes yet. One that
# does not refuses an edit, because its next rebuild would lose the change.
KEEPS_CHANGES = {"note": True, "diary": True, "bookmark": False, "document": False, "email": False}


@dataclass(frozen=True)
class Change:
    """One person's correction of one card.

    `by` is the person, `at` the time (ISO 8601 with offset) and `via` the
    surface. Each of `ops` is `{"op": "add"|"remove"|"set"|"unset",
    "field": …, "value": …}`.

    `said` holds the words of a chat correction. `source` holds the ids of
    the replies that carried them, space-separated. `commit` holds the commit a migration
    took the change from. Each is empty when it does not apply.
    """

    by: str
    at: str
    via: str
    ops: tuple[dict, ...] = ()
    said: str = ""
    source: str = ""
    commit: str = ""

    def record(self) -> dict:
        """The change as the sidecar holds it, without its empty optional keys."""
        entry: dict[str, object] = {"by": self.by, "at": self.at, "via": self.via}
        for key in ("said", "source", "commit"):
            if value := getattr(self, key):
                entry[key] = value
        entry["ops"] = [dict(op) for op in self.ops]
        return entry

    def field_ops(self) -> list[FieldOp]:
        """The operations as `stack.cards.fields` applies them, by this person at this time."""
        return [FieldOp(self.by, self.at, op["op"], op["field"], op.get("value")) for op in self.ops]


# ── Reading and writing the record ───────────────────────────────────


def changes_of(record: Mapping) -> list[Change]:
    """The changes of a record in the order they were made. A record without changes gives []."""
    return [Change(by=str(c.get("by") or ""), at=str(c.get("at") or ""), via=str(c.get("via") or ""),
                   ops=tuple(dict(op) for op in c.get("ops") or ()),
                   said=str(c.get("said") or ""), source=str(c.get("source") or ""),
                   commit=str(c.get("commit") or ""))
            for c in record.get("changes") or () if isinstance(c, Mapping)]


def with_change(record: Mapping, change: Change) -> dict:
    """A copy of `record` with `change` after the ones it holds."""
    return {**record, "changes": [*(record.get("changes") or ()), change.record()]}


def change_between(before: Mapping[str, object], after: Mapping[str, object], *, by: str, at: str,
                   via: str, said: str = "", source: str = "") -> Change | None:
    """The one change that takes the fields `before` to `after`, or None when there is nothing to keep.

    `before` is the card as it was read, `after` the card as the person
    or the model left it. Both come before the record is replayed, because
    against the final card a correction that a recorded change already
    covers would record nothing. Where a card came from is not a person's
    to change (`MACHINE_FIELDS`).

    A change that names a reply in `source` is kept also with no
    operations: its id marks the reply as read (`replies_read`), so a
    later correction never reads it again. A change with no operations
    and no reply is None. A change with no operations replays as nothing.
    """
    ops = ops_between(before, after, person=by, at=at, skip=MACHINE_FIELDS)
    if not ops and not source:
        return None
    return Change(by=by, at=at, via=via, said=said, source=source,
                  ops=tuple(op_record(op) for op in ops))


def replies_read(changes: Sequence[Change]) -> frozenset[str]:
    """The ids of the replies the record holds a change for. These are read and never read again."""
    return frozenset(i for change in changes for i in change.source.split())


def op_record(op: FieldOp) -> dict:
    """The operation as a change holds it: `unset` has no value."""
    return {"op": op.op, "field": op.field} if op.op == "unset" \
        else {"op": op.op, "field": op.field, "value": op.value}


def record_text(record: Mapping) -> str:
    """A record as the sidecar file holds it: two-space JSON, one trailing newline."""
    return json.dumps(record, ensure_ascii=False, indent=2) + "\n"


# ── Replaying it ─────────────────────────────────────────────────────


def apply(fields: Mapping[str, object], changes: Sequence[Change], *,
          values: FieldValues) -> tuple[dict, list[str]]:
    """A copy of `fields` with every change applied in order, and what no longer fits.

    The second part names each left-out operation with why, such as a
    person who left the family. The change stays in the record. Each
    writer then writes the fields: a note into its text
    (`stack.cards.fields.with_fields`), a diary entry into its card.

        apply({"type": "note", "tags": ["paint"]}, changes, values=values)
        # ({'type': 'note', 'tags': ['paint', 'tent']}, [])
    """
    applied = dict(fields)
    left_out = apply_to_fields(applied, [op for change in changes for op in change.field_ops()],
                               values=values)
    return applied, left_out
