"""What a tap on a list's page changes: tick, untick, rename or add one item.

    plan = items_plan(text, "family/lists/groceries.md", {"op": "tick", "index": 1, "text": "Milk"},
                      today="2026-12-20", same_version=True)
    plan.text     # the list with its second item, "Milk", ticked on 2026-12-20
    plan.said     # "ticked off Milk on Groceries", the words of the commit (`change_subject`)

The card endpoint (`card_edit.py`) reads the file and commits. This module
decides what the change makes of the list text, with no I/O. It calls
`stack.lists` for every edit of a line and never edits lines itself.

The page names an item by its place in the list it read (`index`, from 0)
and its words (`text`). On the version the page read, the place is the
item. On a newer version, the item at that place is taken only when it
still reads the same. Otherwise the answer is 412, and the page reads the
list again. The chat and the command name items by their words
(`stack.cards.list_pick`).

A tick of an item that is ticked already changes nothing. An add of an
item that is open already is refused. The page would otherwise draw an
item the list does not hold.

Runs in the curator's container, as `card_edit` does.
"""

from __future__ import annotations

from dataclasses import dataclass

from stack import clock
from stack.cards.list_edit import KIND, change_subject
from stack.cards.list_pick import NotOneItem, already, section_of
from stack.frontmatter import parse
from stack.lists import FamilyList, Item, insert_item, read_list, rename_item, set_done

from .cards import CardChanged, CardInvalid, CardStore, CloneMissing, Put, Refused, StoreError

__all__ = ["ItemsPlan", "ItemsRefused", "change_items", "items_plan"]


@dataclass(frozen=True)
class ItemsPlan:
    """What the change makes of the list: its new ``text`` and what it ``said``.
    A change that changes nothing keeps the text and says why."""

    text: str
    said: str
    changed: bool = True


class ItemsRefused(ValueError):
    """A change the list cannot take. ``status`` is the HTTP answer."""

    def __init__(self, message: str, *, status: int = 422):
        super().__init__(message)
        self.status = status


def change_items(store: CardStore, card_id: str, actor: str, body: dict,
                 version: str) -> tuple[str, str, str, bool]:
    """Commit the change `body`, made on the list's `version`, as `actor` to the list `card_id`.

    Returns (path, text, version, written) of the list now. The change is
    made on the newest version (`items_plan` says when its item still
    holds). A commit that loses a race to another is made again once, on
    the newest. A change that changes nothing makes no commit, and
    `written` is False. Raises `ItemsRefused` for everything the list or
    the store refuses.
    """
    for _attempt in range(2):
        card = store.card(card_id)
        if card is None:
            raise ItemsRefused(f"no card {card_id!r}", status=404)
        if parse(card.text).get("type") != "list":
            raise ItemsRefused("This card cannot be edited yet.", status=409)
        # The family's day, as a tick in the chat or on the command line
        # writes it: a tick after midnight belongs to the new day.
        plan = items_plan(card.text, card.path, body, today=clock.today().isoformat(),
                          same_version=card.version == version)
        if not plan.changed:
            return card.path, card.text, card.version, False
        title, said = change_subject(actor, card.path, plan.said)
        try:
            store.commit([Put(card.path, plan.text, base=card.version)], by=actor, kind=KIND,
                         title=title, body=said)
        except CardChanged:
            continue
        except CloneMissing as e:
            raise ItemsRefused(str(e), status=503) from e
        except (CardInvalid, Refused) as e:
            raise ItemsRefused(str(e)) from e
        except StoreError as e:
            raise ItemsRefused(str(e), status=500) from e
        written = store.read(card.path)
        return card.path, plan.text, written.version if written else "", True
    raise ItemsRefused("the list changed twice while this change was made; read it again", status=412)


def items_plan(text: str, path: str, body: dict, *, today: str, same_version: bool) -> ItemsPlan:
    """The plan for the change `body` asks of the list `text` at `path`, on the day `today`.

    `body` is `{"op": "tick" | "untick" | "rename", "index": 1, "text": "Milk", "to": ...}`
    or `{"op": "add", "text": "Butter", "section": "Dairy"}`. `same_version`
    says whether `text` is the version the page read. Raises `ItemsRefused`
    for a change the list cannot take, 412 when the item moved.
    """
    lst = read_list(text, path=path)
    op, words = str(body.get("op") or ""), " ".join(str(body.get("text") or "").split())
    if not words:
        raise ItemsRefused("name the item")
    if op == "add":
        return _add(text, lst, words, str(body.get("section") or ""), path)
    if op not in ("tick", "untick", "rename"):
        raise ItemsRefused(f"{op!r} is no change of a list item: tick, untick, rename or add")
    item = _item_at(lst, body.get("index"), words, same_version)
    if op == "rename":
        return _rename(text, lst, item, " ".join(str(body.get("to") or "").split()), path)
    return _tick(text, lst, item, done=op == "tick", today=today, path=path)


def _item_at(lst: FamilyList, index: object, words: str, same_version: bool) -> Item:
    """The item at `index`: on the version the page read, the item there; on a newer one, only when it reads `words`."""
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        raise ItemsRefused("name the item by its place in the list, from 0")
    if index < len(lst.items) and (same_version or lst.items[index].text == words):
        return lst.items[index]
    if same_version:
        raise ItemsRefused(f"{lst.title} has no item at place {index}")
    raise ItemsRefused("the list changed since it was read; read it again", status=412)


# ── The four changes ──────────────────────────────────────────────────────

def _tick(text: str, lst: FamilyList, item: Item, *, done: bool, today: str, path: str) -> ItemsPlan:
    """Tick `item`, or open it again."""
    if item.done == done:
        return ItemsPlan(text, already(item), changed=False)
    verb = "ticked off {} on" if done else "reopened {} on"
    return ItemsPlan(set_done(text, item, done=done, today=today, path=path),
                     f"{verb.format(item.text)} {lst.title}")


def _rename(text: str, lst: FamilyList, item: Item, new: str, path: str) -> ItemsPlan:
    """Change the words of `item`; its section, people, due day and tick stay."""
    if not new:
        raise ItemsRefused("say what the item reads as now")
    if new == item.text:
        return ItemsPlan(text, f"{item.text!r} reads so already", changed=False)
    return ItemsPlan(rename_item(text, item, new, path=path), f"changed {item.text} to {new} on {lst.title}")


def _add(text: str, lst: FamilyList, name: str, section: str, path: str) -> ItemsPlan:
    """Add `name` as an open item at the end of `section`."""
    if any(not i.done and i.text.casefold() == name.casefold() for i in lst.items):
        raise ItemsRefused(f"{name} is already on {lst.title}.", status=409)
    try:
        section = section_of(lst, section)
    except NotOneItem as e:
        raise ItemsRefused(str(e)) from e
    return ItemsPlan(insert_item(text, Item(name, section=section), path=path),
                     f"added {name} to {lst.title}")
