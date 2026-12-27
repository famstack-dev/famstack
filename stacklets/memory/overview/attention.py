"""The documents that ask the family to act, the first section of the documents page.

    needs_attention(graph, cards, lists, today)    # {"count": 2, "items": [...]}

Two things ask: a payment reminder, and a letter with an open to-do on a
list. The list says whether the letter is settled, because the to-do is
never written into the document. Ticking the last open to-do takes the
letter out.

A payment reminder asks by its kind, with or without a to-do. It stays when
its to-do is ticked, and then shows its own title and day. It leaves on its
own, because only documents of the last `ATTENTION_DAYS` days are looked at.
"""

from __future__ import annotations

from datetime import date, timedelta

from stack.lists import Item

from ..graph import Card, Graph
from .items import item
from .scope import document_kind, own_date
from .sections import ListCard

__all__ = ["ATTENTION_DAYS", "needs_attention"]

# How far back a document still asks: eight weeks, as in the family wiki.
ATTENTION_DAYS = 56

# The ontology's id of a payment reminder, whatever a language calls it.
_REMINDER = "payment_reminder"


def needs_attention(graph: Graph, cards: list[Card], lists: list[ListCard], today: date, *,
                    limit: int = 20) -> dict:
    """The documents among `cards` that ask the family to act: `count` all
    of them, `items` the first `limit`.

    The soonest due day comes first, a passed one before all. Then come the
    documents without a due day, newest first. A document is there once,
    also with several open to-dos: it shows the one due soonest.

    An item is the document's, with its own `day`. With an open to-do, its
    `title` is the to-do's text and `source` the document's title. `due` is
    there when the to-do has a due day:

        {"id": "document-dentist", "title": "Pay Dr. Wolfe", "source": "Check-up",
         "day": "2026-12-15", "due": "2027-01-06", "kind": "Invoice", ...}
    """
    since = (today - timedelta(days=ATTENTION_DAYS)).isoformat()
    todos = _open_todos(graph, lists)
    found = [_asking(card, todos.get(card.id)) for card in cards
             if card.type == "document" and _day(card) >= since
             and (card.id in todos or _is_reminder(graph, card))]
    found.sort(key=lambda i: i["day"], reverse=True)
    found.sort(key=lambda i: (not i.get("due"), i.get("due", "")))
    return {"count": len(found), "items": found[:limit]}


def _open_todos(graph: Graph, lists: list[ListCard]) -> dict[str, Item]:
    """Each card id an open to-do came from, with its to-do: the one due
    soonest, else the first without a due day."""
    todos: dict[str, Item] = {}
    for todo in (i for lst in lists for i in lst.parsed.open_items):
        for source in filter(None, map(graph.at, todo.sources)):
            known = todos.get(source.id)
            if known is None or (todo.due and (not known.due or todo.due < known.due)):
                todos[source.id] = todo
    return todos


def _is_reminder(graph: Graph, card: Card) -> bool:
    """Whether the document's kind is the payment reminder in any language
    of the ontology, because a card keeps the word it was filed with."""
    kinds = (graph.ontology.resolve_doctype(document_kind(card), lang) for lang in graph.ontology.languages)
    return any(kind.id == _REMINDER for kind in kinds if kind)


def _day(card: Card) -> str:
    """The document's own date, else the day of its first commit.

    Not `Card.day`: without a date that is the day the card was last
    written, so an edit would bring an old reminder back.
    """
    return own_date(card) or (card.changes[-1].day if card.changes else card.day)


def _asking(card: Card, todo: Item | None) -> dict:
    """The document as an item, in the words of its open to-do when it has one."""
    if todo is None:
        return item(card, day=_day(card))
    due = {"due": todo.due} if todo.due else {}
    return item(card, day=_day(card), title=todo.text, source=card.title, **due)
