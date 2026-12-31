"""Which list and which items a change means, and what it makes of them.

    lists = [ListFile.of("family/lists/groceries.md", text, version, shared=True)]
    outcome = apply(ChangeRequest("tick", list="groceries", items=("Eis",)), lists, today="2026-12-31")
    outcome.edits[0].text         # the list with "Eis am Stiel" ticked
    outcome.edits[0].said         # "ticked off Eis am Stiel on Groceries"
    outcome.ambiguous             # {"Pizza": (<Pizza Käse>, <Pizza Teig>)} for a name that fits two

A name means the items at the first level that fits:

1. the exact words;
2. whole words of the item in the same order: "Eis" fits "Eis am Stiel", never "Reis".

Case, umlaut spelling and punctuation do not count (`stack.cards.list_match.words`).
A tick means an open item. When no item that fits is open, the first one answers that it is ticked already.

A name that fits several items changes none of them. The other names of the request are still ticked.
With `all`, the name means every one of them, by the same two levels. Those are the items that the
question before offered. A name that fits items on several lists stays unclear.
A name that fits nothing holds the whole request back, because the caller
then says it again with the list's own words.

`tick` is the one action here. The other verbs of `stack memory list` run in the command.

Pure: no I/O. The shell (`lists/__init__.py`) reads the lists and commits the edits.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field

from stack.cards.list_match import words
from stack.cards.list_names import slug_named
from stack.cards.list_pick import choice_names, marked_said, with_marked, without_printed_day
from stack.links import go_page
from stack.lists import CALENDAR, FamilyList, Item, read_list

__all__ = ["ChangeRequest", "ListFile", "Outcome", "Problem", "apply", "list_named", "match",
           "match_every"]

# The name of the family calendar for every caller, whatever its file is called here.
CALENDAR_NAME = "calendar"
# The fields of a request, and what each takes.
_FIELDS = {"action": str, "list": str, "words": list, "items": list, "all": bool}
_TAKES = {str: "a text", list: "a list of texts", bool: "true or false"}


class Problem(Exception):
    """A request that is refused: its HTTP `status`, a `code` for programs and a sentence for a person.

    `lists` are the names of the lists to choose from, for a name that fits none.
    """

    def __init__(self, status: int, code: str, detail: str, *, lists: Sequence[str] | None = None):
        super().__init__(detail)
        self.status, self.code, self.lists = status, code, lists


# ── What a change is made of ──────────────────────────────────────────────

@dataclass(frozen=True)
class ListFile:
    """A list as the memory holds it: its file, the version that was read, and what it says.

    `shared` is True for a list in the family's shared folder.
    """

    path: str
    text: str
    version: str
    list: FamilyList
    shared: bool

    @classmethod
    def of(cls, path: str, text: str, version: str, *, shared: bool) -> ListFile:
        """Raises `stack.lists.ListError` for a file that is no list."""
        return cls(path, text, version, read_list(text, path=path), shared)

    def view(self) -> dict:
        """The list as data, the answer to `GET /lists/<name>`."""
        return _list_view(self.list)


@dataclass(frozen=True)
class ChangeRequest:
    """What a caller asks for, in the fields of `POST /lists/changes`.

    `list` and `items` name the list and its items. `words` are what a person
    typed, in place of both: the first word can name the list. `every` is the
    field `all`: each name means every item it fits.
    """

    action: str
    list: str = ""
    items: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    every: bool = False

    @classmethod
    def from_json(cls, body: object) -> ChangeRequest:
        """The request in a JSON body. Raises `Problem` for a field that does not fit.

        SAFETY: an unknown field is refused, never left out. A `private` tick
        without that field would change the family's calendar.
        """
        if not isinstance(body, dict):
            raise _bad("a change is a JSON object with `action` and `items`")
        for name, value in body.items():
            if name not in _FIELDS:
                raise _bad(f"there is no field `{name}` in a change of a list")
            if not isinstance(value, _FIELDS[name]) or \
                    (isinstance(value, list) and not all(isinstance(text, str) for text in value)):
                raise _bad(f"`{name}` does not fit: it takes {_TAKES[_FIELDS[name]]}")
        if body.get("action") != "tick":
            raise _bad(f"`action` must be tick, not {body.get('action')!r}")
        if body.get("words") and (body.get("list") or body.get("items")):
            raise _bad("`words` takes the place of `list` and `items`")
        return cls("tick", " ".join(body.get("list", "").split()), _texts(body.get("items")),
                   _texts(body.get("words")), body.get("all", False))


@dataclass(frozen=True)
class Found:
    """An item, and the list it is on."""

    file: ListFile
    item: Item


@dataclass(frozen=True)
class Edit:
    """What a change makes of one list: the list after it, and the words for a person.

    `named` holds each item that a name reached, with that name. An item that
    was ticked already is among them. `changed` is False when every item was.
    """

    file: ListFile
    text: str
    said: str
    named: tuple[tuple[str, Item], ...]

    @property
    def changed(self) -> bool:
        return self.text != self.file.text


@dataclass(frozen=True)
class Outcome:
    """What a request does: the edits, the unclear names with their choices, and the unknown names.

    `said` tells of the unknown names. There are no edits then. `every` is the request's.
    """

    edits: tuple[Edit, ...] = ()
    ambiguous: dict[str, tuple[Found, ...]] = field(default_factory=dict)
    not_found: tuple[str, ...] = ()
    said: str = ""
    every: bool = False

    def again(self, stale: Edit, fresh: ListFile, today: str) -> Outcome:
        """This outcome with the edit `stale` made once more, on the newer version `fresh` of its list.

        Only the names that `stale` was for are looked up again.
        """
        names = tuple(name for name, _ in stale.named)
        new = apply(ChangeRequest("tick", list=fresh.list.slug, items=names, every=self.every), [fresh], today)
        edits = [each for edit in self.edits for each in (new.edits if edit is stale else (edit,))]
        return Outcome(tuple(edits), {**self.ambiguous, **new.ambiguous}, self.not_found + new.not_found,
                       "\n".join(filter(None, [self.said, new.said])), self.every)

    def answer(self, *, pending: Sequence[str] = ()) -> dict:
        """The answer to `POST /lists/changes`. `pending` are the paths that Forgejo does not have yet.

        `changes` is the record of each item. `lists` has the words for a person, list by list.
        Its `page` is the list's page below `/go`.
        `after` shows the changed lists as they are now. An empty field is left out.
        """
        fields = {
            "changes": [_change(edit, name, item) for edit in self.edits for name, item in edit.named],
            "ambiguous": {name: _choices(found) for name, found in self.ambiguous.items()},
            "not_found": list(self.not_found),
            "said": self.said or "\n".join(edit.said for edit in self.edits),
            "pending": bool(pending),
            "lists": [{"list": edit.file.list.slug, "path": edit.file.path, "page": go_page(edit.file.path),
                       "said": edit.said, "changed": edit.changed, "pending": edit.file.path in pending} for edit in self.edits],
            "after": [_after(edit) for edit in self.edits],
        }
        return {"action": "tick", **{name: value for name, value in fields.items() if value}}


# ── The change ────────────────────────────────────────────────────────────

def apply(request: ChangeRequest, lists: Sequence[ListFile], today: str) -> Outcome:
    """What `request` makes of `lists` on the day `today`. They are the ones that its audience may read.

    Without a list, the names are looked up on every one of `lists`. Raises
    `Problem` when the request names no item, or a list that is not there.
    """
    named, names = _list_and_names(request, lists)
    if not names:
        raise _bad("name at least one item")
    pool = [Found(file, item) for file in ([named] if named else lists) for item in file.list.items]
    fits = {name: (match_every if request.every else match)(name, pool) for name in names}
    ambiguous = {name: found for name, found in fits.items() if len(found) > 1
                 and not (request.every and _on_one_list(found))}
    if missing := tuple(name for name, found in fits.items() if not found):
        return Outcome(ambiguous=ambiguous, not_found=missing, said=_no_item(missing, named))
    clear = [(name, found) for name, each in fits.items() if name not in ambiguous for found in each]
    files = {found.file.path: found.file for _, found in clear}
    return Outcome(tuple(_tick(file, [(name, found.item) for name, found in clear if found.file is file], today)
                         for file in files.values()), ambiguous, every=request.every)


def match(name: str, pool: Sequence[Found]) -> tuple[Found, ...]:
    """The items of `pool` that a tick of `name` can mean: none, the one, or several to choose from.

    Lines that read the same on one list are one item written twice. The first counts.
    """
    every = match_every(name, pool)
    distinct: dict[tuple[str, str], Found] = {}
    for found in every:
        distinct.setdefault((found.file.path, item_id(found.item)), found)
    return every[:1] if every and every[0].item.done else tuple(distinct.values())


def match_every(name: str, pool: Sequence[Found]) -> tuple[Found, ...]:
    """Every item of `pool` that `name` fits: the open ones, else those that are ticked already."""
    fits = _best(name, pool)
    if not fits and (bare := without_printed_day(name)) != name:
        fits = _best(bare, [found for found in pool if found.file.list.kind == CALENDAR])
    return tuple(found for found in fits if not found.item.done) or tuple(fits)


def list_named(name: str, lists: Sequence[ListFile]) -> ListFile:
    """The list that `name` means: a slug, a title, a slug's spelling, or `calendar`.

    `calendar` is the family's calendar, unless a list really has that name.
    Raises `Problem` for a name of no list, with the names to choose from. It
    does so too for a name that two folders hold.
    """
    slug = slug_named(name, [(file.path, file.list) for file in lists])
    if not slug and name.casefold() == CALENDAR_NAME:
        found = [file for file in lists if file.shared and file.list.kind == CALENDAR][:1]
    else:
        found = [file for file in lists if file.list.slug == slug]
    if not found:
        slugs = [file.list.slug for file in lists]
        raise Problem(404, "no_list", f"no list {name!r}. Lists: {', '.join(slugs) or '(none yet)'}", lists=slugs)
    if len(found) > 1:
        raise _bad(f"{slug!r} is a list in several buckets: {', '.join(file.path for file in found)}")
    return found[0]


def item_id(item: Item) -> str:
    """The handle of an item in one version of its list: made from its text, section, people and due day."""
    parts = (item.text.casefold(), item.section, *item.people, item.due)
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:8]


def _tick(file: ListFile, named: list[tuple[str, Item]], today: str) -> Edit:
    """`file` with the open items of `named` ticked. Two names can mean one item."""
    items = list(dict.fromkeys(item for _, item in named))
    to_tick, ticked = [i for i in items if not i.done], [i for i in items if i.done]
    text = with_marked(file.text, to_tick, "tick", today, file.path)
    return Edit(file, text, marked_said("tick", to_tick, ticked, file.list.title), tuple(named))


# ── Reading the request ───────────────────────────────────────────────────

def _list_and_names(request: ChangeRequest, lists: Sequence[ListFile]) -> tuple[ListFile | None, list[str]]:
    """The list the request names, None for any list, and the names of its items, each once."""
    name, names = request.list, list(dict.fromkeys(request.words or request.items))
    if request.words and _is_a_list(names, lists):
        name = names.pop(0)
    return (list_named(name, lists) if name else None), names


def _is_a_list(typed: list[str], lists: Sequence[ListFile]) -> bool:
    """Whether the first of the `typed` words names a list.

    `calendar` and a slug always do. A title does only when an item follows,
    because a single word such as "Pharmacy" can be an item too.
    """
    first = typed[0]
    return first.casefold() == CALENDAR_NAME or any(file.list.slug == first for file in lists) \
        or (len(typed) > 1 and bool(slug_named(first, [(file.path, file.list) for file in lists])))


def _best(name: str, pool: Sequence[Found]) -> list[Found]:
    """The items of `pool` at the first level that `name` fits."""
    wanted = words(name)
    if not wanted:
        return []
    read = [(found, words(found.item.text)) for found in pool]
    return [found for found, own in read if own == wanted] \
        or [found for found, own in read if _holds(own, wanted)]


def _on_one_list(found: Sequence[Found]) -> bool:
    return len({each.file.path for each in found}) == 1


def _holds(own: list[str], wanted: list[str]) -> bool:
    """Whether the words `wanted` stand in `own`, whole and side by side."""
    return any(own[n:n + len(wanted)] == wanted for n in range(len(own) - len(wanted) + 1))


def _texts(value: object) -> tuple[str, ...]:
    """The texts of a list field, each on one line, without the empty ones."""
    given = value if isinstance(value, list) else []
    return tuple(text for each in given if (text := " ".join(str(each).split())))


def _no_item(missing: tuple[str, ...], file: ListFile | None) -> str:
    """The sentence for names that fit no item, with the open items to choose from."""
    names = ", ".join(map(repr, missing))
    if file is None:
        return f"no item matching {names} on any list"
    still_open = "; ".join(item.text for item in file.list.open_items) or "(none)"
    return f"no item matching {names} on {file.list.title}. Open items: {still_open}"


def _bad(detail: str) -> Problem:
    return Problem(422, "bad_request", detail)


# ── The answer ────────────────────────────────────────────────────────────

def _list_view(lst: FamilyList, *, days: frozenset[str] | None = None) -> dict:
    """A list as data: its sections in the order of the list, with their open and ticked items.

    `days` keeps only the entries of a calendar on these days.
    """
    items = [item for item in lst.items if days is None or item.due in days]
    sections = dict.fromkeys([*lst.sections, *(item.section for item in items)])
    return {"list": lst.slug, "title": lst.title, "kind": lst.kind, "sections": [
        {"section": section,
         "open": [_shown(i) for i in items if i.section == section and not i.done],
         "ticked": [_shown(i) for i in items if i.section == section and i.done]}
        for section in sections]}


def _after(edit: Edit) -> dict:
    """The list after its edit. A calendar shows only the days that the change touched, because it can be long."""
    days = frozenset(item.due for _, item in edit.named) if edit.file.list.kind == CALENDAR else None
    return _list_view(read_list(edit.text, path=edit.file.path), days=days)


def _shown(item: Item) -> dict:
    """An item as data. A field that says nothing is left out."""
    fields = {"name": item.text, "people": list(item.people), "due": item.due, "on": item.done_on}
    return {name: value for name, value in fields.items() if value}


def _change(edit: Edit, name: str, item: Item) -> dict:
    """What happened to one item. `named` is the spoken name when the item reads otherwise."""
    return {"item": item.text, "list": edit.file.list.slug, "section": item.section,
            "was": "ticked" if item.done else "open", "now": "ticked",
            **({"reason": "already"} if item.done else {}),
            **({"named": name} if name != item.text else {})}


def _choices(found: tuple[Found, ...]) -> list[dict]:
    """The items an unclear name fits. `label` tells apart the choices that read the same."""
    labels = choice_names([each.item for each in found])
    return [{"name": each.item.text, "list": each.file.list.slug, "section": each.item.section,
             "id": item_id(each.item), **({"label": label} if label != each.item.text else {})}
            for each, label in zip(found, labels)]
