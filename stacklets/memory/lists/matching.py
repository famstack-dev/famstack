"""Which items of the lists a name means for a change.

    pool = [Found(groceries, item) for item in groceries.list.items]
    match("Eis", pool, "tick")            # (<Eis am Stiel>,), never the open "Reis"
    match("Milch", pool, "remove")        # (), when the list has only "Buttermilch"

A tick or an untick means the items at the first level that fits (`name_levels.py`). A remove means
only the items with exactly that name, because a removed item is gone. A move does the same.
An add opens a ticked item again by its exact name or by whole words (`bought`).
A handle means its own item and never another one (`match_id`).

Of the items that fit, an untick means the ticked ones. The other actions mean the open ones.
When none of them is in that state, a tick or an untick takes the first. It changes
nothing then. A remove still has to know which one goes.

Pure: no I/O. `changes.py` decides what a request makes of the items.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from stack.list_items import in_reach, item_id, without_printed_day
from stack.lists import CALENDAR, FamilyList, Item, read_list

from .name_levels import first_fits, whole_words

__all__ = ["Found", "ListFile", "bought", "match", "match_every", "match_id"]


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

    @property
    def is_calendar(self) -> bool:
        return self.list.kind == CALENDAR


@dataclass(frozen=True)
class Found:
    """An item, and the list it is on."""

    file: ListFile
    item: Item


def match(name: str, pool: Sequence[Found], action: str) -> tuple[Found, ...]:
    """The items of `pool` that `name` can mean for `action`: none, the one, or several to choose from.

    Lines that read the same on one list are one item written twice. The first counts.
    """
    every = match_every(name, pool, action)
    if every and action in ("tick", "untick") and not in_reach(every[0].item, action):
        return every[:1]
    distinct: dict[tuple[str, str], Found] = {}
    for found in every:
        distinct.setdefault((found.file.path, item_id(found.item)), found)
    return tuple(distinct.values())


def match_every(name: str, pool: Sequence[Found], action: str) -> tuple[Found, ...]:
    """Every item of `pool` that `name` fits: those in reach of `action`, else all of them."""
    fits = _named_exactly(name, pool) if action in ("remove", "move") else first_fits(name, pool, _text)
    bare = without_printed_day(name)
    if action == "move":
        fits = fits or _named_exactly(bare, [found for found in pool if found.file.is_calendar])
        return tuple(found for found in fits if in_reach(found.item, action)) or tuple(fits)
    # A part of a date's name fits for a remove too. The service then leaves the date to the
    # command, which takes a part of a name (`changes.py`).
    if not fits and (bare != name or action == "remove"):
        fits = first_fits(bare, [found for found in pool if found.file.is_calendar], _text)
    return tuple(found for found in fits if in_reach(found.item, action)) or tuple(fits)


def match_id(handle: str, pool: Sequence[Found], action: str) -> tuple[Found, ...]:
    """The lines of `pool` that are the item with this `handle`: those in reach of `action`, else the first.

    An item written twice has one handle, and every line of it in reach counts. With the first line alone, the same
    request sent again would change the second one. The old handle of an edited item fits nothing.
    """
    lines = [found for found in pool if item_id(found.item) == handle]
    return tuple(found for found in lines if in_reach(found.item, action)) or tuple(lines[:1])


def bought(lst: FamilyList, name: str) -> Item | None:
    """The ticked item of `lst` that an add of `name` opens again, None when it needs a new line.

    Only the exact name and whole words count, never a word end or a near spelling: "Milk" does not open
    "Buttermilk" again. A name that fits items that read differently opens none of them, because a guess would put the
    wrong one on the list. Of several lines that read the same, it is the one ticked last. An item that is also open
    is on the list already.
    """
    still_open = {item.text.casefold() for item in lst.items if not item.done}
    fits = whole_words(name, [item for item in lst.items
                              if item.done and item.text.casefold() not in still_open], lambda item: item.text)
    if len({item.text.casefold() for item in fits}) != 1:
        return None
    return max(fits, key=lambda item: item.done_on)


def _named_exactly(name: str, pool: Sequence[Found]) -> list[Found]:
    """The items whose text is `name`. Only the case does not count, so an umlaut stays an umlaut."""
    return [found for found in pool if found.item.text.casefold() == name.casefold()]


def _text(found: Found) -> str:
    return found.item.text
