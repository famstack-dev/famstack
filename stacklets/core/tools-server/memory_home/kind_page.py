"""The pages that list cards: one kind of card, or one tag, newest first.

The menu's "Everything" opens `/memory/kind/<type>` for each kind of card but
the documents. The page is drawn from the memory's overview of that kind
(`/overview/kind/<type>`):

    title, sheet = kind_page.sheet(answer, context, card_type="note")
    title, sheet = kind_page.sheet(answer, context, card_type="note", person="marge")

A type chip on My memory or a person's page opens the page narrowed to that
person (`/memory/kind/note/marge`). It lists the cards that the chip counted.
The person's name is beside the count and links to their page.

The page names the kind under "Everything" and counts the cards the device may
read, as the menu does. It lists 40 cards at a time, each a row to its card's
page. "Newer" and "Older" lead to the other parts (`paging`). It ends with the
people, topics and senders the cards name. The documents keep their own page
(`documents_page`), which shows them by kind of document.

A tag's page is the same drawing with the tag as its title. The chip of a
tag that names no topic card opens it (`/memory/tag/<tag>`), and the memory's
`/overview/tag/<tag>` answers it with the tag's label:

    title, sheet = kind_page.tag_sheet(answer, context)

Pure: no I/O.
"""

from __future__ import annotations

from html import escape

from memory_home import addresses, sections
from memory_home.frame import page_head
from memory_home.items import Context, person_name
from memory_home.paging import pager
from memory_home.words import counted, words

__all__ = ["sheet", "tag_sheet"]


def sheet(answer: dict, context: Context, *, card_type: str, person: str = "") -> tuple[str, str]:
    """(the browser tab's title, the page's sheet) for the overview
    `answer` of the kind `card_type` ("note"), narrowed to the cards of
    `person` when one is named. The title is the kind's name as the menu
    says it ("Notes").

        sheet({"cards": {"count": 2, "items": [...]}, "links": {...}}, context, card_type="note")
        # ("Notes", '<article class="sheet home">... 2 cards ...')
    """
    w = words(context.language)
    title = w["types"].get(card_type, card_type)
    whose = (f' · <a class="whose" href="{escape(_page_of(person, context))}">'
             f'{escape(person_name(person, context))}</a>' if person else "")
    return title, _drawn(answer, context, icon=card_type, kicker=w["everything"], title=title,
                         address=addresses.kind(card_type, person=person), whose=whose)


def tag_sheet(answer: dict, context: Context) -> tuple[str, str]:
    """(the browser tab's title, the page's sheet) for the overview `answer` of one tag.

        tag_sheet({"tag": {"id": "medical", "title": "Gesundheit"}, "cards": {...}, "links": {...}}, context)
        # ("Gesundheit", '<article class="sheet home">... 2 cards ...')
    """
    tag = answer["tag"]
    return tag["title"], _drawn(answer, context, icon="topic", kicker=words(context.language)["tag"],
                                title=tag["title"], address=addresses.tag(tag["id"]))


def _drawn(answer: dict, context: Context, *, icon: str, kicker: str, title: str, address: str,
           whose: str = "") -> str:
    """The sheet both pages share: the head with the count, one part of the
    cards, the way to the other parts of `address`, and the links. `whose`
    is HTML beside the count."""
    cards = answer.get("cards") or {}
    count = counted(cards.get("count", 0), words(context.language)["cards"])
    head = page_head(icon, kicker, title, f'<span class="count-line">{escape(count)}</span>' + whose)
    body = sections.cards(answer, context) + pager(cards, address, context) + sections.links(answer, context)
    return f'<article class="sheet home">{head}<div class="sections">{body}</div></article>'


def _page_of(person: str, context: Context) -> str:
    """The page the person's name leads back to: My memory for the person
    looking, else their person page."""
    return addresses.home() if person == context.looker else addresses.person(person)
