"""The JSON of the lists API: a request read from it, a list and an answer written as it.

    request = request_from({"action": "tick", "list": "groceries", "items": ["Milk"]})
    view_of(groceries)            # {"list": "groceries", "title": "Groceries", "kind": "todo", "sections": [...]}
    answer_of(outcome)            # {"action": "tick", "changes": [...], "said": "...", "after": [...]}

`changes.py` decides with its own types and knows no field names. It never imports
this module, because this one needs those types.

Pure: no I/O. `routes.py` reads the requests and writes the answers with it.
"""

from __future__ import annotations

from collections.abc import Sequence

from stack.links import go_page
from stack.list_items import choice_names, item_id
from stack.lists import CALENDAR, FamilyList, Item, read_list

from .changes import Edit, Outcome, Reached
from .matching import Found
from .request import ChangeRequest, bad_request

__all__ = ["answer_of", "request_from", "view_of"]

# The fields of a request, and what each takes.
_FIELDS = {"action": str, "list": str, "words": list, "items": list, "all": bool, "except": list,
           "section": str, "topic": str, "to_list": str}
_TAKES = {str: "a text", list: "a list of texts", bool: "true or false"}
# The fields that each action takes, next to `action`, `list`, `words` and `items`.
_ACTIONS = {"add": ("section", "topic"), "move": ("section", "to_list"),
            "tick": ("all", "except"), "untick": ("all", "except"), "remove": ()}


# ── The request ───────────────────────────────────────────────────────────

def request_from(body: object) -> ChangeRequest:
    """The request in the JSON body of `POST /lists/changes`. Raises `Problem` for a field that does not fit.

    SAFETY: an unknown field is refused, never left out. A `private` tick
    without that field would change the family's calendar. A request that could
    mean a whole list by mistake is refused too (`_check_everything`).
    """
    if not isinstance(body, dict):
        raise bad_request("a change is a JSON object with `action` and `items`")
    for name, value in body.items():
        if name not in _FIELDS:
            raise bad_request(f"there is no field `{name}` in a change of a list")
        if not isinstance(value, _FIELDS[name]) or \
                (isinstance(value, list) and not all(isinstance(text, str) for text in value)):
            raise bad_request(f"`{name}` does not fit: it takes {_TAKES[_FIELDS[name]]}")
    action = body.get("action")
    if action not in _ACTIONS:
        raise bad_request(f"`action` must be one of {', '.join(_ACTIONS)}, not {action!r}")
    for name in ("all", "except", "section", "topic", "to_list"):
        if body.get(name) and name not in _ACTIONS[action]:
            raise bad_request(f"{'an' if action == 'add' else 'a'} {action} takes no `{name}`")
    if body.get("words") and (body.get("list") or body.get("items")):
        raise bad_request("`words` takes the place of `list` and `items`")
    _check_everything(body)
    return ChangeRequest(action, _text(body, "list"), _texts(body.get("items")), _texts(body.get("words")),
                         body.get("all", False), _texts(body.get("except")), section=_text(body, "section"),
                         topic=_text(body, "topic"), to_list=_text(body, "to_list"))


def _check_everything(body: dict) -> None:
    """Refuse an empty text next to `all`, because the other texts alone could mean the whole list."""
    every, excepted = body.get("all"), body.get("except")
    texts = [body.get("list") or "-", *(body.get("items") or ()), *(body.get("words") or ()), *(excepted or ())]
    if every and not all(text.strip() for text in texts):
        raise bad_request("an item is an empty text, and `all` could then mean the whole list")


def _text(body: dict, name: str) -> str:
    """The text of a field on one line, "" when it is left out."""
    return " ".join(body.get(name, "").split())


def _texts(value: object) -> tuple[str, ...]:
    """The texts of a list field, each on one line, without the empty ones."""
    given = value if isinstance(value, list) else []
    return tuple(text for each in given if (text := " ".join(str(each).split())))


# ── A list ────────────────────────────────────────────────────────────────

def view_of(lst: FamilyList, *, days: frozenset[str] | None = None) -> dict:
    """A list as data, the answer to `GET /lists/<name>`: its sections in order, with their open and ticked items.

    `days` keeps only the entries of a calendar on these days.
    """
    items = [item for item in lst.items if days is None or item.due in days]
    sections = dict.fromkeys([*lst.sections, *(item.section for item in items)])
    return {"list": lst.slug, "title": lst.title, "kind": lst.kind, "sections": [
        {"section": section,
         "open": [_shown(i) for i in items if i.section == section and not i.done],
         "ticked": [_shown(i) for i in items if i.section == section and i.done]}
        for section in sections]}


def _shown(item: Item) -> dict:
    """An item as data. A field that says nothing is left out."""
    fields = {"name": item.text, "people": list(item.people), "due": item.due, "on": item.done_on}
    return {name: value for name, value in fields.items() if value}


# ── The answer to a change ────────────────────────────────────────────────

def answer_of(outcome: Outcome, *, pending: Sequence[str] = ()) -> dict:
    """The answer to `POST /lists/changes`. `pending` are the paths that Forgejo does not have yet.

    `changes` is the record of each item. `after` is the record of each list that
    a name reached, in the order of the edits. `without_section` has the new items that are under no heading
    of a list with sections. An empty field is left out.
    """
    fields = {
        "changes": [_change(edit, each) for edit in outcome.edits for each in edit.reached],
        "ambiguous": {name: _choices(found) for name, found in outcome.ambiguous.items()},
        "not_found": list(outcome.not_found),
        "said": "\n".join(filter(None, [*(edit.said for edit in outcome.edits), outcome.said])),
        "without_section": [each for edit in outcome.edits if (each := _without_section(edit))]
        if outcome.request.action == "add" else [],
        "pending": bool(pending),
        "after": [_after(edit, pending=edit.file.path in pending) for edit in outcome.edits],
    }
    return {"action": outcome.request.action, **{name: value for name, value in fields.items() if value}}


def _change(edit: Edit, reached: Reached) -> dict:
    """What happened to one item. `named` is the spoken name when the item reads otherwise.

    `from_section` is the section that an item left for another one of its list. Such an item did change, also when it
    was open and still is.
    """
    was, now = reached.was, reached.now
    item = now or was
    assert item, "a name reaches an item that is or was on the list"
    left = was is not None and now is not None and was.section != now.section
    return {"item": item.text, "list": edit.file.list.slug, "section": item.section,
            "was": _state(was), "now": _state(now),
            **({"from_section": was.section} if was and left else {}),
            **({"reason": "already"} if _state(was) == _state(now) and not left else {}),
            **({"named": reached.name} if reached.name != item.text else {})}


def _state(item: Item | None) -> str:
    """"none" is an item that is not on the list."""
    return "none" if item is None else "ticked" if item.done else "open"


def _without_section(edit: Edit) -> dict:
    """The new items of a list with sections that are under none, and the sections to choose from."""
    lst = edit.file.list
    items = [each.now.text for each in edit.reached if each.was is None and each.now and not each.now.section]
    return {"list": lst.slug, "items": items, "sections": lst.sections} if items and lst.sections else {}


def _choices(found: tuple[Found, ...]) -> list[dict]:
    """The items an unclear name fits. `label` tells apart the choices that read the same."""
    labels = choice_names([each.item for each in found])
    return [{"name": each.item.text, "list": each.file.list.slug, "section": each.item.section,
             "id": item_id(each.item), **({"label": label} if label != each.item.text else {})}
            for each, label in zip(found, labels)]


def _after(edit: Edit, *, pending: bool) -> dict:
    """The list after its edit, with the words for a person. `page` is the list's page below `/go`.

    `path` tells two lists of the same name apart. `changed` is False when nothing was written.
    `said` is "" for the other list of a move, because the first list tells the whole move.
    A calendar shows only the days that the change touched, because it can be long.
    """
    path = edit.file.path
    days = frozenset(item.due for each in edit.reached for item in (each.was, each.now) if item) if edit.file.list.kind == CALENDAR else None
    return {**view_of(read_list(edit.text, path=path), days=days), "path": path, "page": go_page(path),
            "said": edit.said, "changed": edit.changed, "pending": pending}
