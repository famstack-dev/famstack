"""Which list and which items a change means, and what it makes of them.

    lists = [ListFile.of("family/lists/groceries.md", text, version, shared=True)]
    outcome = apply(ChangeRequest("tick", list="groceries", items=("Eis",)), lists, today="2026-12-31")
    outcome.edits[0].text         # the list with "Eis am Stiel" ticked
    outcome.edits[0].said         # "ticked off Eis am Stiel on Groceries"
    outcome.ambiguous             # {"Pizza": (<Pizza Käse>, <Pizza Teig>)} for a name that fits two

A name means the items at the first level that fits. `name_levels.py` has the levels.
A tick means an open item. When no item that fits is open, the first one answers that it is ticked already.

A name that fits several items changes none of them. The other names of the request are still ticked.
With `all`, the name means every one of them, by the same levels. Those are the items that the
question before offered. A name that fits items on several lists stays unclear.
A name that fits nothing holds the whole request back, because the caller
then says it again with the list's own words.

`tick` is the one action here. The other verbs of `stack memory list` run in the command.

Pure: no I/O. The shell (`lists/__init__.py`) reads the lists and commits the edits. `shape.py` has the JSON.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from stack.cards.list_names import slug_named
from stack.list_items import item_id, marked_said, with_marked, without_printed_day
from stack.lists import CALENDAR, FamilyList, Item, read_list

from .name_levels import first_fits

__all__ = ["ChangeRequest", "ListFile", "Outcome", "Problem", "apply", "bad_request", "list_named",
           "match", "match_every"]

# The name of the family calendar for every caller, whatever its file is called here.
CALENDAR_NAME = "calendar"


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


# ── The change ────────────────────────────────────────────────────────────

def apply(request: ChangeRequest, lists: Sequence[ListFile], today: str) -> Outcome:
    """What `request` makes of `lists` on the day `today`. They are the ones that its audience may read.

    Without a list, the names are looked up on every one of `lists`. Raises
    `Problem` when the request names no item, or a list that is not there.
    """
    named, names = _list_and_names(request, lists)
    if not names:
        raise bad_request("name at least one item")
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
    fits = first_fits(name, pool, _text)
    if not fits and (bare := without_printed_day(name)) != name:
        fits = first_fits(bare, [found for found in pool if found.file.list.kind == CALENDAR], _text)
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
        raise bad_request(f"{slug!r} is a list in several buckets: {', '.join(file.path for file in found)}")
    return found[0]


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


def _text(found: Found) -> str:
    return found.item.text


def _on_one_list(found: Sequence[Found]) -> bool:
    return len({each.file.path for each in found}) == 1


def _no_item(missing: tuple[str, ...], file: ListFile | None) -> str:
    """The sentence for names that fit no item, with the open items to choose from."""
    names = ", ".join(map(repr, missing))
    if file is None:
        return f"no item matching {names} on any list"
    still_open = "; ".join(item.text for item in file.list.open_items) or "(none)"
    return f"no item matching {names} on {file.list.title}. Open items: {still_open}"


def bad_request(detail: str) -> Problem:
    """The refusal of a request that does not fit, with `detail` as its sentence."""
    return Problem(422, "bad_request", detail)
