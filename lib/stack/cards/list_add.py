"""What an add does to a list, and which other lists still hold its items.

    text, said = add_entries(text, lst, [Entry("Eggs", "Dairy", "")], (), "", path)
    # said: "added Eggs to Market"
    for other in open_elsewhere(lists, market, ["Eggs", "Apples"]):
        print(other.hint)
    # Eggs; Apples: still open on Groceries. If wanted only on Market, run:
    # stack memory list move groceries Eggs Apples --to market

An add changes one list and removes nothing from another, because a command
deletes only what its caller names. Thus "I get the eggs at the market"
said as an add leaves the eggs on two lists, and two people buy them. The
answer to the add names the other list and the exact `move`, and the caller
decides. The caller passes the lists its audience may read. A list outside
them is never named.

A move brings items to a list too. It shares the rules for an item that is
there already (`same_on`, `under`) and their wording (`moved_said`).

Pure: no I/O.
"""

from __future__ import annotations

import shlex
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from ..lists import CALENDAR, FamilyList, Item, insert_item, move_item, read_list
from .list_edit import KEPT_OWN

__all__ = ["Entry", "OpenElsewhere", "add_entries", "moved_said", "open_elsewhere", "same_on", "under"]


# ── Adding to one list ───────────────────────────────────────────────────

class Entry(NamedTuple):
    """One item an `add` puts on a list.

    `section` is where a new item goes: the one asked for, else where the
    household had it. `asked` is the section the caller named, "" for
    none. Only `asked` moves an item already on the list. A section
    remembered from the archive never moves anything.
    """

    name: str
    section: str
    asked: str


def add_entries(text: str, lst: FamilyList, entries: list[Entry],
                links: tuple, due: str, path: str) -> tuple[str, str]:
    """Add each entry, or move it to the section asked for when it is already open here.

    Gives the list's new text and the sentence that says what happened. An
    item moved keeps its people and date. The `links` and the `due` given
    are for new items only.
    """
    added, moved, already, placed = [], [], [], []
    for entry in entries:
        there = same_on(lst, Item(entry.name))
        if there and entry.asked and not under(there, entry.asked):
            text = move_item(text, there, entry.asked, path=path)
            moved.append(entry.name)
        elif there:
            (placed if entry.asked else already).append(entry.name)
            continue
        else:
            text = insert_item(text, Item(entry.name, links=links, due=due, section=entry.section),
                               path=path)
            added.append(entry.name)
        lst = read_list(text, path=path)
    section = entries[0].asked if entries else ""
    said = [f"added {'; '.join(added)} to {lst.title}"] if added else []
    if moved or placed:
        said.append(moved_said(lst.title, section, moved, placed))
    if (moved or placed) and (links or due):
        # The agent relays the answer. It must not read as if the people
        # and the date were written on an item that was already there.
        said.append(KEPT_OWN)
    said += [f"{name!r} is already on {lst.title}" for name in already]
    return text, "; ".join(said)


# ── The other lists ──────────────────────────────────────────────────────

class OpenElsewhere(NamedTuple):
    """The items open on one other list, and the command line that moves them.

        OpenElsewhere("groceries", "Groceries", ("Eggs",), "Market",
                      "stack memory list move groceries Eggs --to market")
    """

    slug: str
    title: str
    items: tuple[str, ...]
    wanted_on: str
    move: str

    @property
    def hint(self) -> str:
        """What the caller reads after the add. It is conditional, because a
        household can want an item on two lists."""
        return (f"{'; '.join(self.items)}: still open on {self.title}. "
                f"If wanted only on {self.wanted_on}, run: {self.move}")


def open_elsewhere(lists: Iterable[FamilyList], target: FamilyList,
                   names: Sequence[str]) -> list[OpenElsewhere]:
    """Each list but `target` with one of `names` open, in the order of `lists`.

    A name matches the whole item, in any case: "Eggs" is not "Free-range
    eggs". A ticked item is done and stays out. Calendars stay out on both
    sides, because an appointment is no copy of the task with its name.
    """
    if target.kind == CALENDAR:
        return []
    wanted = {name.casefold() for name in names}
    found = []
    for lst in lists:
        if lst.slug == target.slug or lst.kind == CALENDAR:
            continue
        items = tuple(dict.fromkeys(i.text for i in lst.open_items if i.text.casefold() in wanted))
        if items:
            move = shlex.join(["stack", "memory", "list", "move", lst.slug, *items,
                               "--to", target.slug])
            found.append(OpenElsewhere(lst.slug, lst.title, items, target.title, move))
    return found


# ── An item that is there already ────────────────────────────────────────

def same_on(lst: FamilyList, item: Item) -> Item | None:
    """The item on `lst` that is `item` again: the same name, open or ticked alike.

    Exact and tick-aware, unlike `find`: "Eier" is not "Bio-Eier", and a
    ticked "Eier" is not the open one a move or an add brings.
    """
    return next((i for i in lst.items
                 if i.text.casefold() == item.text.casefold() and i.done == item.done), None)


def under(item: Item, section: str) -> bool:
    """Whether `item` sits under the heading `section` already."""
    return item.section.casefold() == section.casefold()


def moved_said(title: str, section: str, moved: list[str], already: list[str]) -> str:
    """The answer for items moved to `section` of the list `title`, and those already there."""
    said = [f"moved {'; '.join(moved)} to section {section} on {title}"] if moved else []
    said += [f"{name!r} is already under {section} on {title}" for name in already]
    return "; ".join(said)
