"""Which list and which items a change means, and what it makes of them.

    lists = [ListFile.of("family/lists/groceries.md", text, version, shared=True)]
    outcome = apply(ChangeRequest("tick", list="groceries", items=("Eis",)), lists, today="2026-12-31")
    outcome.edits[0].text         # the list with "Eis am Stiel" ticked
    outcome.edits[0].said         # "ticked off Eis am Stiel on Groceries"
    outcome.ambiguous             # {"Pizza": (<Pizza Käse>, <Pizza Teig>)} for a name that fits two

The actions here are tick, untick and remove. `matching.py` says which items a name means for each.
An add and a move are in `placing.py`. Both modules answer with the `Outcome` of this one.

A name that fits several items changes none of them. The other names of a tick or an untick still
change. A remove then changes nothing, because a removed item is gone.
A name that fits nothing holds the whole request back, because the caller
then says it again with the list's own words.

With `all`, a name means every item it fits. Those are the items that the
question before offered. A name that fits items on several lists stays unclear.
`all` without a name means the whole list, but for the names in `excepted`. Each of those has to be
clear first.

A handle in `ids` means its own item on the named list, and no name is looked up. A handle that fits no
item holds the whole request back too.

A calendar takes only a tick of named or chosen entries here. Its other changes run in the command
(`stack memory list`), which also knows a person's own calendar.

Pure: no I/O. The shell (`lists/__init__.py`) reads the lists and commits the edits. `shape.py` has the JSON.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from stack.list_items import in_reach, marked_said, nothing_in_reach, with_marked
from stack.lists import Item

from .matching import Found, ListFile, match, match_every, match_id
from .request import ChangeRequest, Problem, bad_request, list_and_names, list_named, on_calendar

__all__ = ["ChangeRequest", "Edit", "Found", "ListFile", "Outcome", "Problem", "Reached", "apply", "items_of",
           "list_named", "match", "match_every", "no_item"]


# ── What a change is made of ──────────────────────────────────────────────

@dataclass(frozen=True)
class Reached:
    """An item that the spoken `name` reached: as it `was`, and as it is `now`.

    None stands for an item that is not on the list.
    """

    name: str
    was: Item | None
    now: Item | None


@dataclass(frozen=True)
class Edit:
    """What a change makes of one list: the list after it, and the words for a person.

    `reached` holds each item that a name reached. An item that was in its new
    state already is among them. `changed` is False when every item was.
    """

    file: ListFile
    text: str
    said: str
    reached: tuple[Reached, ...]

    @property
    def names(self) -> tuple[str, ...]:
        """The spoken names, each once."""
        return tuple(dict.fromkeys(each.name for each in self.reached))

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

        It is the same request, for the names that `stale` was for. All handles are looked up again, because
        they are on one list.
        """
        request = self.request
        if request.ids:
            new = _change_ids(request, fresh, today)
        elif request.items:
            new = _change_named(request.only(stale.names), _still_there(stale, fresh, request.action),
                                fresh, today)
        else:
            # An excepted item can be gone by now. It can also be on another list. This list then has nothing to keep.
            there = items_of([fresh])
            excepted = tuple(name for name in request.excepted if match_every(name, there, request.action))
            new = _change_everything(replace(request, excepted=excepted), [fresh], fresh, today)
        return self.replacing([stale], new)

    def replacing(self, stale: Sequence[Edit], new: Outcome) -> Outcome:
        """This outcome with all that `new` did in place of the edits `stale`, which stand together."""
        first = next(n for n, edit in enumerate(self.edits) if edit is stale[0])
        edits = self.edits[:first] + new.edits + self.edits[first + len(stale):]
        return Outcome(self.request, edits, {**self.ambiguous, **new.ambiguous},
                       self.not_found + new.not_found, "\n".join(filter(None, [self.said, new.said])))


# ── The change ────────────────────────────────────────────────────────────

def apply(request: ChangeRequest, lists: Sequence[ListFile], today: str) -> Outcome:
    """What `request` makes of `lists` on the day `today`. They are the ones that its audience may read.

    Without a list, the names are looked up on every one of `lists`. Raises
    `Problem` for a request without an item and for a list that is not there. It does
    so too for a date that only the command changes.
    """
    named, names = list_and_names(request, lists)
    if not (names or request.ids or request.every):
        raise bad_request("name at least one item")
    if request.excepted and (names or not request.every):
        raise bad_request("`except` goes with `all` and without the names of items")
    if request.ids and not named:
        raise bad_request("`ids` needs the `list` that the items are on")
    if named and named.is_calendar and (request.action != "tick" or request.every and not names):
        raise on_calendar()
    request = replace(request, items=tuple(names), words=())
    files = [named] if named else lists
    if request.ids:
        return _change_ids(request, files[0], today)
    if names:
        return _change_named(request, items_of(files), named, today)
    return _change_everything(request, files, named, today)


def _change_named(request: ChangeRequest, pool: Sequence[Found], named: ListFile | None, today: str) -> Outcome:
    """The change of the items of `pool` that the request names. `named` is the list it names."""
    action = request.action
    fits = {name: (match_every if request.every else match)(name, pool, action) for name in request.items}
    ambiguous, missing = _unresolved(fits, every=request.every)
    if missing:
        return Outcome(request, ambiguous=ambiguous, not_found=missing, said=no_item(missing, named))
    if ambiguous and action == "remove":
        return Outcome(request, ambiguous=ambiguous)
    clear = [(name, found) for name, each in fits.items() if name not in ambiguous for found in each]
    files = {found.file.path: found.file for _, found in clear}
    if action != "tick" and (dates := [name for name, found in clear if found.file.is_calendar]):
        raise on_calendar(dates)
    return Outcome(request, tuple(
        _edit(file, [(name, found.item) for name, found in clear if found.file is file], action, today)
        for file in files.values()), ambiguous)


def _change_ids(request: ChangeRequest, file: ListFile, today: str) -> Outcome:
    """The change of the items of `file` whose handles the request has.

    The sentence for a missing item has no handle in it, because a person reads it.
    """
    pool = items_of([file])
    lines = {handle: match_id(handle, pool, request.action) for handle in request.ids}
    if missing := tuple(handle for handle, found in lines.items() if not found):
        return Outcome(request, not_found=missing, said=f"a chosen item is not on {file.list.title} any more, "
                                                        f"or it was edited. {_open_items(file)}")
    chosen = [(found.item.text, found.item) for each in lines.values() for found in each]
    return Outcome(request, (_edit(file, chosen, request.action, today),))


def _change_everything(request: ChangeRequest, files: Sequence[ListFile], named: ListFile | None,
                       today: str) -> Outcome:
    """The change of every item in reach on one list, but for the excepted ones.

    Without a named list, it is the one list of `files` that has something to change. Calendars
    do not count, because "everything" never means the dates. Raises `Problem` for several lists.
    """
    action = request.action
    pool = items_of([file for file in files if not file.is_calendar])
    ambiguous, missing = _unresolved({name: match(name, pool, action) for name in request.excepted}, every=False)
    if missing or ambiguous:
        return Outcome(request, ambiguous=ambiguous, not_found=missing,
                       said=no_item(missing, named) if missing else "")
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
    after = {"tick": True, "untick": False}
    return Edit(file, text, said, tuple(
        Reached(name, item, replace(item, done=after[action]) if action in after else None) for name, item in named))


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
    meant = {(each.was.text, each.was.done) for each in stale.reached if each.was}
    texts = {text for text, _ in meant}
    return [found for found in items_of([fresh]) if found.item.text in texts
            and (action != "remove" or (found.item.text, found.item.done) in meant)]


# ── Small things ──────────────────────────────────────────────────────────

def items_of(files: Sequence[ListFile]) -> list[Found]:
    """Every item of `files`, each with its list."""
    return [Found(file, item) for file in files for item in file.list.items]


def _on_one_list(found: Sequence[Found]) -> bool:
    return len({each.file.path for each in found}) == 1


def no_item(missing: tuple[str, ...], file: ListFile | None) -> str:
    """The sentence for names that fit no item, with the open items to choose from."""
    names = ", ".join(map(repr, missing))
    if file is None:
        return f"no item matching {names} on any list"
    return f"no item matching {names} on {file.list.title}. {_open_items(file)}"


def _open_items(file: ListFile) -> str:
    return f"Open items: {'; '.join(item.text for item in file.list.open_items) or '(none)'}"
