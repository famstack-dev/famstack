"""The link that `source` prints for a page of a document.

    page_link(asked, 47, got.quotes)
    # 'http://home:42000/go/card/document-3f9a0c1b2d/page/47?q=drei+Monate'

It opens the page view of the document's card, with the quote to mark.
"""

from __future__ import annotations

import os

from stack.links import go_document_page, public

from ..questions import Quote
from ..vault_entry import document_resource_url


def page_link(asked: dict, number: int, quotes: tuple[Quote, ...]) -> str:
    """The link of page `number`, with a quote of that page to mark. A checked quote goes before others.

    A card without an id has no page view, and its link opens the whole document in Paperless.
    """
    of_page = sorted((quote for quote in quotes if quote.page == number), key=lambda quote: not quote.checked)
    words = of_page[0].text if of_page else ""
    if words.endswith("…"):
        # A long quote is cut inside a word, and the page marks whole words only.
        words = words.rpartition(" ")[0]
    page = go_document_page(asked["card_id"], number, words) if asked["card_id"] else ""
    return (public(page, os.environ.get("LINK_BASE_URL", ""))
            or document_resource_url(os.environ.get("PAPERLESS_PUBLIC_URL", ""), asked["paperless_id"]))
