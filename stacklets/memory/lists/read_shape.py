"""The JSON of a read of the lists: the days of history asked for, every list, and one list.

    history_from("history=14")    # 14
    overview_of(overview)         # {"lists": [{"list": "groceries", "open": ["Milk"], ...}], "sync": {...}}
    read_of(shown)                # {"list": "groceries", "title": "Groceries", "sections": [...], "history": [...]}

The answer to a change shows its lists with `view_of` too (`shape.py`).

Pure: no I/O. `routes.py` reads the requests and writes the answers with it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import parse_qs

from stack.lists import FamilyList, Item

from ..cards import Sync
from .matching import ListFile
from .reads import Overview, Shown
from .request import bad_request

__all__ = ["history_from", "item_of", "overview_of", "read_of", "view_of"]

# The days of a history. Four digits keep the first day a date.
_DAYS = re.compile(r"[1-9][0-9]{0,3}")


def history_from(query: str) -> int | None:
    """The days of history that the query of `GET /lists/<name>` asks for, None for no history.

    Raises `Problem` for any other query. Without the refusal, the answer would be to another question.
    """
    asked = parse_qs(query, keep_blank_values=True)
    if unknown := [name for name in asked if name != "history"]:
        raise bad_request(f"there is no `{unknown[0]}` in a read of a list")
    if "history" not in asked:
        return None
    if len(asked["history"]) > 1 or not _DAYS.fullmatch(asked["history"][0]):
        raise bad_request("`history` takes a number of days from 1 to 9999")
    return int(asked["history"][0])


# ── The lists ─────────────────────────────────────────────────────────────

def overview_of(overview: Overview) -> dict:
    """The answer to `GET /lists`: each list with the names of its open items."""
    return {"lists": [{**_head(file), "sections": file.list.sections,
                       "open": [item.text for item in file.list.open_items]} for file in overview.files],
            "sync": _state(overview.sync)}


def read_of(shown: Shown) -> dict:
    """The answer to `GET /lists/<name>`. It has `history` only when the request asked for it.

    The items are sorted into sections, open before ticked. `line` keeps their order in the file.
    """
    history = {} if shown.history is None else {
        "history": [{**_whole(item), "section": item.section} for item in shown.history]}
    return {**_head(shown.file), **view_of(shown.file.list, lambda item: {**_whole(item), "line": item.line}),
            **history, "sync": _state(shown.sync)}


def _head(file: ListFile) -> dict:
    """What a list is, without its items. `path` tells two lists of the same name apart."""
    lst = file.list
    return {"list": lst.slug, "title": lst.title, "kind": lst.kind, "path": file.path,
            "description": lst.description, "topics": lst.topics}


def _state(sync: Sync) -> dict:
    """How the clone stood against Forgejo when it was read, in the words of `POST /sync`."""
    return {"state": sync.state, "detail": sync.detail}


def _whole(item: Item) -> dict:
    """An item with all that its line says: also the people by name, and the records it came from."""
    links = {"called": list(item.called), "sources": list(item.sources)}
    return {**item_of(item), **{name: value for name, value in links.items() if value}}


def view_of(lst: FamilyList, as_data: Callable[[Item], dict], *, days: frozenset[str] | None = None) -> dict:
    """A list as data: its sections in order, with their open and ticked items, each made by `as_data`.

    `days` keeps only the entries of a calendar on these days.
    """
    items = [item for item in lst.items if days is None or item.due in days]
    sections = dict.fromkeys([*lst.sections, *(item.section for item in items)])
    return {"list": lst.slug, "title": lst.title, "kind": lst.kind, "sections": [
        {"section": section,
         "open": [as_data(i) for i in items if i.section == section and not i.done],
         "ticked": [as_data(i) for i in items if i.section == section and i.done]}
        for section in sections]}


def item_of(item: Item) -> dict:
    """An item as data. A field that says nothing is left out, but never `name`.

    A checkbox without words is an item too. Its `name` is "".
    """
    fields = {"people": list(item.people), "due": item.due, "on": item.done_on}
    return {"name": item.text, **{name: value for name, value in fields.items() if value}}
