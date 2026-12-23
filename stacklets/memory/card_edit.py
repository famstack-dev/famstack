"""A change to one card, the one way every surface changes a card (ADR-015, ADR-017 §9).

The memory stacklet owns the memory repo. It therefore decides every
change to a card in it. The card browser, `stack memory card edit` and
the agent (through that command) are clients. None of them validates or
commits.

    GET   /cards/<card id>    the card: {"card_id", "path", "fields", "body", "rendered"}
                              with its version as the ETag; the file itself
                              when asked for `text/markdown`
    PATCH /cards/<card id>    `application/merge-patch+json` (RFC 7396) on
                              {"fields": ...}; a list is sent whole. `"via":
                              "page"` names the page as the surface
    POST  /cards/<card id>/items
                              one change to one item of a list: {"op": "tick",
                              "untick" or "rename", "index", "text", "to"} or
                              {"op": "add", "text", "section"}; see
                              `list_edit.py`

A change names the version it was made on (`If-Match`, the ETag). It
names the person it is by (`Famstack-Actor`, a declared person with an
account). It carries the write token (`Authorization: Bearer ...`).

The change is applied to the file as the memory's clone holds it now. Each field it names is checked
against the type's schema (`card_schema.py`). The change is applied by
`stack.cards.record.apply` and written into the card by
`stack.cards.fields.with_fields`, which also writes the title heading and
the meta block's links. It is committed as the person
through the card store (`memory.cards`), which pushes it to Forgejo:

    edit: Bart Simpson

    description: Rides a skateboard.

The body names each changed field with its new value. A card with a
sidecar also gets the change in its record (ADR-027). The record is in
the same commit. A rebuild of the card therefore applies the change again. A
change that changes nothing makes no commit. The body's `via` says whether
a page or a command sends it (`page`, else `command`).

A bookmark, a document and an email have no record to keep a change in.
A rebuild writes them again from their sources. A change to one is
refused with `409`.

**A person changes fields, nothing else.** Only the reprocess writes a
whole card. It uses the card store (`stack memory reprocess --apply`).
It never writes through this endpoint.

**The version is the file's git blob id.** The card store writes against
it and refuses a write over a newer file with it. The ETag a client holds
is therefore what the commit is made against. There is no second notion
of a version to keep in step.

Answers:

- `200`: the card and its new ETag.
- `401`: no write token.
- `404`: no such card.
- `405`: a method other than GET and PATCH, or POST to `/items`.
- `409`: the card has no record to keep the change in.
- `503`: no clone of the memory yet, or no Matrix server name to make a
  person's commit address from.
- `412`: the card changed since. Nothing is written.
- `415`: the body is not the media type the method takes.
- `422`: an `application/problem+json` (RFC 9457) with one entry per
  field and what it may hold, or the card store's refusal.
- `428`: no `If-Match`.
- `500`: git failed in the clone, with what it said.

Runs in the curator's container: it imports `card_schema`, which needs
`jsonschema`. The host CLI never imports it.
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from stack.card_render import render, split_body
from stack.cards.fields import FieldValues, with_fields
from stack.cards.record import KEEPS_CHANGES, apply, change_between, record_text, with_change
from stack.cards.sources import now, read_sidecar, sidecar_path
from stack.filing.vocabulary import Vocabulary
from stack.frontmatter import parse
from stack.people import load_people

from .card_fields import SCHEMA_DIR
from .card_schema import CardSchemas, VaultValues
from .cards import CardChanged, CardInvalid, CardStore, CloneMissing, Put, Refused, StoreError
from .lib import SEED_ONTOLOGY_PATH
from .list_edit import ItemsRefused, change_items

MERGE_PATCH = "application/merge-patch+json"
MARKDOWN = "text/markdown"
PROBLEM = "application/problem+json"
ACTOR = "famstack-actor"
# A card without a record cannot keep a change (`stack.cards.record.KEEPS_CHANGES`).
CANNOT_BE_EDITED = "This card cannot be edited yet."

Reply = tuple[int, dict[str, str], bytes]
ITEMS = "/items"
# What a record notes as the surface of a change. The page names itself.
# Any other caller is a command.
SURFACES = ("page", "command")


@dataclass
class CardEditor:
    """Answers the two routes above for the memory repo.

        editor = CardEditor(store=vault.store, token=token)
        status, headers, body = editor.answer("PATCH", "person-bart", headers, body)

    `store` is the curator's card store: its clone says where a card's
    file is, who the people are and which topics there are, and a change
    is committed through it.
    """

    store: CardStore
    token: str
    shared_bucket: str = "family"
    language: str = "en"
    on_write: Callable[[], None] | None = None
    schemas: CardSchemas = field(default_factory=CardSchemas.load)

    def answer(self, method: str, card_id: str, headers: Mapping[str, str], body: bytes) -> Reply:
        """(status, headers, body) for `method` on the card `card_id`.

        `headers` are looked up by lower-case name."""
        try:
            return self._answer(method, card_id, headers, body)
        except CloneMissing as e:
            return _error(503, str(e))

    def _answer(self, method: str, card_id: str, headers: Mapping[str, str], body: bytes) -> Reply:
        if method == "GET":
            return self._get(card_id, markdown=MARKDOWN in headers.get("accept", ""))
        items = method == "POST" and card_id.endswith(ITEMS)
        if method != "PATCH" and not items:
            return _error(405, "a card is read with GET, changed with PATCH, its items with POST /items",
                          {"Allow": "GET, PATCH"})
        if not self._authorised(headers.get("authorization", "")):
            return _error(401, "a change to a card needs the write token", {"WWW-Authenticate": "Bearer"})
        if not items and _media_type(headers.get("content-type", "")) != MERGE_PATCH:
            return _error(415, f"PATCH takes {MERGE_PATCH}", {"Accept-Patch": MERGE_PATCH})
        if_match = _etag_value(headers.get("if-match", ""))
        if not if_match:
            return _error(428, "a change names the version it was made on: send If-Match with the ETag")
        if items:
            return self._items(card_id.removesuffix(ITEMS), headers, if_match, body)
        return self._change(card_id, headers, if_match, body)

    # ── Reading ───────────────────────────────────────────────────────────

    def _get(self, card_id: str, *, markdown: bool) -> Reply:
        found = self._file(card_id)
        if found is None:
            return _error(404, f"no card {card_id!r}")
        path, text, sha = found
        if markdown:
            return 200, {"Content-Type": f"{MARKDOWN}; charset=utf-8", "ETag": _etag(sha)}, text.encode()
        return self._card_reply(path, text, sha)

    def _file(self, card_id: str) -> tuple[str, str, str] | None:
        """(path, text, version) of the card's file as the clone's last
        commit has it, or None."""
        card = self.store.card(card_id)
        return (card.path, card.text, card.version) if card else None

    def _card_reply(self, path: str, text: str, sha: str) -> Reply:
        fields = parse(text)
        people = load_people(self.store.repo, self.shared_bucket) or []
        rendered = render(fields, split_body(text), names={p.id: p.first_name for p in people},
                          language=self.language).markdown
        card = {"card_id": str(fields.get("card_id") or ""), "path": path, "fields": fields,
                "body": split_body(text), "rendered": rendered}
        return 200, {"Content-Type": "application/json; charset=utf-8", "ETag": _etag(sha)}, \
            json.dumps(card, ensure_ascii=False).encode()

    # ── Changing the items of a list ──────────────────────────────────────

    def _items(self, card_id: str, headers: Mapping[str, str], if_match: str, body: bytes) -> Reply:
        """One tap on a list: tick, untick, rename or add an item (`list_edit.py`).

        `if_match` is the version the page read. An item keeps its place
        on a newer version only when it still reads the same, else the
        answer is 412. `_answer` checked the token."""
        actor = headers.get(ACTOR, "").strip()
        if refused := _actor_refused(actor, load_people(self.store.repo, self.shared_bucket) or []):
            return refused
        try:
            change = json.loads(body or b"null")
        except ValueError:
            change = None
        if not isinstance(change, dict):
            return _error(422, "a change of an item is a JSON object: op, index, text, to, section")
        try:
            path, text, version, written = change_items(self.store, card_id, actor, change, if_match)
        except ItemsRefused as e:
            return _refused(e)
        if self.on_write is not None and written:
            self.on_write()
        return self._card_reply(path, text, version)

    # ── Changing ──────────────────────────────────────────────────────────

    def _change(self, card_id: str, headers: Mapping[str, str], if_match: str, body: bytes) -> Reply:
        found = self._file(card_id)
        if found is None:
            return _error(404, f"no card {card_id!r}")
        path, text, sha = found
        if if_match != sha:
            return _error(412, "the card changed since that version; read it again", {"ETag": _etag(sha)})
        actor = headers.get(ACTOR, "").strip()
        people = load_people(self.store.repo, self.shared_bucket) or []
        if refused := _actor_refused(actor, people):
            return refused
        before = parse(text)
        patch = _patch_of(body)
        if isinstance(patch, list):
            return _problem(patch)
        via, patch = str(patch.get("via") or ""), patch.get("fields", {})
        after = merge_patch(before, patch)
        assert isinstance(after, dict)
        plan = self._planned(found, before, after, by=actor, via=via, people=[p.id for p in people])
        if plan is None:
            return _error(409, CANNOT_BE_EDITED)
        puts, problems = plan
        if problems:
            return _problem(problems)
        if not puts:
            return self._card_reply(path, text, sha)
        return self._commit(path, puts, actor, before, after)

    def _planned(self, found: tuple[str, str, str], before: Mapping[str, object], after: Mapping[str, object],
                 *, by: str, via: str, people: list[str]) -> tuple[list[Put], list[dict]] | None:
        """The puts that take the card `found` (path, text, version) to the fields `after`, or the problems.

        None when the card has no record and its kind keeps none. A patch
        that changes nothing has neither puts nor problems. The patch is
        one change of the record (ADR-027), so the card and its record are
        committed together. Only the fields it changes are checked, because
        an older card may hold a value the schema refuses now."""
        path, text, version = found
        record = self.store.read(sidecar_path(path))
        if record is None and KEEPS_CHANGES.get(str(before.get("type"))) is False:
            return None
        ontology = Vocabulary.of(path, self.store.repo, seed=SEED_ONTOLOGY_PATH,
                                 shared_bucket=self.shared_bucket).ontology
        if problems := _problems(before, after, self.schemas, VaultValues(people, ontology)):
            return [], problems
        change = change_between(before, after, by=by, at=now(), via=via if via in SURFACES else "command")
        if change is None:
            return [], []
        fields, left_out = apply(before, [change], values=FieldValues(SCHEMA_DIR, frozenset(people), ontology))
        if left_out:
            return [], [{"field": "body", "allowed": [], "message": line} for line in left_out]
        puts = [Put(path, with_fields(text, before, fields, path=path, bucket=self.shared_bucket), base=version)]
        if record is not None:
            puts.append(Put(record.path, record_text(with_change(read_sidecar(record.text), change)),
                            base=record.version))
        return puts, []

    def _commit(self, path: str, puts: list[Put], actor: str,
                before: Mapping[str, object], after: Mapping[str, object]) -> Reply:
        try:
            self.store.commit(puts, by=actor, kind="edit", changed_only=True,
                              title=edit_title(before, after), body=edit_body(before, after))
        except CardChanged:
            current = self.store.read(path)
            return _error(412, "the card changed while this change was made; read it again",
                          {"ETag": _etag(current.version)} if current else None)
        except CloneMissing as e:
            return _error(503, str(e))
        except CardInvalid as e:
            return _problem([{"allowed": [], **{k: v for k, v in problem.items() if k != "path"}}
                             for problem in e.errors])
        except Refused as e:
            return _error(422, str(e))
        except StoreError as e:
            return _error(500, str(e))
        if self.on_write is not None:
            self.on_write()
        written = self.store.read(path)
        return self._card_reply(path, puts[0].text, written.version if written else "")

    def _authorised(self, header: str) -> bool:
        scheme, _, given = header.partition(" ")
        return bool(self.token) and scheme.lower() == "bearer" \
            and hmac.compare_digest(given.strip().encode(), self.token.encode())


# ── What a change makes of the card ───────────────────────────────────────

def merge_patch(target: object, patch: object) -> object:
    """`patch` applied to `target` as RFC 7396 says: a null removes, an object
    merges key by key, anything else (a list included) replaces.

    >>> merge_patch({"tags": ["a"], "title": "x"}, {"tags": ["a", "b"], "title": None})
    {'tags': ['a', 'b']}
    """
    if not isinstance(patch, dict):
        return patch
    result = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = merge_patch(result.get(key), value)
    return result


def fields_patch(before: Mapping[str, object], after: Mapping[str, object]) -> dict:
    """The merge patch that takes the fields `before` to `after`.

    >>> fields_patch({"title": "x", "kind": "todo"}, {"title": "y"})
    {'title': 'y', 'kind': None}
    """
    changed = {k: v for k, v in after.items() if before.get(k) != v}
    removed = {k: None for k in before if k not in after}
    return {**changed, **removed}


def edit_title(before: Mapping[str, object], after: Mapping[str, object]) -> str:
    """What a person's change is about: the card's title, `edit: <title>`."""
    return str(after.get("title") or before.get("title") or "")


def edit_body(before: Mapping[str, object], after: Mapping[str, object]) -> str:
    """Each changed field with its new value, one per line. No trailer: the
    change is in the card's record (ADR-027)."""
    return _changed(fields_patch(before, after))


def _changed(patch: Mapping[str, object]) -> str:
    return "\n".join(f"{k}: {_shown(v)}" for k, v in patch.items())


def _shown(value: object) -> str:
    if value is None:
        return "(removed)"
    if isinstance(value, list):
        return ", ".join(map(str, value)) or "(none)"
    return str(value)


def _problems(before: Mapping[str, object], after: Mapping[str, object], schemas: CardSchemas,
              values: VaultValues) -> list[dict]:
    """A read-only field the patch changes, and a value of a field it changes that the schema refuses."""
    touched = {name for name in {*before, *after} if before.get(name) != after.get(name)}
    read_only = [{"field": name, "message": f"`{name}` is read-only",
                  "allowed": [before[name]] if name in before else []}
                 for name in sorted(schemas.read_only(str(before.get("type")))) if name in touched]
    return read_only + [p for p in schemas.problems(after, values)
                        if p["field"] in touched and p["field"] not in {q["field"] for q in read_only}]


def _patch_of(body: bytes) -> dict | list[dict]:
    """The request body, `{"fields": <merge patch>, "via": ...}`, or the problems with it."""
    try:
        patch = json.loads(body or b"null")
    except ValueError as e:
        return [{"field": "body", "message": f"the patch is no JSON: {e}", "allowed": []}]
    if not isinstance(patch, dict) or set(patch) - {"fields", "via"} \
            or not isinstance(patch.get("fields", {}), dict):
        return [{"field": "body", "allowed": ['{"fields": {...}}'],
                 "message": "a patch changes `fields` only"}]
    return patch


# ── Answers ───────────────────────────────────────────────────────────────

def _media_type(header: str) -> str:
    return header.split(";", 1)[0].strip().lower()


def _etag(sha: str) -> str:
    return f'"{sha}"'


def _etag_value(header: str) -> str:
    return header.strip().removeprefix("W/").strip('"')


def _error(status: int, detail: str, headers: Mapping[str, str] | None = None) -> Reply:
    body = {"type": "about:blank", "status": status, "detail": detail}
    return status, {"Content-Type": PROBLEM, **(headers or {})}, json.dumps(body).encode()


def _actor_refused(actor: str, people: list) -> Reply | None:
    """None when `actor` is a declared person with an account, else the 422 that names who may change."""
    members = sorted(p.id for p in people if p.member)
    return None if actor in members else _problem([{"field": "Famstack-Actor", "allowed": members,
                                                    "message": "a change is by a declared person with an account"}])


def _refused(e: ItemsRefused) -> Reply:
    """A list change the list refused, with its status."""
    body = {"type": "about:blank", "status": e.status, "detail": str(e)}
    return e.status, {"Content-Type": PROBLEM}, json.dumps(body, ensure_ascii=False).encode()


def _problem(errors: list[dict]) -> Reply:
    body = {"type": "about:blank", "title": "The card does not meet its schema", "status": 422,
            "errors": [{"pointer": f"/fields/{e['field']}", **e} for e in errors]}
    return 422, {"Content-Type": PROBLEM}, json.dumps(body, ensure_ascii=False).encode()
