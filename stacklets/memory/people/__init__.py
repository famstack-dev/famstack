"""Everyone the memory has a person card for, as `GET /people` names them to every reader.

    everyone(graph, shared_bucket="family")
    # [{"id": "person-homer", "title": "Homer Simpson", "person_page": "homer", ...,
    #   "meta": {"aliases": ["Dad"], "account": "homer", "description": "..."}}, ...]

No person card is private. Its folder never hides the person, because every
room has to know who a name means.
This module is the one owner of that rule. Every other read keeps the
audience rule (`stack.cards.audience`), also the read of a person card's text.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from stack.cards import card_id_from, is_view

from ..graph import Card, Graph, person_slug

__all__ = ["everyone"]


def everyone(graph: Graph, *, shared_bucket: str) -> list[dict]:
    """Each person once, those of the shared folder first.

    `graph` is the admin's graph, because a graph for an audience holds no card of another person's folder.
    A card in somebody's own folder can be of a person who is listed already.
    It is left out, because a name that fits two cards is ambiguous to every reader.
    A page that an older release compiled is no card and names nobody.
    """
    def in_shared(card: Card) -> bool:
        return card.path.startswith(f"{shared_bucket}/")

    cards = [c for c in graph.cards.values() if c.type == "person" and not is_view(c.meta)]
    cards.sort(key=lambda c: (not in_shared(c), c.path))
    people: list[dict] = []
    listed: set[str] = set()
    for card in cards:
        ids = _ids(card)
        if in_shared(card) or not ids & listed:
            people.append(_line(card))
            listed |= ids
    return people


def _ids(card: Card) -> set[str]:
    """What names the person of `card`: the card id, the id of their page and the name of the file.

    Two cards of one person do not share all three. A second card has a numbered
    card id, a file made by hand has none, and only one of them may know the account.
    `about.md` names nobody, because every person's folder can have one.
    """
    return {_card_id(card), person_slug(card), PurePosixPath(card.path).stem} - {"about"}


def _card_id(card: Card) -> str:
    """The id in the card, because the graph names the second file of an id by its path."""
    return card_id_from(card.meta) or card.name


def _line(card: Card) -> dict:
    """A person as every reader may see them: who they are, and their profile as `meta`.

    SAFETY: the card comes from the admin's graph. Its text, its media and the
    number of its links would tell of private cards, so they are not in the line.
    """
    return {"id": _card_id(card), "name": card.name, "type": card.type, "title": card.title, "path": card.path,
            "person_page": person_slug(card), "meta": _profile(card.meta)}


def _profile(meta: dict) -> dict:
    """The other names, the chat account and the short description, each only when the card has it."""
    aliases = meta.get("aliases")
    profile = {"aliases": [str(a) for a in aliases if a] if isinstance(aliases, list) else [],
               "account": str(meta.get("account") or ""),
               "description": str(meta.get("description") or "")}
    return {field: value for field, value in profile.items() if value}
