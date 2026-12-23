"""A person's field edits as operations, and the schema check that says whether one still fits.

A change to a card's fields is a list of operations (`FieldOp`):

- a list field changes item by item, `add` and `remove`, because then the
  model's other suggestions still come in: Marge took `camping` off, the model
  suggests `camping` and `tent`, the card gets `tent`;
- any other field is `set` or `unset`.

`ops_between` turns two versions of a card's fields into operations.
`apply_to_fields` applies operations to fields in order. It leaves out and
names an operation that no longer fits the card's schema, such as a person
a later change removed. `op_problem` says why one does not fit.
`with_fields` writes changed fields into a card's text.

    ops = ops_between({"tags": ["camping"]}, {"tags": ["tent"]}, person="marge", at="…")
    # [FieldOp('marge', '…', 'add', 'tags', 'tent'), FieldOp('marge', '…', 'remove', 'tags', 'camping')]

The one place that replays a card's recorded changes at a rebuild is
`stack.cards.record.apply` (ADR-027). It calls `apply_to_fields`.

The check reads the card schemas with the standard library, because the
host CLI has no JSON Schema library. It checks that the type has the field,
and these keys of it: `readOnly`, `required`, `type`, `minLength` and
`pattern`. It also checks the values the instance decides: people, topics
and tags. The card write endpoint checks a person's edit with the full validator before the commit.
This check says whether the edit still fits the card the rebuild made.

The schemas are the memory's (`stacklets/memory/schemas/cards/`,
`card_fields.SCHEMA_DIR`). The caller names their folder in `FieldValues`.
It holds `base.json`, which every card type extends, and one `<type>.json`
per type.
"""


import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..frontmatter import with_field
from ..ontology import Ontology
from ..tags import is_tag
from .links import with_about_from_fields

# The fields that name the card and never change (`readOnly` in the
# schema), and the ones that say where it came from, which live in the
# sidecar of a note (ADR-018 §3). Neither is a person's edit.
_IDENTITY = frozenset({"type", "card_id"})
_HEADING = "# "
# The schema every card type extends, `<schemas>/base.json`.
_BASE = "base"


@dataclass(frozen=True)
class FieldOp:
    """One change of one field by `person` at `at`: `add` or `remove` an
    item of a list, `set` or `unset` a value."""

    person: str
    at: str
    op: str
    field: str
    value: object = None

    def shown(self) -> str:
        """`marge: add tags=tent`."""
        value = "" if self.op == "unset" else f"={self.value}"
        return f"{self.person}: {self.op} {self.field}{value}"


@dataclass(frozen=True)
class FieldValues:
    """What decides what a field may hold: the folder of the card schemas,
    and the instance's people and ontology."""

    schemas: Path
    person_ids: frozenset[str] = frozenset()
    ontology: Ontology = field(default_factory=Ontology)


# ── Reading the operations ────────────────────────────────────────────


def ops_between(before: Mapping[str, object], after: Mapping[str, object], *,
                person: str, at: str, skip: frozenset[str] = frozenset()) -> list[FieldOp]:
    """The operations that take the fields `before` to `after`, in field order.

    `skip` names fields that are not a person's to edit (where the card
    came from); the card's identity is never an operation.
    """
    ops: list[FieldOp] = []
    for name in [*after, *(k for k in before if k not in after)]:
        if name in _IDENTITY or name in skip:
            continue
        old, new = before.get(name), after.get(name)
        if old == new:
            continue
        if isinstance(old, list) or isinstance(new, list):
            old_items, new_items = _items(old), _items(new)
            ops += [FieldOp(person, at, "add", name, v) for v in new_items if v not in old_items]
            ops += [FieldOp(person, at, "remove", name, v) for v in old_items if v not in new_items]
        elif name not in after:
            ops.append(FieldOp(person, at, "unset", name))
        else:
            ops.append(FieldOp(person, at, "set", name, new))
    return ops


def _items(value: object) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


# ── Applying them ─────────────────────────────────────────────────────


def with_fields(text: str, before: Mapping[str, object], after: Mapping[str, object], *,
                path: str, bucket: str) -> str:
    """`text`, whose frontmatter holds `before`, with the fields `after` written into it.

    Each changed field is written where it is (`with_field`), the title
    heading follows a changed title, and the meta block's people links
    follow `persons`. Equal fields leave the text as it is.
    """
    if before == after:
        return text
    for name in [k for k in before if k not in after]:
        text = with_field(text, name, "")
    for name, value in after.items():
        if before.get(name) != value:
            text = with_field(text, name, value)
    old_title, new_title = str(before.get("title") or ""), str(after.get("title") or "")
    if new_title and new_title != old_title:
        text = text.replace(f"\n{_HEADING}{old_title}\n", f"\n{_HEADING}{new_title}\n", 1)
    return with_about_from_fields(text, path, bucket=bucket)


def apply_to_fields(fields: dict, ops: Sequence[FieldOp], *, values: FieldValues) -> list[str]:
    """Apply `ops` in order to `fields` in place. Return the ones left out, with why.

    `stack.cards.record.apply` replays a record with it.
    """
    left_out = []
    for op in ops:
        why = op_problem(op, str(fields.get("type") or ""), fields, values)
        if why:
            left_out.append(f"{op.shown()}: {why}")
        else:
            _apply(fields, op)
    return left_out


def _apply(fields: dict, op: FieldOp) -> None:
    if op.op == "add":
        items = _items(fields.get(op.field))
        fields[op.field] = items if op.value in items else [*items, op.value]
    elif op.op == "remove":
        items = [v for v in _items(fields.get(op.field)) if v != op.value]
        if items:
            fields[op.field] = items
        else:
            fields.pop(op.field, None)
    elif op.op == "set":
        fields[op.field] = op.value
    else:
        fields.pop(op.field, None)


# ── Whether an operation fits ─────────────────────────────────────────


def op_problem(op: FieldOp, card_type: str, fields: Mapping[str, object],
               values: FieldValues) -> str:
    """Why `op` does not fit a card of `card_type` holding `fields`; "" when it does."""
    spec = _properties(values.schemas, card_type).get(op.field)
    if spec is None:
        return f"a {card_type or 'card'} has no field `{op.field}`"
    if spec.get("readOnly"):
        return f"`{op.field}` is read-only"
    if op.op == "unset":
        needed = op.field in _required(values.schemas, card_type)
        return f"a {card_type} needs `{op.field}`" if needed else ""
    if op.op in ("add", "remove"):
        if spec.get("type") != "array":
            return f"`{op.field}` is no list"
        if op.op == "remove":
            return ""
        return _value_problem(spec.get("items") or {}, op.value, values)
    return _value_problem(spec, op.value, values)


def _value_problem(spec: Mapping[str, object], value: object, values: FieldValues) -> str:
    ref = str(spec.get("$ref") or "")
    if ref.endswith("/person_id"):
        return "" if value in values.person_ids else f"{value} is no declared person"
    if ref.endswith("/topic_id"):
        return "" if value in values.ontology.topic_ids else f"{value} is no topic"
    if ref.endswith("/tag"):
        return "" if isinstance(value, str) and is_tag(value, values.ontology) \
            else f"{value} is no topic and no keyword"
    for check in _CHECKS:
        if why := check(spec, value):
            return why
    if spec.get("type") == "array" and isinstance(value, list):
        item = spec.get("items")
        return next((w for v in value if (w := _value_problem(item, v, values))), "") \
            if isinstance(item, Mapping) else ""
    return ""


def _type_problem(spec: Mapping[str, object], value: object) -> str:
    expected = {"string": str, "array": list, "integer": int, "boolean": bool, "object": dict}
    kind = expected.get(str(spec.get("type") or ""))
    return f"{value!r} is no {spec['type']}" if kind and not isinstance(value, kind) else ""


def _length_problem(spec: Mapping[str, object], value: object) -> str:
    least = spec.get("minLength")
    return f"{value!r} is too short" if isinstance(least, int) and isinstance(value, str) \
        and len(value) < least else ""


def _pattern_problem(spec: Mapping[str, object], value: object) -> str:
    pattern = spec.get("pattern")
    return f"{value!r} is not written as {pattern}" if isinstance(pattern, str) \
        and isinstance(value, str) and not re.search(pattern, value) else ""


def _enum_problem(spec: Mapping[str, object], value: object) -> str:
    allowed = spec.get("enum") or ([spec["const"]] if "const" in spec else None)
    return f"{value!r} is not one of {allowed}" if isinstance(allowed, list) \
        and value not in allowed else ""


_CHECKS: tuple[Callable[[Mapping[str, object], object], str], ...] = (
    _type_problem, _length_problem, _pattern_problem, _enum_problem)


@lru_cache(maxsize=None)
def _schema(folder: Path, name: str) -> dict:
    file = Path(folder) / f"{name}.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


def _properties(folder: Path, card_type: str) -> dict[str, dict]:
    """The fields a card of `card_type` may hold, with their schema; {} for no such type."""
    if card_type == _BASE or not _schema(folder, card_type):
        return {}
    return {**_schema(folder, _BASE).get("properties", {}),
            **_schema(folder, card_type).get("properties", {})}


def _required(folder: Path, card_type: str) -> set[str]:
    return {*_schema(folder, _BASE).get("required", []),
            *_schema(folder, card_type).get("required", [])}
