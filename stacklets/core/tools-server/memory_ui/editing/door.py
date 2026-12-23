"""The rules of the card door: who may change which card, and with what.

A page changes a card through core's tools server, which holds the memory's
write token. These rules decide what that token is used for. They are pure
and import nothing of the memory stacklet. They are tested on their own for that
reason. A reader sees every refusal in one file:

    editor_for(who, "homer", card, shared_bucket="family")   # "lisa" on Lisa's phone, "homer" on the Mac
    kind_refusal(card, FIELDS)                     # None, or a Refusal
    fields_problem({"fields": {"tags": ["a"]}})    # "", or the sentence that says what is wrong

The editor comes from the paired device (`devices.Who`). It never comes
from a header, because any browser can send one. A person's own folder is
theirs alone, also on the Mac, which reads every card. The page and the
route ask the same `editor_for`.
"""

from __future__ import annotations

from dataclasses import dataclass

from stack.cards.record import KEEPS_CHANGES

from browser_checks import origin_names

__all__ = ["FIELDS", "ITEMS", "Refusal", "device_editor", "editor_for", "kind_refusal", "takes_changes", "fields_problem",
           "items_problem", "same_origin"]

# What a request changes: a card's fields, or the items of a list.
FIELDS, ITEMS = "fields", "items"
# The card types each kind of change takes: fields of a record that keeps
# its changes, and the items of a list.
_TYPES = {FIELDS: {kind for kind, kept in KEEPS_CHANGES.items() if kept}, ITEMS: {"list"}}
# The fields a person changes on a page: the card's title, the people it is
# about (`persons`) and its tags.
EDITABLE = ("title", "persons", "tags")
ITEM_OPS = ("tick", "untick", "rename", "add")


@dataclass(frozen=True)
class Refusal:
    """Why a change is not passed on: the HTTP status and the sentence a page shows."""

    status: int
    message: str


def editor_for(who, admin: str, card: dict, *, shared_bucket: str) -> str | None:
    """The person whose change of `card` the device `who` makes, or None when it changes nothing there.

    That is the person of a device paired as a person, or the family's
    `admin` on the Mac. A household device or a request the gate did not
    know has no editor. The card's folder must be the shared one or the
    editor's own. That holds on the Mac too, although its reads cover
    every card. `card` is the memory's answer to a read of it.

        editor_for(Who("person", "lisa"), "", {"path": "family/notes/a.md"}, shared_bucket="family")  # "lisa"
        editor_for(MAC, "homer", {"path": "lisa/notes/a.md"}, shared_bucket="family")                # None
    """
    editor = device_editor(who, admin)
    bucket = str(card.get("path") or "").partition("/")[0].lower()
    if not editor or bucket not in (shared_bucket.lower(), editor.lower()):
        return None
    return editor


def device_editor(who, admin: str) -> str:
    """The person the device `who` changes cards as, "" when it changes none.

    The half of `editor_for` that needs no card. A device without an editor
    is refused before its body is checked and its card is read, so it learns
    nothing about either.

        device_editor(Who("household", ""), "homer")   # ""
    """
    # SAFETY: only the gate's verdict decides who changes a card.
    return who.person if who.kind == "person" and who.person else admin if who.kind == "mac" else ""


def kind_refusal(card: dict, what: str) -> Refusal | None:
    """None when `card` takes the change `what` (`FIELDS`, `ITEMS`), else the 409 that says it does not."""
    return None if card.get("type") in _TYPES[what] else Refusal(409, "This card cannot be edited yet.")


def takes_changes(card: dict) -> bool:
    """Whether `card` takes any change of a page: of its fields or of its items."""
    return any(kind_refusal(card, what) is None for what in (FIELDS, ITEMS))


def fields_problem(patch: object) -> str:
    """What is wrong with a page's patch of fields, "" when it is fine: it
    changes `title`, `persons` and `tags` only, at least one.

        fields_problem({"fields": {"tags": ["a"]}})     # ""
        fields_problem({"fields": {"date": "2026-01-01"}})   # "A page changes only title, persons, tags."
    """
    fields = patch.get("fields") if isinstance(patch, dict) and set(patch) == {"fields"} else None
    allowed = f"A page changes only {', '.join(EDITABLE)}."
    if not isinstance(fields, dict) or not fields or set(fields) - set(EDITABLE):
        return allowed
    for name, value in fields.items():
        if name == "title" and not isinstance(value, str):
            return "The title is text."
        if name != "title" and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            return f"{name.capitalize()} is a list of names."
    return ""


def items_problem(body: object) -> str:
    """What is wrong with a page's change of a list item, "" when it is fine."""
    if not isinstance(body, dict) or body.get("op") not in ITEM_OPS or not str(body.get("text") or "").strip():
        return f"A page ticks, unticks, renames or adds an item: op is one of {', '.join(ITEM_OPS)}."
    return ""


def same_origin(headers) -> bool:
    """Whether the browser says the request comes from a page of this server.

    A browser on HTTPS or on the Mac's own address sends `Sec-Fetch-Site`,
    and it must be `same-origin`. A browser on plain HTTP on the home
    network sends no `Sec-Fetch-*` header, because the page is not a secure
    context. It sends the page's `Origin` with every change, and that must
    name this server. A request with neither is refused, because a browser
    always sends one of them with a change.

        same_origin({"sec-fetch-site": "same-origin"})                                    # True
        same_origin({"origin": "http://192.168.1.20:42000", "host": "192.168.1.20:42000"}) # True
        same_origin({"host": "192.168.1.20:42000"})                                       # False
    """
    site = headers.get("sec-fetch-site")
    if site is not None:
        return site.lower() == "same-origin"
    origin = headers.get("origin")
    return origin is not None and origin_names(origin, headers.get("host", ""))
