"""One page of a filed document as a picture, with a quote marked.

`/card/<card id>/page/<n>?q=<quote>` is where a link under an answer leads:

    ┌──────────────────────────────────────────────────┐
    │ ▢ DOCUMENT · PAGE 4 OF 12                        │  kicker
    │ Duff Insurance policy                            │  title, back to the card
    │ Duff Insurance · 2 October · Policy              │  facts line
    │ ┌──────────────────────────────────────────────┐ │
    │ │ the page, the quoted words in yellow         │ │  the picture, opens alone
    │ └──────────────────────────────────────────────┘ │
    │ Marked: the words Stacky quoted.                 │  one fixed line
    │ ‹ Page 3   Page 5 ›        Open in Paperless ↗   │
    └──────────────────────────────────────────────────┘

The web server adds the routes, with what every page needs from it:

    document_page.routes(app, reads=reads, framing=framing, archive=archive, ...)

What does the page show of the quote?
    Only its mark. The page never shows the text of `q`, because anybody can
    write a link. Its words would then seem to stand in the contract. The
    quote is marked when `locate` finds it on this page. That is also the rule
    for a quote that `stack memory source ask` calls checked.

How does the picture know the mark?
    Its address carries the places of the marked letters (`mark=812-838`) and
    no words. A place that the page does not have gives no picture.

Who may see a page?
    Who may see the card. A card that the device may not read gives the page of
    an unknown card. The archivist must also have filed the card from the
    document, because a card written by hand can name any document. Both are
    checked before Paperless is asked. The card's page links its pages by the
    same rule (`Reads.document_of`).

What has no page?
    A document that is gone from Paperless or is no PDF. Its link opens the card.

    routes.py    the page's and the picture's address
    answers.py   which page or notice answers, and in what order it is decided
    archive.py   the document's PDF, read from Paperless (the I/O edge)
    paper.py     what the PDF says about one page, and its picture
    sheet.py     the page's HTML

The words are in `memory_ui/words.py`, the addresses in `memory_ui/addresses.py`.
"""

from .archive import Archive
from .routes import routes

__all__ = ["Archive", "routes"]
