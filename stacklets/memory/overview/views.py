"""The views of the memory's pages: which sections each page gets, from which cards.

    overview(graph, "me", audience=frozenset({"marge"}), today=date(2026, 10, 1))
    overview(graph, "topic/topic-camping", audience=..., today=...)
    overview(graph, "nonsense", ...)       # raises NoSuchPage

A view is the address of a page. It starts with the page's kind: `me`,
`family`, `person`, `topic`, `sender`, `documents`, `kind`, `tag`, `senders`,
`everything` or `diary`. Some kinds also say what the page is about:
`person/bart`, `kind/note`, or `kind/note/bart` for the notes Bart's page
counts.

Each kind is one function here. It picks the page's cards and calls the
sections its page shows (`sections.py`), the links and counts (`tally.py`).
The table of views and their sections is in the package's docstring, which is
the contract the pages read.

A page that cannot be shown raises `NoSuchPage`, whatever the reason. The
graph does not hold a person the audience may not read, as it does not hold
one who does not exist. The two look the same, because a 404 must say nothing
about what another person keeps.

**A long list comes in parts.** These pages answer their long list 40 cards at
a time, newest first: `person/<id>`, `topic/<id>`, `sender/<id>`,
`kind/<type>`, `tag/<tag>` and `documents[/<kind>]`. `part` picks which part (1
is the newest). The list adds `part` and `parts` to its `count` and `items`.
The page's other sections stay whole on every part.

Each part is cut from the same filtered graph as the page. A part thus holds
nothing the page could not. A part before the first or after the last is no
page. Neither is a part of a page that shows a few of many things (`me`,
`family`). Each part has one address, and no address shows the same cards
twice.

    overview(graph, "kind/note", audience=..., today=..., part=2)
    # {"cards": {"count": 45, "items": [the 5 oldest], "part": 2, "parts": 2}, ...}
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from math import ceil

from ..aibox import BoxStore
from ..graph import Card, Graph, is_about
from .items import item, listed
from .diary_view import diary_view
from .scope import (KINDS, Person, document_kind, entries, in_topic, own_folder, person_of,
                    sender_of, sent_by, tag_of, topic_of, with_tag)
from .sections import (ListCard, changed, documents, lists_of, open_lists, people, senders, topics,
                       up_next)
from .tally import counts, links
from .timeline import is_month
from .topic_view import apart, topic_view

__all__ = ["NoSuchPage", "overview"]

# How many items a part of a page lists: a page about many things shows a
# few of each; a page of one thing (a topic, a sender, the documents) lists more.
SHORT = 8
LONG = 40


class NoSuchPage(LookupError):
    """The view names no page the audience may see: the API answers 404."""


def overview(graph: Graph, view: str, *, audience: frozenset[str] | None, today: date,
             part: int = 1, boxes: Callable[[], BoxStore] | None = None, language: str = "en") -> dict:
    """The sections of the page `view` names, from the cards of `graph`.

    `graph` holds only what `audience` may read (`load_graph(audience=...)`).
    `audience` says who "me" is and must then be one person. `today` is the
    household's day. "Up next" looks ahead from it, and "what changed" looks
    back. `language` is the household's, for the title of a tag's page.
    `boxes` opens the store of the AI's kept texts, which only the diary's
    month reads.

    Returns the sections as the package's docstring describes them:
    `{"view": view, "today": "2026-10-01", "total": 12, <sections>}`.

    Raises `NoSuchPage` for a view that is no page, or that names something
    the graph does not hold. `part` picks the part of a page of one list. Any
    part but 1 of another page raises `NoSuchPage` too, as a part past the
    list does.

    Example: `overview(graph, "person/bart", ...)` for Marge answers Bart's
    page as she may see it.
    """
    kind, _, about = view.strip("/").partition("/")
    if kind in _LISTS:
        sections = _LISTS[kind](graph, about, audience, today, part)
    elif kind == "tag":
        sections = _tag(graph, about, part, language)
    elif part != 1 or kind not in _VIEWS:
        raise NoSuchPage(f"no page {view!r} part {part}")
    elif kind == "diary":
        sections = _diary(graph, about, audience, today, boxes)
    else:
        sections = _VIEWS[kind](graph, about, audience, today)
    return {"view": view, "today": today.isoformat(), "total": sum(sections["counts"].values()),
            **sections}


# ── The pages ─────────────────────────────────────────────────────────────

def _me(graph: Graph, about: str, audience: frozenset[str] | None, today: date) -> dict:
    """The page of the one person of the audience: "My memory"."""
    if about or audience is None or len(audience) != 1:
        raise NoSuchPage("'me' is the page of exactly one person")
    [slug] = audience
    person = person_of(graph, slug) or Person(slug)
    everything = entries(graph)
    theirs = [c for c in everything if is_about(c, person.id, person.card)]
    return {"person": person.as_json(),
            **_personal(graph, person, theirs, everything, today),
            "topics": topics(graph, everything, person),
            "bookmarks": listed([c for c in theirs if c.type == "bookmark"], SHORT),
            "senders": senders(graph, theirs)}


def _person(graph: Graph, about: str, audience: frozenset[str] | None, today: date, part: int) -> dict:
    """The page of one person, as the audience may see it, with part
    `part` of the cards about them."""
    person = person_of(graph, about) if about else None
    if person is None:
        raise NoSuchPage(f"no person {about!r}")
    everything = entries(graph)
    theirs = [c for c in everything if is_about(c, person.id, person.card)]
    return {"person": person.as_json(), **_personal(graph, person, theirs, everything, today),
            "topics": topics(graph, everything, person),
            "cards": _part(theirs, part)}


def _personal(graph: Graph, person: Person, theirs: list[Card], everything: list[Card],
              today: date) -> dict:
    """What "My memory" and a person's page share: their up next, lists,
    what changed, documents, links and counts.

    The lists tile counts what the lists section shows: their lists by the
    lists' own rule (`ListCard.is_theirs`), with an open item. The
    groceries name no one and are everyone's; a list with every item
    ticked is in neither, only in the menu's count of every list."""
    lists = _their_lists(person, everything)
    return {"up_next": up_next(graph, theirs, lists, today, person=person),
            "lists": open_lists(lists),
            "changed": changed(theirs, today, limit=SHORT),
            "documents": documents(theirs, limit=SHORT),
            "links": links(graph, theirs, leave_out=person.id),
            "counts": counts(_counted(person, theirs, everything))}


def _their_lists(person: Person, everything: list[Card]) -> list[ListCard]:
    """The lists that are `person`'s, by the lists' own rule (`ListCard.is_theirs`)."""
    return [lst for lst in lists_of(everything) if lst.is_theirs(person)]


def _counted(person: Person, theirs: list[Card], everything: list[Card]) -> list[Card]:
    """The cards a person's page counts by type, newest first: the cards
    about them (`theirs`) but their lists, then their lists with an open
    item, as the lists section shows them. The person's kind pages
    (`kind/<type>/<person>`) list the same cards, so a type chip and the
    page it opens agree."""
    shown = [lst.card for lst in _their_lists(person, everything) if lst.parsed.open_items]
    return [c for c in theirs if c.type != "list"] + shown


def _family(graph: Graph, about: str, audience: frozenset[str] | None, today: date) -> dict:
    """The page of the whole family: everything the audience may read."""
    if about:
        raise NoSuchPage(f"no page 'family/{about}'")
    everything = entries(graph)
    lists = lists_of(everything)
    household = [p for c in graph.cards.values() if c.type == "person"
                 if (p := person_of(graph, c.id)) is not None]
    return {"people": people(household, everything),
            "up_next": up_next(graph, everything, lists, today),
            "lists": open_lists(lists),
            "changed": changed(everything, today, limit=SHORT),
            "documents": documents(everything, limit=SHORT),
            "links": links(graph, everything),
            "counts": counts(everything)}


def _topic(graph: Graph, about: str, audience: frozenset[str] | None, today: date, part: int) -> dict:
    """The page of one topic: its cards, part `part` of them, and what
    comes up in them."""
    topic = topic_of(graph, about) if about else None
    if topic is None:
        raise NoSuchPage(f"no topic {about!r}")
    cards, grouped = apart(in_topic(entries(graph), topic))
    return {"topic": {"id": topic.id, "title": topic.title, "owner": own_folder(graph, topic)},
            "up_next": up_next(graph, cards, lists_of(cards), today),
            "cards": _part(cards, part),
            "links": links(graph, cards),
            "counts": counts(cards),
            **topic_view(topic, cards, today, part=part, grouped=grouped)}


def _sender(graph: Graph, about: str, audience: frozenset[str] | None, today: date, part: int) -> dict:
    """The page of one sender: the documents from them, part `part`."""
    sender = sender_of(graph, about) if about else None
    if sender is None:
        raise NoSuchPage(f"no sender {about!r}")
    docs = sent_by(entries(graph), sender)
    kinds = sorted({document_kind(d) for d in docs} - {""})
    return {"sender": {"id": sender.id, "title": sender.title, "kinds": kinds},
            "cards": _part(docs, part),
            "links": links(graph, docs),
            "counts": counts(docs)}


def _documents(graph: Graph, kind: str, audience: frozenset[str] | None, today: date, part: int) -> dict:
    """The documents page, of one kind (`documents/Receipt`) or of all,
    part `part` of their list. A kind the audience has no document of is
    no page, as an unknown topic is not. The kinds' tiles count every
    document on every part."""
    docs = [c for c in entries(graph) if c.type == "document"]
    shown = [d for d in docs if document_kind(d) == kind] if kind else docs
    if kind and not shown:
        raise NoSuchPage(f"no documents of the kind {kind!r}")
    return {"documents": {**documents(docs, kind=kind, limit=0), **_part(shown, part)},
            "senders": senders(graph, docs),
            "links": links(graph, shown),
            "counts": counts(shown)}


def _kind(graph: Graph, about: str, audience: frozenset[str] | None, today: date, part: int) -> dict:
    """The page of one kind of card (`kind/note`): its cards, newest first,
    part `part` of them. `kind/note/marge` narrows it to the cards a
    person's page counts as notes (`_counted`), the page a type chip on
    My memory or a person's page opens.
    A kind the audience has no card of is no page, as a document kind
    with no document is not; nor is a person the graph does not hold."""
    card_type, _, whose = about.partition("/")
    everything = entries(graph)
    if whose:
        everything = _about_person(graph, whose, audience, everything)
    cards = [c for c in everything if c.type == card_type] if card_type in KINDS else []
    if not cards:
        raise NoSuchPage(f"no cards of the kind {card_type!r}")
    return {"cards": _part(cards, part), "links": links(graph, cards), "counts": counts(cards)}


def _tag(graph: Graph, about: str, part: int, language: str) -> dict:
    """The page of one tag (`tag/jazz`): the cards that have it, newest
    first, part `part` of them, with its label in `language`. A tag no card
    of the audience has is no page, and neither is a `Person:` tag."""
    tag = tag_of(graph, about, language)
    cards = with_tag(graph, entries(graph), tag["id"])
    if not cards:
        raise NoSuchPage(f"no cards with the tag {about!r}")
    return {"tag": tag,
            "cards": _part(cards, part), "links": links(graph, cards), "counts": counts(cards)}


def _about_person(graph: Graph, ref: str, audience: frozenset[str] | None,
                  everything: list[Card]) -> list[Card]:
    """The cards the page of the person `ref` counts, newest first. The
    one person of the audience is a person also without a card of their
    own, as on `me`; any other `ref` the graph has no person for is no
    page."""
    person = person_of(graph, ref) or (Person(ref) if audience == frozenset({ref}) else None)
    if person is None:
        raise NoSuchPage(f"no person {ref!r}")
    return _counted(person, [c for c in everything if is_about(c, person.id, person.card)], everything)


def _senders(graph: Graph, about: str, audience: frozenset[str] | None, today: date) -> dict:
    """The page of every sender: each with how many documents it sent.
    Only a sender of a document the audience may read is there, so a
    sender card that sent only another person's own papers is not."""
    if about:
        raise NoSuchPage(f"no page 'senders/{about}'")
    docs = [c for c in entries(graph) if c.type == "document" and c.sender_card]
    return {"senders": senders(graph, docs), "counts": counts(docs)}


def _diary(graph: Graph, about: str, audience: frozenset[str] | None, today: date,
           boxes: Callable[[], BoxStore] | None = None) -> dict:
    """The family diary: one month (`diary/2026-11`, the newest with an entry
    for `diary`), its entries in full, the counts of every month and the
    month's AI box. A name that is no month is no page; a month with no
    entry is one."""
    if about and not is_month(about):
        raise NoSuchPage(f"no diary month {about!r}")
    cards = [c for c in entries(graph) if c.type == "diary"]
    return diary_view(cards, about, boxes)


def _everything(graph: Graph, about: str, audience: frozenset[str] | None, today: date) -> dict:
    """The menu's "Everything": each kind of card the audience has cards
    of, in the order of `KINDS`, with its count, and how many senders
    sent it documents. The counts are those the kinds' pages answer."""
    if about:
        raise NoSuchPage(f"no page 'everything/{about}'")
    everything = entries(graph)
    tally = counts(everything)
    return {"kinds": [{"type": t, "count": tally[t]} for t in KINDS if tally.get(t)],
            "senders": {"count": len(senders(graph, everything))},
            "counts": tally}


# ── A part of a list ──────────────────────────────────────────────────────

def _part(cards: list[Card], part: int) -> dict:
    """Part `part` of `cards` (newest first) as a part that lists items:
    `count` all of them, `items` the `LONG` of this part, `part` and
    `parts`, how many there are. An empty list is one empty part, so its
    page still opens; raises `NoSuchPage` for a part outside 1..parts.

        _part(45 cards, 2)   # {"count": 45, "items": [5 items], "part": 2, "parts": 2}
    """
    parts = max(1, ceil(len(cards) / LONG))
    if not 1 <= part <= parts:
        raise NoSuchPage(f"no part {part} of {parts}")
    start = (part - 1) * LONG
    return {"count": len(cards), "items": [item(c) for c in cards[start:start + LONG]],
            "part": part, "parts": parts}


# The pages of a few of many things, and the pages with a long list of
# cards, whose list comes in parts.
_VIEWS: dict[str, Callable[[Graph, str, frozenset[str] | None, date], dict]] = {
    "me": _me, "family": _family, "senders": _senders, "everything": _everything, "diary": _diary,
}
_LISTS: dict[str, Callable[[Graph, str, frozenset[str] | None, date, int], dict]] = {
    "person": _person, "topic": _topic, "sender": _sender, "documents": _documents, "kind": _kind,
}
