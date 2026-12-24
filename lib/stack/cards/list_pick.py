"""Which item and which section a change of a list means, when a person names them by words.

    item = item_for(lst, "Milk", "tick")            # the open "Milk"
    section_of(lst, "dairy")                        # "Dairy", the list's own spelling
    has_json_marks("Milk,")                         # True: no name of a list or an item

`stack memory list` names an item by its words, and so does the chat
through it. The list's page names an item by its place instead
(`stacklets/memory/list_edit.py`), and a section by this module.

A tick means an open item. An untick means a ticked one. Every other
change means an open one. When no item is in that state, the first match
is taken. The caller then says that it is already so.

Lines that read the same in text, section, people and due day are one
item written twice. The first of them is changed, because a choice
between equal lines tells a person nothing.
Items that differ are refused with their choices, and nothing is written.

Pure: no I/O.
"""

from __future__ import annotations

import re
from dataclasses import replace

from ..lists import CALENDAR, FamilyList, Item, find

__all__ = ["NotOneItem", "already", "arriving", "has_json_marks", "item_for", "section_named", "section_of"]

# The day `stack memory list show` prints in front of a calendar entry: a
# weekday, the date, and how far away it is in brackets.
_PRINTED_DAY = re.compile(r"^\S+ \S+(?: \S+)? \([^)]*\)\s+")


class NotOneItem(ValueError):
    """A name that means no item or several, or a section the list does not have."""


def item_for(lst: FamilyList, name: str, verb: str) -> Item:
    """The single item `name` means for `verb` (tick, untick, rename, remove, move).

    Raises `NotOneItem` for no match, and for several items that differ.
    """
    matches = _matches(lst, name)
    if not matches:
        open_items = "; ".join(i.text for i in lst.open_items) or "(none)"
        raise NotOneItem(f"no item matching {name!r} on {lst.title}. Open items: {open_items}")
    wanted = [i for i in matches if i.done == (verb == "untick")]
    if not wanted and verb in ("tick", "untick"):
        return matches[0]
    distinct = _distinct(wanted or matches)
    if len(distinct) > 1:
        raise NotOneItem(f"{name!r} matches several items: {'; '.join(_choices(distinct))}. "
                         "Name the item more exactly.")
    return distinct[0]


def has_json_marks(word: str) -> bool:
    """Whether `word` is a piece of JSON, and thus no name of a list or an item.

    A caller that sends a JSON list as text leaves its brackets, quotes and
    commas on the words. A comma inside a word is part of the name.

    >>> [has_json_marks(w) for w in ("[groceries,", "Tabs]", "Tomatoes, sieved", "Milk (oat)")]
    [True, True, False, False]
    """
    word = word.strip()
    return word.startswith(("[", "{")) or word.endswith(("]", "}", ",")) or '"' in word


def already(item: Item) -> str:
    """The answer to a change that finds the item in its state already."""
    return f"{item.text!r} is already {'ticked' if item.done else 'open'}"


def section_of(lst: FamilyList, section: str) -> str:
    """The list's own spelling of `section`, "" for none.

    Raises `NotOneItem` that names the sections when the list has no such section.
    """
    section = " ".join((section or "").split())
    if not section or not lst.sections:
        return section
    if known := section_named(lst, section):
        return known
    raise NotOneItem(f"{lst.title} has no section {section!r}. Sections: {'; '.join(lst.sections)}")


def section_named(lst: FamilyList, name: str) -> str:
    """The list's own spelling of the section `name` names, "" when it names none.

    Whitespace and case do not count: `milchprodukte  & eier` names
    "Milchprodukte & Eier".
    """
    wanted = " ".join((name or "").split()).casefold()
    return next((known for known in lst.sections if known.casefold() == wanted), "") if wanted else ""


def arriving(item: Item, target: FamilyList, asked: str) -> Item:
    """`item` with the section it gets on `target`: the one asked for, else its own.

    Its own section is kept only where `target` has it, or names none. A
    section the other list does not have would be refused there. The item
    then goes above the first heading instead.
    """
    if asked:
        return replace(item, section=asked)
    if not target.sections or item.section.casefold() in {s.casefold() for s in target.sections}:
        return item
    return replace(item, section="")


# ── Naming ────────────────────────────────────────────────────────────────

def _matches(lst: FamilyList, name: str) -> list[Item]:
    """The items `name` means. A calendar entry may be named with the day `show` prints before it."""
    matches = find(lst, name)
    if not matches and lst.kind == CALENDAR:
        # "Mon 19 Oct (in 2 days) 17:00 Turnen", "Mo 19.10. (in 2 Tagen) 17:00 Turnen".
        bare = _PRINTED_DAY.sub("", name, count=1)
        matches = find(lst, bare) if bare != name else matches
    return matches


def _same(item: Item) -> tuple:
    """What makes two lines one item written twice."""
    return item.text.casefold(), item.section, item.people, item.due


def _distinct(items: list[Item]) -> list[Item]:
    """`items` with each item written twice kept once, at its first line."""
    seen: dict[tuple, Item] = {}
    for item in items:
        seen.setdefault(_same(item), item)
    return list(seen.values())


def _choices(items: list[Item]) -> tuple[str, ...]:
    """How the choices read, in the order of the list.

    A text that only one choice has reads alone. A text that several have
    adds where the item sits, its section, people and due day: "Milk (Dairy)".
    """
    texts = [i.text.casefold() for i in items]
    return tuple(_where(i) if texts.count(i.text.casefold()) > 1 else i.text for i in items)


def _where(item: Item) -> str:
    """The item's text with its section, people and due day, to tell it from another of its text."""
    where = [p for p in (item.section, *item.people, item.due) if p]
    return f"{item.text} ({', '.join(where)})" if where else item.text
