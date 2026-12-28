"""The addresses of a document's page: `/card/<card id>/page/<n>` and its picture.

    GET /card/<card id>/page/<n>?q=<quote>             the page (`answers.open_page`)
    GET /card/<card id>/page/<n>/picture?mark=<places>  its picture, a PNG (`answers.open_picture`)

They stand before the route of a card's page, which takes the whole rest of an address.
The device gate runs before them, as for every page under `/card`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import Response

from access import CARD_PREFIX
from memory_ui.frame import Framing
from memory_ui.pages import Answer, NeverSetUp
from memory_ui.reads import Reads

from .answers import Archive, open_page, open_picture

__all__ = ["routes"]

# A page of a contract stays in no browser's store.
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def routes(app: FastAPI, *, reads: Callable[[Request], Reads], language: Callable[[Request], str],
           framing: Callable[..., Framing], answer: Callable[[Answer], Response],
           never_set_up: NeverSetUp, archive: Callable[[], Archive], paperless: Callable[[], str],
           today: Callable[[], date]) -> None:
    """Add both addresses to `app`.

    `reads` reads the memory for a request's audience. `framing(request, reads, language=...)`
    gives its frame for the device that asks.
    `archive` is Paperless as core reaches it, `paperless` its public address.
    """

    @app.get(f"{CARD_PREFIX}/{{ref}}/page/{{number:int}}", include_in_schema=False)
    async def document_page(ref: str, number: int, request: Request, q: str = ""):
        return answer(await open_page(ref, number, q, reads(request), archive(), today=today(),
                                      language=language(request), paperless=paperless(),
                                      never_set_up=never_set_up,
                                      framing=framing(request, reads(request), language=language(request))))

    @app.get(f"{CARD_PREFIX}/{{card_id}}/page/{{number:int}}/picture", include_in_schema=False)
    async def document_picture(card_id: str, number: int, request: Request, mark: str = ""):
        png = await open_picture(card_id, number, mark, reads(request), archive())
        if png is None:
            return Response(status_code=404)
        return Response(png, media_type="image/png", headers=_HEADERS)
