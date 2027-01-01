"""The rules about a list's items that every way to change them shares.

    item_id(milk) == item_id(milk_again)                    # True: one item, written twice
    text = with_marked(text, [milk], "tick", today, path)   # the list with "Milk" ticked
    marked_said("tick", [milk], [bread], "Groceries")       # "ticked off Milk on Groceries; 'Bread' is already ticked"
    choice_names([milk, frozen_milk])                       # ("Milk (Dairy)", "Milk (Freezer)")

Two callers decide which items a name means: the curator's lists API
(`stacklets/memory/lists/`) and `stack.cards.list_pick` for the changes that the
command makes itself. Both take the edit and its words from here, because a copy in each could disagree.
It lives in the framework, because the framework never imports a stacklet.

The list file itself is `stack.lists`. That module must not import this one,
because this one reads and edits a list with it.

Pure: no I/O.
"""

from __future__ import annotations

import hashlib
import re

from ..lists import Item, read_list, remove_item, set_done

__all__ = ["already", "choice_names", "in_reach", "item_id", "marked_said", "nothing_in_reach", "with_marked",
           "without_printed_day", "words"]

# Umlauts and ß spelled out, because "Brötchen" and "Broetchen" are one word.
_TRANSLITERATE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})

# The day `stack memory list show` prints in front of a calendar entry: a
# weekday, the date, and how far away it is in brackets.
_PRINTED_DAY = re.compile(r"^\S+ \S+(?: \S+)? \([^)]*\)\s+")

_SAID = {"tick": "ticked off {} on", "untick": "reopened {} on", "remove": "removed {} from"}


# ── Which item ────────────────────────────────────────────────────────────

def item_id(item: Item) -> str:
    """The handle of an item in one version of its list: made from its text, section, people and due day.

    Two lines with the same handle are one item written twice. Case counts in the section only.
    """
    parts = (item.text.casefold(), item.section, *item.people, item.due)
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:8]


def words(text: str) -> list[str]:
    """The words of `text`, folded: lower case, umlauts spelled out, no punctuation."""
    return re.findall(r"\w+", text.casefold().translate(_TRANSLITERATE))


def without_printed_day(name: str) -> str:
    """`name` without the day that `stack memory list show` prints before a calendar entry.

        without_printed_day("Mon 19 Oct (in 2 days) 17:00 Turnen")    # "17:00 Turnen"
        without_printed_day("Mo 19.10. (in 2 Tagen) 17:00 Turnen")    # "17:00 Turnen"
    """
    return _PRINTED_DAY.sub("", name, count=1)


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

def in_reach(item: Item, verb: str) -> bool:
    """Whether `verb` means `item` first: a ticked item for an untick, an open one for any other verb."""
    return item.done == (verb == "untick")


def nothing_in_reach(verb: str, title: str) -> str:
    """The answer to a change of a whole list that has no item to change."""
    return f"nothing is ticked on {title}; the list is already open" if verb == "untick" \
        else f"nothing is open on {title}"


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


def already(item: Item) -> str:
    """The answer to a change that finds the item in its state already."""
    return f"{item.text!r} is already {'ticked' if item.done else 'open'}"
