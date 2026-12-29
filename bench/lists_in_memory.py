"""The family's lists in memory, behind the two calls of the design `list_api`.

    core = Lists({"groceries": {"Kühlregal": ["Milch", "Pizza Teig"]}})
    core.change({"action": "tick", "items": ["Teig"]}).answer["done"]      # ["Pizza Teig"]

`bench/designs/list_api.py` offers the calls to the model. The answers are
data. The answer to a change holds the changed lists whole.

A name does not have to be exact. The core takes a part of a name, a typo or
a plural when one item fits. When several fit, it changes none of them and
names them. The model can use an item's id in place of its name.
"""

from __future__ import annotations

import contextlib
import difflib
import itertools
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

__all__ = ["PREFERS", "Change", "Lists", "entries_of", "flag_of", "names_of", "text_of"]

# The least similarity of a typo or a plural ("Bananne", "Kiwis") to an item's name.
SIMILAR = 0.8

# Which items a name means first, for each action.
PREFERS = {"add": "open", "tick": "open", "untick": "ticked", "remove": "any", "move": "open"}


# ── The core in memory ────────────────────────────────────────────────────

@dataclass
class Item:
    """An item of a list. `ticked` is the day it was ticked, "" for an open one."""

    id: str
    name: str
    section: str | None = None
    ticked: str = ""


@dataclass
class ItemList:
    """A list: its title, its sections in order, and its items."""

    title: str
    sections: list[str]
    items: list[Item]


@dataclass
class Match:
    """What a name means: one item and its list, or several that fit, or nothing."""

    list: str = ""
    item: Item | None = None
    exact: bool = False
    several: tuple[tuple[str, Item], ...] = ()


class Change:
    """One `change_list` call at work: its answer so far, and the items it reached and missed.

        change = core.change({"action": "tick", "items": ["Milch"]})
        change.answer["done"], change.reached      # ["Milch"], {"groceries": ["Milch"]}
    """

    def __init__(self, action: str):
        self.answer: dict = {"action": action}
        # The items that now are as the call asked, by list.
        self.reached: dict[str, list[str]] = {}
        # The names it could not act on.
        self.missed: list[str] = []
        self.touched: set[str] = set()

    def says(self, key: str, entry) -> None:
        """Add `entry` to the answer's list `key`."""
        self.answer.setdefault(key, []).append(entry)

    def reach(self, slug: str, item: Item) -> None:
        self.reached.setdefault(slug, []).append(item.name)
        self.touched.add(slug)

    def miss(self, name: str) -> None:
        self.missed.append(name)
        self.says("not_found", name)


class Lists:
    """The lists in memory, with the two calls of the API.

        core = Lists({"groceries": {"Kühlregal": ["Milch"]}})
        core.show("groceries")["sections"][0]["open"]      # [{"id": "g1", "name": "Milch"}]
        core.change({"action": "tick", "items": ["g1"]}).answer["done"]      # ["Milch"]

    The section "" of the seed holds the items without a section.
    """

    def __init__(self, seed: Mapping[str, Mapping[str, list[str]]]):
        self._numbers = itertools.count(1)
        self.lists = {slug: ItemList(slug.capitalize(), [name for name in sections if name], [
            self._item(slug, name, section or None) for section, names in sections.items() for name in names])
            for slug, sections in seed.items()}

    def show(self, slug: str) -> dict:
        """One list whole, or every list with its open items when `slug` is empty."""
        if not slug:
            return {"lists": [{"list": name, "title": shown.title, "sections": shown.sections,
                               "open": [i.name for i in shown.items if not i.ticked]}
                              for name, shown in self.lists.items()]}
        return self._view(slug) if slug in self.lists else self._no_list(slug)

    def change(self, fields: dict) -> Change:
        """Run a call. Its `answer` holds what changed, then the changed lists whole (`after`)."""
        action, slug, to_list = (text_of(fields, name) for name in ("action", "list", "to_list"))
        change = Change(action)
        if error := self._refusal(action, slug, to_list, fields):
            change.answer = error
            return change
        slugs = [slug] if slug else list(self.lists)
        if action == "tick" and flag_of(fields, "all"):
            self._tick_all(change, slugs, names_of(fields.get("except")))
        else:
            for entry in entries_of(fields):
                self._change_one(change, action, slugs, entry, fields)
        change.answer["after"] = [self._view(name) for name in sorted(change.touched)]
        return change

    def _refusal(self, action: str, slug: str, to_list: str, fields: dict) -> dict | None:
        """The answer to a call that cannot run, None for one that can."""
        if action not in PREFERS:
            return {"error": "unknown_action", "action": action}
        if unknown := next((name for name in (slug, to_list) if name and name not in self.lists), ""):
            return self._no_list(unknown)
        if action == "add" and not slug:
            return {"error": "add_needs_list", "lists": list(self.lists)}
        sections = [text_of(fields, "to_section"), *(section for _, section in entries_of(fields))]
        if action == "move" and not to_list and not any(sections):
            return {"error": "move_needs_to_list_or_to_section"}
        if not entries_of(fields) and not (action == "tick" and flag_of(fields, "all")):
            return {"error": "no_items"}
        return None

    # ── The actions ──

    def _tick_all(self, change: Change, slugs: list[str], left_open: list[str]) -> None:
        """Tick every open item but those in `left_open`. The answer names the ones it did not find."""
        kept = set()
        for name in left_open:
            match = self.match(name, slugs, "open")
            if match.item:
                kept.add(match.item.id)
            else:
                change.miss(name)
        for slug in slugs:
            for item in self.lists[slug].items:
                if not item.ticked and item.id not in kept:
                    self._tick(change, slug, item)

    def _change_one(self, change: Change, action: str, slugs: list[str], entry: tuple[str, str],
                    fields: dict) -> None:
        name, section = entry
        match = self.match(name, slugs, PREFERS[action])
        if match.several:
            return self._unclear(change, name, match)
        if match.item and not match.exact:
            change.answer.setdefault("matched", {})[name] = match.item.name
        new_section = flag_of(fields, "new_section")
        if action == "add":
            return self._add(change, slugs[0], name, section or text_of(fields, "section"),
                             match.item, new_section)
        slug, item = match.list, match.item
        if item is None:
            return self._unclear(change, name, match)
        if action == "tick":
            self._tick(change, slug, item)
        elif action == "untick":
            change.says("done" if item.ticked else "already", item.name)
            item.ticked = ""
            change.reach(slug, item)
        elif action == "remove":
            self.lists[slug].items.remove(item)
            change.says("done", item.name)
            change.reach(slug, item)
        else:
            self._move(change, slug, item, text_of(fields, "to_list") or slug,
                       section or text_of(fields, "to_section"), new_section)

    def _tick(self, change: Change, slug: str, item: Item) -> None:
        change.says("already" if item.ticked else "done", item.name)
        item.ticked = item.ticked or datetime.now(timezone.utc).date().isoformat()
        change.reach(slug, item)

    def _add(self, change: Change, slug: str, name: str, section: str, item: Item | None,
             new_section: bool) -> None:
        """Put a new item on the list, or a ticked one back. An open one can only change its section."""
        if item and not item.ticked and section in ("", item.section):
            change.says("already", item.name)
            return change.reach(slug, item)
        if not self._has_section(change, name, slug, section, new_section):
            return None
        if item is None:
            item = self._item(slug, name, section or None)
            self.lists[slug].items.append(item)
            change.says("done", {"item": name, "section": item.section})
            self._hints(change, slug, item)
        elif item.ticked:
            item.ticked, item.section = "", section or item.section
            change.says("reopened", {"item": item.name, "section": item.section})
        else:
            item.section = section
            change.says("moved", {"item": item.name, "to_section": section})
        return change.reach(slug, item)

    def _hints(self, change: Change, slug: str, item: Item) -> None:
        """What the model should know of a new item: it has no section, or is open elsewhere."""
        if not item.section and self.lists[slug].sections:
            change.answer.setdefault("without_section", {"items": [], "sections": self.lists[slug].sections})[
                "items"].append(item.name)
        other = self.match(item.name, [name for name in self.lists if name != slug], "open")
        if other.item and not other.item.ticked:
            change.says("also_open_on", {"item": other.item.name, "list": other.list})

    def _move(self, change: Change, slug: str, item: Item, to: str, section: str, new_section: bool) -> None:
        if not self._has_section(change, item.name, to, section, new_section):
            return
        if to != slug:
            self.lists[slug].items.remove(item)
            self.lists[to].items.append(item)
            change.touched.add(to)
        item.section = section or None
        change.says("done", {"item": item.name, "from_list": slug, "to_list": to, "to_section": item.section})
        change.reach(slug, item)

    def _has_section(self, change: Change, name: str, slug: str, section: str, new: bool) -> bool:
        """Whether the item `name` can go into `section`, which is made when `new` says so."""
        sections = self.lists[slug].sections
        if section and section not in sections:
            if not new:
                change.missed.append(name)
                change.says("no_section", {"section": section, "list": slug, "sections": sections})
                return False
            sections.append(section)
            change.says("new_sections", section)
        return True

    # ── Finding an item ──

    def match(self, name: str, slugs: Iterable[str], prefer: str) -> Match:
        """What `name` means on the lists `slugs`: an id, the exact name, a part of it, then a similar one.

        `prefer` ("open", "ticked" or "any") says which items count first.
        """
        everywhere = [(slug, item) for slug, shown in self.lists.items() for item in shown.items]
        if by_id := next((found for found in everywhere if found[1].id == name), None):
            return Match(*by_id, exact=True)
        pool = [(slug, item) for slug, item in everywhere if slug in slugs]
        first = [found for found in pool if prefer == ("ticked" if found[1].ticked else "open")]
        for group in (first, pool):
            exact = [found for found in group if _key(found[1].name) == _key(name)]
            if len(exact) == 1:
                return Match(*exact[0], exact=True)
            near = _near(_key(name), group)
            if len(near) == 1:
                return Match(*near[0])
            if near:
                return Match(several=tuple(near))
        return Match()

    def _unclear(self, change: Change, name: str, match: Match) -> None:
        if not match.several:
            return change.miss(name)
        change.answer.setdefault("ambiguous", {})[name] = [
            {"id": item.id, "name": item.name, "list": slug} for slug, item in match.several]

    # ── What an answer shows ──

    def _view(self, slug: str) -> dict:
        shown = self.lists[slug]
        without = [None] if any(item.section is None for item in shown.items) else []
        return {"list": slug, "title": shown.title, "sections": [
            {"section": section,
             "open": [{"id": i.id, "name": i.name} for i in shown.items
                      if i.section == section and not i.ticked],
             "ticked": [{"id": i.id, "name": i.name, "on": i.ticked} for i in shown.items
                        if i.section == section and i.ticked]}
            for section in [*shown.sections, *without]]}

    def _no_list(self, slug: str) -> dict:
        return {"error": "no_list", "list": slug, "lists": list(self.lists)}

    def _item(self, slug: str, name: str, section: str | None) -> Item:
        return Item(f"{slug[0]}{next(self._numbers)}", name, section)


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _near(key: str, group: list[tuple[str, Item]]) -> list[tuple[str, Item]]:
    """The items whose name holds `key` or is held by it, else the most similar ones."""
    if len(key) >= 3 and (parts := [found for found in group
                                    if key in _key(found[1].name) or _key(found[1].name) in key]):
        return parts
    if len(key) < 4:
        return []

    def similarity(item: Item) -> float:
        name = _key(item.name)
        return max(difflib.SequenceMatcher(None, key, part).ratio() for part in (name, *name.split()))

    scored = [(similarity(found[1]), found) for found in group]
    best = max((score for score, _ in scored), default=0)
    return [found for score, found in scored if score == best >= SIMILAR]


# ── A call's fields ───────────────────────────────────────────────────────

def text_of(fields: Mapping, name: str) -> str:
    """A field's text on one line, "" when it is left out."""
    return " ".join(str(fields.get(name) or "").split())


def flag_of(fields: Mapping, name: str) -> bool:
    """A model also writes a flag as text, and "false" is not true."""
    return str(fields.get(name)).strip().lower() == "true"


def names_of(value) -> list[str]:
    """The names in a field that holds texts."""
    return [name for name, _ in entries_of({"items": value})]


def entries_of(fields: Mapping) -> list[tuple[str, str]]:
    """The named items as (id or name, own section). An entry without a name is left out."""
    given = fields.get("items") or []
    if isinstance(given, str) and given.lstrip().startswith("["):  # a model writes the array as text
        with contextlib.suppress(ValueError):
            given = json.loads(given)
    entries = [entry if isinstance(entry, dict) else {"name": entry}
               for entry in (given if isinstance(given, list) else [given])]
    named = [(text_of(entry, "id") or text_of(entry, "name"), text_of(entry, "section")) for entry in entries]
    return [entry for entry in named if entry[0]]
