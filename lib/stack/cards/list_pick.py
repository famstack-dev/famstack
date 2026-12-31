"""Which item and which section a change of a list means, and the tick, untick or remove of those items.

    item = item_for(lst, "Milk", "tick")            # the open "Milk"
    section_of(lst, "dairy")                        # "Dairy", the list's own spelling
    marked = mark(text, "tick", ["Milk", "Yogurt"], every=False, today="2026-12-27", path=path)
    marked.said, marked.unclear                     # "ticked off Milk on Groceries", ["'Yogurt' matches ..."]

`stack memory list` names an item by its words, and so does the chat
through it. The list's page names an item by its place instead
(`stacklets/memory/list_edit.py`), and a section by this module.

A tick means an open item. An untick means a ticked one. Every other
change means an open one. When no item is in that state, the first match
is taken. The caller then says that it is already so.

Lines that read the same in text, section, people and due day are one
item written twice. The first of them is changed, because a choice
between equal lines tells a person nothing.
Items that differ are refused with their choices (`SeveralItems`).
With `every`, `mark` takes all the items a name fits instead.

`mark` changes the clear names of a tick or an untick and returns the unclear ones.
One unclear name in a long call would otherwise hold back every other item.
A remove with an unclear name raises and changes nothing, because a removed item is gone.

The curator's lists API (`stacklets/memory/lists/`) decides a tick that names
its items. It has its own rule for the names. It shares the edit (`with_marked`)
and the wording (`marked_said`, `choice_names`) with this module.

Pure: no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ..lists import CALENDAR, FamilyList, Item, find, read_list, remove_item, set_done

__all__ = ["Marked", "NotOneItem", "SeveralItems", "already", "arriving", "choice_names", "item_for",
           "mark", "marked_said", "section_named", "section_of", "with_marked", "without_printed_day"]

# The day `stack memory list show` prints in front of a calendar entry: a
# weekday, the date, and how far away it is in brackets.
_PRINTED_DAY = re.compile(r"^\S+ \S+(?: \S+)? \([^)]*\)\s+")

_SAID = {"tick": "ticked off {} on", "untick": "reopened {} on", "remove": "removed {} from"}


class NotOneItem(ValueError):
    """A name that means no item or several, or a section the list does not have."""


class SeveralItems(NotOneItem):
    """A name that fits several items that differ. The message quotes each one, to copy.

    For a tick or an untick it ends with the command for "all of them".
    Without it, a caller can only ask the same question again. A remove
    gets no such hint, because a removed item is gone.
    """

    def __init__(self, name: str, choices: tuple[str, ...], verb: str):
        # The agent reads this sentence to ask the person (`_SEVERAL` in `toolbox/changes.py`).
        # Its `change_list` tool rewrites the `--all` hint (`_with_fields` in `household/lists.py`).
        # Both files are in `stacklets/agent/familiar/`. The clients of the lists API word a tick
        # alike: `household/list_ticks.py` there, and `stacklets/memory/cli/_list_tick.py`. Change all together.
        quoted = "; ".join(f'"{choice}"' for choice in choices)
        every = f" If every one is meant, add --all to {verb} every one." \
            if verb in ("tick", "untick") else ""
        super().__init__(f"{name!r} matches several items: {quoted}. Name the item more exactly.{every}")


def item_for(lst: FamilyList, name: str, verb: str) -> Item:
    """The single item `name` means for `verb` (tick, untick, rename, remove, move).

    Raises `NotOneItem` for no match, and `SeveralItems` for several items that differ.
    """
    items = items_for(lst, name, verb)
    if verb in ("tick", "untick") and not _in_reach(items[0], verb):
        return items[0]
    distinct = _distinct(items)
    if len(distinct) > 1:
        raise SeveralItems(name, choice_names(distinct), verb)
    return distinct[0]


def items_for(lst: FamilyList, name: str, verb: str) -> list[Item]:
    """Every item `name` fits: those `verb` can change, else all of them.

    Never empty: raises `NotOneItem` when the name fits no item.
    """
    matches = _matches(lst, name)
    if not matches:
        open_items = "; ".join(i.text for i in lst.open_items) or "(none)"
        raise NotOneItem(f"no item matching {name!r} on {lst.title}. Open items: {open_items}")
    return [i for i in matches if _in_reach(i, verb)] or matches


def items_in_reach(lst: FamilyList, verb: str) -> list[Item]:
    """Every item `verb` can change: the ticked ones for an untick, else the open ones."""
    return [i for i in lst.items if _in_reach(i, verb)]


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

def _in_reach(item: Item, verb: str) -> bool:
    """Whether `verb` can change `item`: an untick means a ticked item, any other verb an open one."""
    return item.done == (verb == "untick")


def _matches(lst: FamilyList, name: str) -> list[Item]:
    """The items `name` means. A calendar entry may be named with the day `show` prints before it."""
    matches = find(lst, name)
    if not matches and lst.kind == CALENDAR and (bare := without_printed_day(name)) != name:
        matches = find(lst, bare)
    return matches


def without_printed_day(name: str) -> str:
    """`name` without the day that `stack memory list show` prints before a calendar entry.

        without_printed_day("Mon 19 Oct (in 2 days) 17:00 Turnen")    # "17:00 Turnen"
        without_printed_day("Mo 19.10. (in 2 Tagen) 17:00 Turnen")    # "17:00 Turnen"
    """
    return _PRINTED_DAY.sub("", name, count=1)


def _same(item: Item) -> tuple:
    """What makes two lines one item written twice."""
    return item.text.casefold(), item.section, item.people, item.due


def _distinct(items: list[Item]) -> list[Item]:
    """`items` with each item written twice kept once, at its first line."""
    seen: dict[tuple, Item] = {}
    for item in items:
        seen.setdefault(_same(item), item)
    return list(seen.values())


def choice_names(items: list[Item]) -> tuple[str, ...]:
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


# ── Tick, untick, remove ─────────────────────────────────────────────────

@dataclass(frozen=True)
class Marked:
    """What `mark` did to a list: its new `text` and the answer in `said`.

    `unclear` holds one message for each unclear name. `said` is "" when
    every name was unclear. The text is then unchanged.
    """

    text: str
    said: str
    unclear: list[str]


def mark(text: str, verb: str, names: list[str], *, every: bool, today: str, path: str) -> Marked:
    """`text` with the named items ticked, reopened or removed (`verb`: tick, untick, remove).

    With `every`, each name means all the items it fits. Without names it
    means every item the verb can change. Raises `NotOneItem` for a name
    that fits no item, and for an unclear name in a remove.
    """
    lst = read_list(text, path=path)
    if every and not names:
        items = items_in_reach(lst, verb)
        if not items:
            nothing = "nothing is ticked on {}; the list is already open" if verb == "untick" \
                else "nothing is open on {}"
            return Marked(text, nothing.format(lst.title), [])
        return Marked(with_marked(text, items, verb, today, path), marked_said(verb, items, [], lst.title), [])

    changed: list[Item] = []
    unchanged: list[Item] = []
    unclear: dict[str, None] = {}  # in order, a name given twice once
    for name in names:
        current = read_list(text, path=path)
        try:
            items = items_for(current, name, verb) if every else [item_for(current, name, verb)]
        except SeveralItems as e:
            if verb == "remove":
                raise
            unclear[str(e)] = None
            continue
        if verb != "remove" and items[0].done == (verb == "tick"):
            unchanged += items
            continue
        text = with_marked(text, items, verb, today, path)
        changed += items
    return Marked(text, marked_said(verb, changed, unchanged, lst.title), list(unclear))


def with_marked(text: str, items: list[Item], verb: str, today: str, path: str) -> str:
    """`text` with `verb` done on `items`, which were read from it.

    The last item goes first, because a removed line moves the lines below it.
    Each item is read again by its place, because an edit can move its line.
    """
    places = [n for n, item in enumerate(read_list(text, path=path).items) if item in items]
    for place in reversed(places):
        item = read_list(text, path=path).items[place]
        text = remove_item(text, item) if verb == "remove" else \
            set_done(text, item, done=verb == "tick", today=today, path=path)
    return text


def marked_said(verb: str, changed: list[Item], unchanged: list[Item], title: str) -> str:
    """The answer: the items changed, then those that were in that state already."""
    said = [f"{_SAID[verb].format('; '.join(i.text for i in changed))} {title}"] if changed else []
    return "; ".join(said + [already(item) for item in unchanged])
