"""Which list and which items a change means, and what it makes of them.

    lists = [ListFile.of("family/lists/groceries.md", text, version, shared=True)]
    outcome = apply(ChangeRequest("tick", list="groceries", items=("Eis",)), lists, today="2026-12-31")
    outcome.edits[0].text         # the list with "Eis am Stiel" ticked
    outcome.edits[0].said         # "ticked off Eis am Stiel on Groceries"
    outcome.ambiguous             # {"Pizza": (<Pizza Käse>, <Pizza Teig>)} for a name that fits two

The actions are tick, untick and remove. `matching.py` says which items a name means for each.

A name that fits several items changes none of them. The other names of a tick or an untick still
change. A remove then changes nothing, because a removed item is gone.
A name that fits nothing holds the whole request back, because the caller
then says it again with the list's own words.

With `all`, a name means every item it fits. Those are the items that the
question before offered. A name that fits items on several lists stays unclear.
`all` without a name means the whole list, but for the names in `excepted`. Each of those has to be
clear first.

A calendar takes only a tick of named entries here. Its other changes run in the command
(`stack memory list`), which also knows a person's own calendar.

Pure: no I/O. The shell (`lists/__init__.py`) reads the lists and commits the edits. `shape.py` has the JSON.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from stack.cards.list_names import slug_named
from stack.list_items import in_reach, marked_said, nothing_in_reach, with_marked
from stack.lists import Item

from .matching import Found, ListFile, match, match_every

__all__ = ["ChangeRequest", "Found", "ListFile", "Outcome", "Problem", "apply", "bad_request", "list_named",
           "match", "match_every"]

# The name of the family calendar for every caller, whatever its file is called here.
CALENDAR_NAME = "calendar"


class Problem(Exception):
    """A request that is refused: its HTTP `status`, a `code` for programs and a sentence for a person.

    `lists` are the names of the lists to choose from, for a name that fits none.
    `items` are the names of the items that the refusal is about.
    """

    def __init__(self, status: int, code: str, detail: str, *, lists: Sequence[str] | None = None,
                 items: Sequence[str] | None = None):
        super().__init__(detail)
        self.status, self.code, self.lists, self.items = status, code, lists, items


# ── What a change is made of ──────────────────────────────────────────────

@dataclass(frozen=True)
class ChangeRequest:
    """What a caller asks for, in the fields of `POST /lists/changes`.

    `list` and `items` name the list and its items. `words` are what a person
    typed, in place of both: the first word can name the list. `every` is the
    field `all`: each name means every item it fits, and no name means the whole
    list. `excepted` is the field `except`: the items that stay as they are then.
    """

    action: str
    list: str = ""
    items: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    every: bool = False
    excepted: tuple[str, ...] = ()


@dataclass(frozen=True)
class Edit:
    """What a change makes of one list: the list after it, and the words for a person.

    `named` holds each item that a name reached, with that name. An item that
    was in its new state already is among them. `changed` is False when every item was.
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

    `said` tells of what no edit tells, such as the unknown names. `request` has the names of
    the items alone in `items`, also when a person typed `words`.
    """

    request: ChangeRequest
    edits: tuple[Edit, ...] = ()
    ambiguous: dict[str, tuple[Found, ...]] = field(default_factory=dict)
    not_found: tuple[str, ...] = ()
    said: str = ""

    def again(self, stale: Edit, fresh: ListFile, today: str) -> Outcome:
        """This outcome with the edit `stale` made once more, on the newer version `fresh` of its list.

        It is the same request, for the names that `stale` was for.
        """
        request = self.request
        if request.items:
            names = tuple(dict.fromkeys(name for name, _ in stale.named))
            new = _change_named(replace(request, items=names), _still_there(stale, fresh, request.action),
                                fresh, today)
        else:
            # An excepted item can be gone by now. It can also be on another list. This list then has nothing to keep.
            there = _items_of([fresh])
            excepted = tuple(name for name in request.excepted if match_every(name, there, request.action))
            new = _change_everything(replace(request, excepted=excepted), [fresh], fresh, today)
        edits = [each for edit in self.edits for each in (new.edits if edit is stale else (edit,))]
        return Outcome(request, tuple(edits), {**self.ambiguous, **new.ambiguous}, self.not_found + new.not_found,
                       "\n".join(filter(None, [self.said, new.said])))


# ── The change ────────────────────────────────────────────────────────────

def apply(request: ChangeRequest, lists: Sequence[ListFile], today: str) -> Outcome:
    """What `request` makes of `lists` on the day `today`. They are the ones that its audience may read.

    Without a list, the names are looked up on every one of `lists`. Raises
    `Problem` for a request without an item and for a list that is not there. It does
    so too for a date that only the command changes.
    """
    named, names = _list_and_names(request, lists)
    if not names and not request.every:
        raise bad_request("name at least one item")
    if request.excepted and (names or not request.every):
        raise bad_request("`except` goes with `all` and without the names of items")
    if named and named.is_calendar and (request.action != "tick" or not names):
        raise _on_calendar()
    request = replace(request, items=tuple(names), words=())
    files = [named] if named else lists
    if names:
        return _change_named(request, _items_of(files), named, today)
    return _change_everything(request, files, named, today)


def _change_named(request: ChangeRequest, pool: Sequence[Found], named: ListFile | None, today: str) -> Outcome:
    """The change of the items of `pool` that the request names. `named` is the list it names."""
    action = request.action
    fits = {name: (match_every if request.every else match)(name, pool, action) for name in request.items}
    ambiguous, missing = _unresolved(fits, every=request.every)
    if missing:
        return Outcome(request, ambiguous=ambiguous, not_found=missing, said=_no_item(missing, named))
    if ambiguous and action == "remove":
        return Outcome(request, ambiguous=ambiguous)
    clear = [(name, found) for name, each in fits.items() if name not in ambiguous for found in each]
    files = {found.file.path: found.file for _, found in clear}
    if action != "tick" and (dates := [name for name, found in clear if found.file.is_calendar]):
        raise _on_calendar(dates)
    return Outcome(request, tuple(
        _edit(file, [(name, found.item) for name, found in clear if found.file is file], action, today)
        for file in files.values()), ambiguous)


def _change_everything(request: ChangeRequest, files: Sequence[ListFile], named: ListFile | None,
                       today: str) -> Outcome:
    """The change of every item in reach on one list, but for the excepted ones.

    Without a named list, it is the one list of `files` that has something to change. Calendars
    do not count, because "everything" never means the dates. Raises `Problem` for several lists.
    """
    action = request.action
    pool = _items_of([file for file in files if not file.is_calendar])
    ambiguous, missing = _unresolved({name: match(name, pool, action) for name in request.excepted}, every=False)
    if missing or ambiguous:
        return Outcome(request, ambiguous=ambiguous, not_found=missing,
                       said=_no_item(missing, named) if missing else "")
    # `match` gives one line of an item written twice. Every line of it stays.
    kept = {(found.file.path, found.item) for name in request.excepted for found in match_every(name, pool, action)}
    there = [found for found in pool if in_reach(found.item, action)]
    changing = [found for found in there if (found.file.path, found.item) not in kept]
    reached = {found.file.path: found.file for found in changing}
    state = "ticked" if action == "untick" else "open"
    if not named and len(reached) > 1:
        slugs = [file.list.slug for file in reached.values()]
        raise Problem(422, "needs_list", f"items are {state} on several lists: {', '.join(slugs)}. Name the list.",
                      lists=slugs)
    if not named and not reached:
        return Outcome(request, said=f"nothing is {state} on any list")
    file = named or next(iter(reached.values()))
    if changing:
        return Outcome(request, (_edit(file, [(found.item.text, found.item) for found in changing], action, today),))
    left = f"nothing is {state} on {file.list.title} but {'; '.join(found.item.text for found in there)}" \
        if there else nothing_in_reach(action, file.list.title)
    return Outcome(request, (Edit(file, file.text, left, ()),))


def _edit(file: ListFile, named: list[tuple[str, Item]], action: str, today: str) -> Edit:
    """`file` with `action` done on the items of `named`. Two names can mean one item."""
    items = list(dict.fromkeys(item for _, item in named))
    changing = [item for item in items if action == "remove" or in_reach(item, action)]
    text = with_marked(file.text, changing, action, today, file.path)
    said = marked_said(action, changing, [item for item in items if item not in changing], file.list.title)
    return Edit(file, text, said, tuple(named))


def _unresolved(fits: dict[str, tuple[Found, ...]], *, every: bool) -> tuple[dict, tuple[str, ...]]:
    """The names that fit several items, and those that fit none. With `every`, several on one list are meant."""
    several = {name: found for name, found in fits.items()
               if len(found) > 1 and not (every and _on_one_list(found))}
    return several, tuple(name for name, found in fits.items() if not found)


def _still_there(stale: Edit, fresh: ListFile, action: str) -> list[Found]:
    """The items on `fresh` that `stale` meant, by their text.

    The names are looked up among these alone. Otherwise a name could take another item for one that is gone.
    SAFETY: a remove takes only an item in the same state, because an older ticked line can have the same text.
    """
    meant = {(item.text, item.done) for _, item in stale.named}
    texts = {text for text, _ in meant}
    return [found for found in _items_of([fresh]) if found.item.text in texts
            and (action != "remove" or (found.item.text, found.item.done) in meant)]


# ── Reading the request ───────────────────────────────────────────────────

def list_named(name: str, lists: Sequence[ListFile]) -> ListFile:
    """The list that `name` means: a slug, a title, a slug's spelling, or `calendar`.

    `calendar` is the family's calendar, unless a list really has that name.
    Raises `Problem` for a name of no list, with the names to choose from. It
    does so too for a name that two folders hold.
    """
    slug = slug_named(name, [(file.path, file.list) for file in lists])
    if not slug and name.casefold() == CALENDAR_NAME:
        found = [file for file in lists if file.shared and file.is_calendar][:1]
    else:
        found = [file for file in lists if file.list.slug == slug]
    if not found:
        slugs = [file.list.slug for file in lists]
        raise Problem(404, "no_list", f"no list {name!r}. Lists: {', '.join(slugs) or '(none yet)'}", lists=slugs)
    if len(found) > 1:
        raise bad_request(f"{slug!r} is a list in several buckets: {', '.join(file.path for file in found)}")
    return found[0]


def _list_and_names(request: ChangeRequest, lists: Sequence[ListFile]) -> tuple[ListFile | None, list[str]]:
    """The list the request names, None for any list, and the names of its items, each once."""
    name, names = request.list, list(dict.fromkeys(request.words or request.items))
    if names and request.words and _is_a_list(names, lists, every=request.every):
        name = names.pop(0)
    return (list_named(name, lists) if name else None), names


def _is_a_list(typed: list[str], lists: Sequence[ListFile], *, every: bool) -> bool:
    """Whether the first of the `typed` words names a list.

    `calendar` and a slug always do. A title does when an item follows or with `all`.
    Otherwise a single word such as "Pharmacy" can be an item too.
    """
    first = typed[0]
    return first.casefold() == CALENDAR_NAME or any(file.list.slug == first for file in lists) \
        or ((every or len(typed) > 1) and bool(slug_named(first, [(file.path, file.list) for file in lists])))


def _items_of(files: Sequence[ListFile]) -> list[Found]:
    return [Found(file, item) for file in files for item in file.list.items]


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


def _on_calendar(dates: Sequence[str] | None = None) -> Problem:
    """The refusal of a change that the command makes. `dates` are the names on a calendar when no list is named."""
    return Problem(422, "on_calendar", "the command changes the calendar: stack memory list", items=dates)
