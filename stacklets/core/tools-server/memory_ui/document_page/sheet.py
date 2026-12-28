"""The HTML of a document's page: the card's head, the picture, the line about the mark, the ways on.

    html = sheet(card, head, 4, seen, asked=True, language="en")
    line = past_the_end(12, language="en")        # 'This document has 12 pages.'

It never gets the quote. It knows only whether the link had one.

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from html import escape

from memory_ui.addresses import card_address, page_address, picture_address
from memory_ui.card_page import head_html
from memory_ui.card_types import Head
from memory_ui.words import words

from .paper import Seen

__all__ = ["no_archive", "past_the_end", "sheet"]


def no_archive(*, language: str) -> str:
    """The line while Paperless does not answer."""
    return words(language)["page_view"]["no_archive"]


def past_the_end(count: int, *, language: str) -> str:
    """The line for a page that the document with `count` pages does not have."""
    return words(language)["page_view"]["pages"][count != 1].format(count=count)


def sheet(card: Mapping, head: Head, number: int, seen: Seen, *, asked: bool, language: str) -> str:
    """The sheet of page `number` of the document of `card`, whose card page has `head`.

    `asked` says that the link had a quote, which `seen` marks or not.
    """
    said, card_id = words(language)["page_view"], str(card["id"])
    of_count = said["page_of"].format(n=number, count=seen.count)
    src = escape(picture_address(card_id, number, seen.mark))
    line = said["marked" if seen.mark else "not_marked"] if asked else ""
    return "".join([
        '<article class="sheet card">',
        head_html(replace(head, label=f"{head.label} · {of_count}", extra=[]), str(card.get("title") or card_id),
                  back=card_address(card_id)),
        f'<figure class="page-picture"><a href="{src}" target="_blank" rel="noopener">'
        f'<img src="{src}" alt="{escape(of_count)}"></a></figure>',
        f'<p class="mark-line">{escape(line)}</p>' if line else "",
        _ways_on(card_id, head, number, seen.count, said),
        "</article>"])


def _ways_on(card_id: str, head: Head, number: int, count: int, said: Mapping) -> str:
    """The pages before and after, without the quote, and the document in Paperless."""
    around = [(n, said[place].format(n=n)) for n, place in ((number - 1, "before"), (number + 1, "after"))
              if 1 <= n <= count]
    pages = "".join(f'<a class="internal" href="{escape(page_address(card_id, n))}">{escape(text)}</a>'
                    for n, text in around)
    outside = (f'<a class="external" href="{escape(head.outside.href)}" target="_blank" rel="noopener noreferrer">'
               f'{escape(head.outside.label)} <span class="bt-arrow" aria-hidden="true">↗</span></a>'
               if head.outside else "")
    return f'<nav class="page-ways"><span class="pages">{pages}</span>{outside}</nav>'
