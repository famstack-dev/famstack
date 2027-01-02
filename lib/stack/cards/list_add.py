"""Where an add puts its items, and what it makes of the list.

    plan = plan_add(["yogurt"], {path: groceries}, archives)     # {path: [Entry("yogurt", "Yogurt", "Dairy", "")]}
    added = with_added(text, plan[path], path=path)
    added.said                                                   # "added Yogurt to Groceries"

An item that the household had before keeps its spelling and its section. Without a named
list, it goes on the list where it was last bought (`stack.lists.known_items`).
An item that is open on the list already stays where it is, unless the add names a section.
It then moves there.

Two callers add items. The curator's lists API (`stacklets/memory/lists/placing.py`) also opens a ticked
item again, and passes its rule as `bought`. `stack memory list` adds the dates, and the items with a day or a person.

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from ..list_items.blocks import move_item
from ..lists import FamilyList, Item, Link, insert_item, known_items, read_list, set_done
from .list_edit import KEPT_OWN
from .list_pick import NotOneItem, section_of

__all__ = ["Added", "Entry", "moved_said", "plan_add", "same_open", "under", "with_added"]


@dataclass(frozen=True)
class Entry:
    """One item that an add puts on a list.

    `spoken` is the name as the caller said it, `name` the household's spelling.
    `section` is where a new item goes: the one asked for, else where the household had it.
    `asked` is the section that the caller named, "" for none. Only that one moves an item that is on
    the list already. A section remembered from the archive never moves anything.
    """

    spoken: str
    name: str
    section: str = ""
    asked: str = ""


@dataclass(frozen=True)
class Added:
    """What an add made of a list: its new `text`, the answer in `said`, and each item it reached.

    `items` has the spoken name, the item as it was (None for a new one) and the item as it is now.
    """

    text: str
    said: str
    items: tuple[tuple[str, Item | None, Item], ...]


# ── Which list, which section ─────────────────────────────────────────────

def plan_add(names: Sequence[str], lists: Mapping[str, FamilyList], archives: Iterable[tuple[str, FamilyList]],
             *, named: str = "", section: str = "", topic: str = "") -> dict[str, list[Entry]]:
    """The entries for each list, by its path, in the order of `names`.

    `lists` are the lists that the items can go on, by path. `archives` pairs the same paths
    with the archived months. `named` is the path of the list that the caller named. Raises `NotOneItem` for
    an item with no known list, and for a section that the list does not have.
    """
    known = known_items([*lists.items(), *archives])
    plan: dict[str, list[Entry]] = {}
    for name in names:
        seen = known.get(name.casefold())
        path = named or (seen.slug if seen else "")
        if path not in lists:
            raise NotOneItem(_which_list(name, list(lists.values()), topic))
        lst = lists[path]
        here = seen if seen and seen.slug == path else None
        asked = section_of(lst, section)
        had = here.section if here and (not lst.sections or here.section in lst.sections) else ""
        plan.setdefault(path, []).append(Entry(name, here.text if here else name, asked or had, asked))
    return plan


def _which_list(name: str, candidates: list[FamilyList], topic: str) -> str:
    """The refusal for an item no list has had: every list it could go on."""
    if not candidates:
        return f"no list names the topic {topic!r}. Start one with `stack memory list create`."
    lists = "; ".join(f"{lst.slug} ({lst.description})" if lst.description else lst.slug for lst in candidates)
    return (f"no list has had {name!r} before; name the list, or start one with "
            f"`stack memory list create <name> --title \"<Title>\"`. Lists: {lists}")


# ── The list after the add ────────────────────────────────────────────────

def with_added(text: str, entries: Sequence[Entry], *, path: str, links: tuple[Link, ...] = (), due: str = "",
               bought: Callable[[FamilyList, str], Item | None] = lambda lst, name: None) -> Added:
    """Add each entry, or move it to the section asked for when it is open here already.

    `bought` finds the ticked item that a name opens again. Without it, a name that
    is not open gets a line of its own. `links` and `due` are for new items only, because an
    item on the list keeps its own people and date.
    """
    items = []
    for entry in entries:
        lst = read_list(text, path=path)
        found = same_open(lst, entry.name) or bought(lst, entry.name)
        if found is None:
            now = Item(entry.name, links=links, due=due, section=entry.section)
            text = insert_item(text, now, path=path)
        else:
            now = replace(found, done=False, done_on="", section=entry.asked or found.section)
            if found.done:
                text = set_done(text, found, done=False, today="", path=path)
            if not under(found, now.section):
                text = move_item(text, found, now.section, path=path)
        items.append((entry.spoken, found, now))
    asked = entries[0].asked if entries else ""
    said = _said(read_list(text, path=path).title, asked, [(was, now) for _, was, now in items],
                 kept_own=bool(links or due))
    return Added(text, said, tuple(items))


def _said(title: str, asked: str, items: Sequence[tuple[Item | None, Item]], *, kept_own: bool) -> str:
    """The answer: the items added, then those that were open here already.

    An item that is open again reads as added, because that is what the person asked for.
    """
    added = [now.text for was, now in items if was is None or was.done]
    here = [was for was, _ in items if was is not None and not was.done]
    said = [f"added {'; '.join(added)} to {title}"] if added else []
    if here and not asked:
        said += [f"{item.text!r} is already on {title}" for item in here]
    elif here:
        said.append(moved_said(title, asked, [item.text for item in here if not under(item, asked)],
                               [item.text for item in here if under(item, asked)]))
        # The agent relays the answer. It must not read as if the people and the date
        # were written on an item that was already there.
        said += [KEPT_OWN] if kept_own else []
    return "; ".join(said)


def moved_said(title: str, section: str, moved: list[str], already: list[str]) -> str:
    """The answer for items moved to `section` of the list `title`, and for those that were there already."""
    said = [f"moved {'; '.join(moved)} to section {section} on {title}"] if moved else []
    return "; ".join(said + [f"{name!r} is already under {section} on {title}" for name in already])


def same_open(lst: FamilyList, name: str) -> Item | None:
    """The open item on `lst` with exactly this name, in any case. "Eggs" is not "Brown eggs"."""
    return next((item for item in lst.items if not item.done and item.text.casefold() == name.casefold()), None)


def under(item: Item, section: str) -> bool:
    """Whether `item` is under the heading `section`."""
    return item.section.casefold() == section.casefold()
