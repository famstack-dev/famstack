"""One card as a line on a page of the memory: the overview's item.

    item(card)
    # {"id": "document-receipt", "type": "document", "title": "Groceries receipt",
    #  "day": "2026-09-05", "persons": ["Mom", "grampa"],
    #  "person_pages": {"Mom": "marge", "grampa": ""},
    #  "kind": "Receipt", "sender": "Kwik-E-Mart", "sender_page": "correspondent-kwik-e-mart"}
    listed(cards, limit=8)       # {"count": 31, "items": [the first 8]}
    part_of(cards, 2)            # {"count": 45, "items": [5 items], "part": 2, "parts": 2}

Every section names a card this way. A page can then link any line to the
card viewer (`/card/<id>`) and draw its icon from `type` without asking
again. The fields a page shows beside the title come with it: the
kind and sender of a document, the address of a bookmark.

**Where a name leads is the graph's answer, never the page's.** Each name
in `persons` comes with the id of the person's page (`person_pages`). A
document's sender comes with its card's id (`sender_page`). The graph
resolved both when it linked the card (`Card.person_pages`,
`Card.sender_card`). An alias opens its person. A person whose card the
audience may not read opens nothing ("").

A page links a name only by these
ids, because it must open what the graph links.
"""

from __future__ import annotations

from math import ceil

from ..graph import Card
from .scope import document_kind, sender_name

__all__ = ["NoSuchPage", "item", "listed", "part_of"]

# How many cards one part of a page's long list holds.
LONG = 40


class NoSuchPage(LookupError):
    """The view names no page the audience may see: the API answers 404."""


def item(card: Card, **extra: object) -> dict:
    """`card` as an item: `id`, `type`, `title`, `day`, `persons` with
    their `person_pages`, the fields its type shows, then `extra`.

    A document adds `kind`, `sender` and `sender_page`, a bookmark
    `resource`. A field the card does not have is left out, never "".
    """
    out: dict = {"id": card.id, "type": card.type, "title": card.title, "day": card.day,
                 "persons": list(card.persons), "person_pages": dict(card.person_pages)}
    if card.type == "document":
        out |= _present(kind=document_kind(card), sender=sender_name(card),
                        sender_page=card.sender_card)
    if card.type == "bookmark":
        out |= _present(resource=str(card.meta.get("resource") or ""))
    return out | extra


def listed(cards: list[Card], limit: int) -> dict:
    """A part of a page that lists cards: how many there are, and the first
    `limit` of them as items, in the order given."""
    return {"count": len(cards), "items": [item(c) for c in cards[:limit]]}


def part_of(cards: list[Card], part: int) -> dict:
    """Part `part` of `cards` (newest first) as a part that lists items.

    `count` is how many cards there are in all. `items` holds the up to
    `LONG` cards of this part. `parts` is how many parts there are. An empty list is one empty part,
    because its page still opens. Raises `NoSuchPage` for a part outside
    1..parts.

        part_of(45 cards, 2)   # {"count": 45, "items": [5 items], "part": 2, "parts": 2}
    """
    parts = max(1, ceil(len(cards) / LONG))
    if not 1 <= part <= parts:
        raise NoSuchPage(f"no part {part} of {parts}")
    start = (part - 1) * LONG
    return {"count": len(cards), "items": [item(c) for c in cards[start:start + LONG]],
            "part": part, "parts": parts}


def _present(**fields: str) -> dict:
    return {k: v for k, v in fields.items() if v}
