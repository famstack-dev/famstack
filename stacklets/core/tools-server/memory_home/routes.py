"""The routes of the memory's pages on core's tools server (`/memory/...`).

The web server adds them once, with what every page needs from it:

    memory_home.routes(app, reads=_reads, language=_language, never_set_up=_memory_never_set_up,
                       answer=_answer, today=lambda: _now().date(), chat_server=_chat_server)

    GET /memory                       "My memory" (`pages.open_mine`)
    GET /memory/family                the family's page
    GET /memory/person/<id>           a person's page
    GET /memory/topic/<card id>       a topic's page
    GET /memory/sender/<card id>      a sender's page
    GET /memory/documents[/<kind>]    the documents by kind
    GET /memory/kind/<type>           every card of one kind (`note`, `diary`)
    GET /memory/kind/<type>/<id>      the cards of one kind a person's page counts (its type chip)
    GET /memory/tag/<tag>             every card with one tag (`jazz`)
        ?part=2                       a part of the long list of cards of each page above
    GET /memory/diary                 the family diary's newest month with an entry
    GET /memory/diary/<year>/<month>  one month of it (`/memory/diary/2026/11`)
    GET /memory/senders               every sender, with its documents
    GET /memory/search?q=<words>      the search (`pages.open_search`)
    GET /memory/search/results?q=     its results alone, for the search's layer
    GET /memory/preview/<card id>     a card link's preview, as JSON (`pages.open_preview`)
    GET /memory/static/<name>         the pages' own stylesheet and script

The pages are on the home address for paired devices and on the Mac's address,
as the card pages are. The device gate (`devices.gate`) runs before any of
them. Each route asks who looks and passes the reads for that device's
audience. Then it sends the page's answer.

The routes live here and not in `server.py`, because they are the memory pages'
own edge. `server.py` only adds them, as it adds the pairing routes
(`devices.routes`). It does not grow with every memory page.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

import devices
from access import MEMORY_PREFIX
from memory_home.graph_pages import (ChatServer, open_diary, open_documents, open_kind, open_person, open_sender, open_senders,
                                     open_tag, open_topic)
from memory_home.looking import Looking
from memory_home.pages import open_family, open_mine, open_preview, open_search, open_search_results
from memory_home.static_files import asset
from memory_ui import Answer, Reads, editing

__all__ = ["routes"]


def routes(app: FastAPI, *, reads: Callable[[Request], Reads], language: Callable[[Request], str],
           never_set_up: Callable[[], Awaitable[bool]], answer: Callable[[Answer], Response],
           today: Callable[[], date], ai_plan: Callable[[], Awaitable[dict | None]],
           chat_server: ChatServer) -> None:
    """Add the memory's pages to `app`, and the card door.

    `reads` gives the memory's reads for a request's audience. The
    audience comes from `devices.who`, never from the request.
    `language` gives the page's language.

    `never_set_up` says whether the memory was never set up here.
    `answer` turns a page's answer into the response. `today` is the
    instance's day. The search's rows and a preview's facts are told from
    it. `ai_plan` reads `stack ai recommended show` for a topic's page.
    `chat_server` reads the chat's server name, which an empty diary's
    button needs.

    The card door (`memory_ui/editing`) changes a card from its page
    under `/card`. It shares these reads.
    """

    _add_static_files(app)
    editing.routes(app, reads=reads)

    @app.get(MEMORY_PREFIX, include_in_schema=False)
    async def my_memory(request: Request):
        return answer(await open_mine(reads(request), await _looking(request),
                                      language=language(request), never_set_up=never_set_up))

    @app.get(f"{MEMORY_PREFIX}/family", include_in_schema=False)
    async def family_memory(request: Request):
        return answer(await open_family(reads(request), await _looking(request),
                                        language=language(request), never_set_up=never_set_up))

    # Each graph page names what it is about in its address. The query names
    # the part of its long list of cards (`?part=2`). The route of a tag takes
    # the whole rest of the address, because a tag may hold a slash
    # (`trips/lake`).
    graph_pages = (("person/{ref}", open_person, {}), ("topic/{ref}", open_topic, {"ai_plan": ai_plan}),
                   ("sender/{ref}", open_sender, {}), ("documents/{ref}", open_documents, {}),
                   ("kind/{ref}", open_kind, {}), ("tag/{ref:path}", open_tag, {}))
    for address, open_page, extra in graph_pages:
        route = _graph_route(open_page, reads=reads, language=language, never_set_up=never_set_up,
                             answer=answer, extra=extra)
        app.add_api_route(f"{MEMORY_PREFIX}/{address}", route, methods=["GET"], include_in_schema=False)

    @app.get(f"{MEMORY_PREFIX}/kind/{{ref}}/{{person}}", include_in_schema=False)
    async def persons_kind(ref: str, person: str, request: Request, part: str = "1"):
        return answer(await open_kind(ref, reads(request), await _looking(request), language=language(request),
                                      never_set_up=never_set_up, part=_part(part), person=person))

    @app.get(f"{MEMORY_PREFIX}/diary", include_in_schema=False)
    async def diary_newest(request: Request):
        return answer(await open_diary("", reads(request), await _looking(request), language=language(request),
                                       never_set_up=never_set_up, chat_server=chat_server,
                                       ai_plan=ai_plan))

    @app.get(f"{MEMORY_PREFIX}/diary/{{year}}/{{month}}", include_in_schema=False)
    async def diary_month(year: str, month: str, request: Request):
        return answer(await open_diary(f"{year}-{month}", reads(request), await _looking(request),
                                       language=language(request), never_set_up=never_set_up,
                                       chat_server=chat_server, ai_plan=ai_plan))

    @app.get(f"{MEMORY_PREFIX}/search", include_in_schema=False)
    async def search_memory(request: Request, q: str = ""):
        return answer(await open_search(reads(request), await _looking(request), q, today=today(),
                                        language=language(request), never_set_up=never_set_up))

    @app.get(f"{MEMORY_PREFIX}/search/results", include_in_schema=False)
    async def search_results(request: Request, q: str = ""):
        return answer(await open_search_results(reads(request), await _looking(request), q, today=today(),
                                                language=language(request)))

    @app.get(f"{MEMORY_PREFIX}/preview/{{card_id}}", include_in_schema=False)
    async def card_preview(card_id: str, request: Request):
        status, preview = await open_preview(reads(request), card_id, today=today(),
                                             language=language(request))
        return JSONResponse(preview, status_code=status)

    @app.get(f"{MEMORY_PREFIX}/senders", include_in_schema=False)
    async def all_senders(request: Request):
        return answer(await open_senders(reads(request), await _looking(request),
                                         language=language(request), never_set_up=never_set_up))

    @app.get(f"{MEMORY_PREFIX}/documents", include_in_schema=False)
    async def all_documents(request: Request, part: str = "1"):
        return answer(await open_documents("", reads(request), await _looking(request),
                                           language=language(request), never_set_up=never_set_up,
                                           part=_part(part)))


def _add_static_files(app: FastAPI) -> None:
    """Add `/memory/static/<name>`: the pages' own stylesheet and script."""
    @app.get(f"{MEMORY_PREFIX}/static/{{name}}", include_in_schema=False)
    async def memory_asset(name: str):
        found = asset(name)
        if found is None:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return Response(found[1], media_type=found[0])


def _graph_route(open_page, *, reads, language, never_set_up, answer, extra):
    """The route of one graph page: `open_page` for the address's `ref`
    and the part its query names, with what `routes` was given and the
    page's own `extra` reads (a topic's `ai_plan`)."""
    async def route(ref: str, request: Request, part: str = "1"):
        return answer(await open_page(ref, reads(request), await _looking(request),
                                      language=language(request), never_set_up=never_set_up,
                                      part=_part(part), **extra))
    return route


# A part number has at most this many digits; a longer one is no part.
PART_DIGITS = 6


def _part(value: str) -> int:
    """The part a query names (`?part=2`): ASCII digits only, at most
    `PART_DIGITS` of them. Anything else is 0, which the memory finds no
    page for, so `?part=two`, `?part=-1`, `?part=²` and `?part=٣` are "not
    found", never a server error and never a part under a second address."""
    return int(value) if value.isascii() and value.isdigit() and len(value) <= PART_DIGITS else 0


async def _looking(request: Request) -> Looking:
    """Who looks at a memory page, as the gate found them, with the family
    (its name, its admin, the order that gives each person a colour)."""
    looking = devices.who(request)
    family = await devices.host.family()
    return Looking(looking.kind, looking.person, family)
