"""Which page or notice answers a link to a document's page, and in what order it is decided.

    answer = await open_page("document-3f9a0c1b2d", 4, quote, reads, archive, today=today, language="en",
                             paperless="http://mac.lan:42020", never_set_up=never_set_up, framing=framing)
    png = await open_picture("document-3f9a0c1b2d", 4, "812-838", reads, archive)      # or None

First the card, for the device's audience. Then the document it was filed from.
Only then Paperless, and at last the PDF.
"""

from __future__ import annotations

from datetime import date

from memory_ui.addresses import card_address, page_address
from memory_ui.card_types import head_of
from memory_ui.frame import Framing
from memory_ui.pages import Answer, NeverSetUp, landing, missing, no_answer, says
from memory_ui.reads import Reads

from .archive import Archive
from .paper import look, picture
from .sheet import no_archive, past_the_end, sheet

__all__ = ["open_page", "open_picture"]


async def open_page(ref: str, number: int, quote: str, reads: Reads, archive: Archive, *, today: date,
                    language: str, paperless: str, never_set_up: NeverSetUp, framing: Framing) -> Answer:
    """The page of `/card/<ref>/page/<number>?q=<quote>`.

    A former id goes on to the card's id and keeps the page and the quote.
    `paperless` is Paperless's public address, for "Open in Paperless".

        Answer(200, "...Document · page 4 of 12...")
        Answer(302, location="/card/document-3f9a0c1b2d/page/4?q=three+months")
        Answer(404, "...This document has 12 pages....")
    """
    status, card = await reads.card(ref)
    where = landing(ref, status, (card or {}).get("id"))
    if where.location and card:
        return Answer(302, location=page_address(str(card["id"]), number, quote))
    if card is None and where.status != 404:
        return await no_answer(language=language, never_set_up=never_set_up, framing=framing)
    document = await reads.document_of(card) if card else None
    if card is None or document is None:
        return await missing(language=language, framing=framing)
    try:
        pdf = await archive.pdf(document)
    except ConnectionError:
        return await says(no_archive(language=language), 200, framing=framing)
    seen = await look(pdf, number, quote) if pdf is not None else None
    if seen is None:
        return Answer(302, location=card_address(ref))
    if not seen.is_there:
        return await says(past_the_end(seen.count, language=language), 404, framing=framing)
    head = head_of(card, names=await reads.names(), today=today, language=language, paperless=paperless)
    frame = await framing()
    return Answer(200, frame(sheet(card, head, number, seen, asked=bool(quote.strip()), language=language),
                             title=str(card.get("title") or ref)))


async def open_picture(card_id: str, number: int, mark: str, reads: Reads, archive: Archive) -> bytes | None:
    """The picture of page `number`, with the letters at `mark` marked ("" for none).

    None when the card, the page or the mark does not exist. None also when
    Paperless does not answer. The page itself says why.
    """
    _status, card = await reads.card(card_id)
    document = await reads.document_of(card) if card else None
    if document is None:
        return None
    try:
        pdf = await archive.pdf(document)
    except ConnectionError:
        return None
    return await picture(pdf, number, mark) if pdf is not None else None
