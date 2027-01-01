"""What `stack memory list show` prints: every list, or the items of one under their sections.

    print_lists([groceries, packing], topic="")          # "groceries: Groceries, 2 open"
    print_list(path, groceries, show_all=False)          # "## Fridge", "- [ ] Milk  (Marge, due 2027-01-03)"

The lists come from the lists API (`reads.py`), or from the vault for a calendar (`list.py`).
Both are printed here, and each function returns the answer as data.

The lines are read by programs too. The agent finds the open and the ticked items in them
(`stacklets/agent/familiar/household/`), and a text room shows them whole.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from stack import clock

from .own_calendar import Shown

__all__ = ["print_list", "print_lists"]

# The kinds that are printed in their own way, as a list's file and the lists API name them.
_TODO, _CALENDAR = "todo", "calendar"


class Item(Protocol):
    """What is printed of an item: a `reads.ReadItem`, or a calendar's `stack.lists.Item`."""

    @property
    def text(self) -> str: ...
    @property
    def done(self) -> bool: ...
    @property
    def section(self) -> str: ...
    @property
    def people(self) -> tuple[str, ...]: ...
    @property
    def called(self) -> tuple[str, ...]: ...
    @property
    def sources(self) -> tuple[str, ...]: ...
    @property
    def due(self) -> str: ...
    @property
    def done_on(self) -> str: ...


class List(Protocol):
    """What is printed of a list: a `reads.ReadList`, or a calendar's `stack.lists.FamilyList`."""

    @property
    def slug(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def description(self) -> str: ...
    @property
    def topics(self) -> list[str]: ...
    @property
    def items(self) -> Sequence[Item]: ...
    @property
    def open_items(self) -> Sequence[Item]: ...


def print_lists(lists: Sequence[List], *, topic: str = "") -> dict:
    """Print every list with its open items counted.

    `topic` keeps only the lists whose `topics:` name it. The agent's brief
    asks which lists belong to a topic room this way.
    """
    kept = [lst for lst in lists if not topic or topic in lst.topics]
    if not kept:
        print(f"No list belongs to the topic {topic!r}." if topic else
              "No lists yet. Start one with `stack memory list create`.")
    for lst in kept:
        about = f"  ({lst.description})" if lst.description else ""
        kind = f" ({lst.kind})" if lst.kind != _TODO else ""
        print(f"{lst.slug}: {lst.title}{kind}, {len(lst.open_items)} open{about}")
    return {"lists": [{"slug": x.slug, "title": x.title, "description": x.description,
                       "kind": x.kind, "topics": x.topics, "open": len(x.open_items)}
                      for x in kept]}


def print_list(path: str, lst: List, *, show_all: bool, days: int | None = None, language: str = "",
               own: Shown | None = None, history: Sequence[Item] | None = None,
               history_days: int | None = None) -> dict:
    """Print the items of the list at `path`, the ticked ones too with `show_all`.

    A calendar's entries carry their weekday and how far away they are.
    Both are worked out here, because a model that counts weekdays itself
    gets some wrong. `days` keeps the entries from today on that fall
    within that many days.

    `own` is the listener's own calendar (`own_calendar.shown_to`). Its entries are
    shown by day among the family calendar's. A person who asks what is
    planned means both. Each is marked `private`. The mark tells the agent
    which dates are theirs alone.
    The family calendar's count stays its own.

    `history` holds the items ticked in the last `history_days` days. They are printed
    after the list, because most of them are no longer on it.
    """
    items = lst.items if show_all else lst.open_items
    mine = (own.list.items if show_all else own.list.open_items) \
        if own and own.list is not None and lst.kind == _CALENDAR else []
    if mine:
        items = sorted([*items, *mine], key=lambda i: i.due or "9999-99-99")
    private_ids = {id(i) for i in mine}
    when = {}
    if lst.kind == _CALENDAR:
        today = clock.today()
        when = {id(i): _when(i.due, today, language) for i in items if i.due}
        if days is not None:
            items = [i for i in items if id(i) in when and 0 <= when[id(i)]["in_days"] < days]
    done = len(lst.items) - len(lst.open_items)
    print(f"{lst.title} ({path}): {len(lst.open_items)} open, {done} done")
    if mine and own and own.list is not None:
        print(f"{own.list.title} ({own.path}): {len(own.list.open_items)} open, "
              "private: only you see them, marked (private)")
    if own and own.hint:
        print(own.hint)
    section = ""
    for item in items:
        if item.section != section:
            section = item.section
            print(f"## {section}")
        print(_describe(item, when.get(id(item))) + ("  (private)" if id(item) in private_ids else ""))
    answer = {"slug": lst.slug, "path": path, "title": lst.title, "open": len(lst.open_items),
              "items": [{**_as_dict(i), **when.get(id(i), {}),
                         **({"private": True} if id(i) in private_ids else {})} for i in items]}
    if own and (own.list is not None or own.hint):
        answer["own"] = {"path": own.path, "hint": own.hint,
                         "open": len(own.list.open_items) if own.list is not None else 0}
    if history is not None and history_days is not None:
        answer["history"] = _print_history(history, history_days)
    return answer


def _print_history(history: Sequence[Item], days: int) -> list[dict]:
    """Print the items ticked in the last `days` days, newest first."""
    period = "the last day" if days == 1 else f"the last {days} days"
    print(f"Ticked in {period}:" if history else f"Nothing was ticked in {period}.")
    for item in history:
        print(_describe(item))
    return [_as_dict(item) for item in history]


# ── One item ──────────────────────────────────────────────────────────────

# A calendar entry's day as the household says it: "Fr 25.12. (in 3 Tagen)".
_DAY_WORDS = {
    "de": {"weekdays": ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"), "date": "{d.day:02}.{d.month:02}.",
           "today": "heute", "tomorrow": "morgen", "yesterday": "gestern",
           "ahead": "in {n} Tagen", "ago": "vor {n} Tagen"},
    "en": {"weekdays": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), "date": "{d.day} {month}",
           "today": "today", "tomorrow": "tomorrow", "yesterday": "yesterday",
           "ahead": "in {n} days", "ago": "{n} days ago"},
}
_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _when(due: str, today: date, language: str) -> dict:
    """The weekday, the day as written, and the distance from `today` of `due`."""
    words = _DAY_WORDS.get((language or "").strip().lower()[:2], _DAY_WORDS["en"])
    day = date.fromisoformat(due)
    n = (day - today).days
    relative = {0: words["today"], 1: words["tomorrow"], -1: words["yesterday"]}.get(n) or \
        (words["ahead"] if n > 0 else words["ago"]).format(n=abs(n))
    written = words["date"].format(d=day, month=_MONTHS_EN[day.month - 1])
    weekday = words["weekdays"][day.weekday()]
    return {"weekday": weekday, "day": f"{weekday} {written} ({relative})", "in_days": n}


def _describe(item: Item, when: dict | None = None) -> str:
    """An item as a person reads it: the box, the text, who and when.

    A calendar entry leads with its day (`when`), the way a calendar reads.
    """
    extra = list(item.called)
    if when:
        tail = f"  ({', '.join(extra)})" if extra else ""
        return f"- [{'x' if item.done else ' '}] {when['day']} {item.text}{tail}"
    if item.due:
        extra.append(f"due {item.due}")
    if item.done_on:
        extra.append(f"ticked {item.done_on}")
    tail = f"  ({', '.join(extra)})" if extra else ""
    return f"- [{'x' if item.done else ' '}] {item.text}{tail}"


def _as_dict(item: Item) -> dict:
    return {"text": item.text, "done": item.done, "section": item.section,
            "people": list(item.people), "sources": list(item.sources),
            "due": item.due, "done_on": item.done_on}
