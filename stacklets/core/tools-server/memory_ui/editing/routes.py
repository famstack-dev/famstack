"""The routes by which a page changes a card.

The web server adds them once, with the reads of a request:

    editing.routes(app, reads=_reads)

    PATCH /card/<card id>          {"fields": {"tags": [...]}}, If-Match: the card's `etag`
    POST  /card/<card id>/items    {"op": "tick", "index": 1, "text": "Milk"}, If-Match: the card's `etag`

A change passes these checks in order. The first refusal ends it with
nothing written.

1. The browser says the request is from a page of this server
   (`door.same_origin`).
2. The device has an editor (`door.device_editor`): its person, or the
   admin on the Mac. A household device or an unknown browser has none, and
   learns nothing about bodies or cards.
3. The body is one a page sends.
4. The card is readable for the device.
5. The card is in the editor's own folder or the shared one
   (`door.editor_for`).
6. The card's kind takes the change (`door.kind_refusal`).

Only then does the change go on to the memory. It carries the token, the
editor as `Famstack-Actor` and the version the browser read.

The card is read first, because the memory's write route knows no audience.
The read is made for the device's audience. It keeps a person's own card
from another person's phone. A card the device cannot read answers as one
that does not exist, with the same body. The change is written with the id
that read returned, never with the text the browser sent as the address.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

import devices
import family_view
from access import CARD_PREFIX
from memory_ui.editing import door, memory_write
from memory_ui.reads import Reads

__all__ = ["routes"]


def routes(app: FastAPI, *, reads: Callable[[Request], Reads]) -> None:
    """Add the two routes to `app`. `reads` gives the memory's reads for a
    request's audience."""

    @app.patch(f"{CARD_PREFIX}/{{ref}}", include_in_schema=False)
    async def change_fields(ref: str, request: Request) -> Response:
        return await _change(request, ref, reads(request), door.FIELDS)

    @app.post(f"{CARD_PREFIX}/{{ref}}/items", include_in_schema=False)
    async def change_items(ref: str, request: Request) -> Response:
        return await _change(request, ref, reads(request), door.ITEMS)


async def _change(request: Request, ref: str, memory: Reads, what: str) -> Response:
    """The answer to one change, as the order in the module's header decides."""
    if not door.same_origin(request.headers):
        return _error(403, "A change comes from a page of this server.")
    who = devices.who(request)
    if not door.device_editor(who, admin := await _admin(who)):
        return _error(403, "This device cannot change this card.")
    body, problem = await _body(request, what)
    if problem:
        return _error(422, problem)
    status, card = await memory.card(ref)
    if status is None:
        return _error(503, "The family memory does not answer.")
    if card is None:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    editor = door.editor_for(who, admin, card, shared_bucket=memory.shared_bucket)
    if editor is None:
        return _error(403, "This device cannot change this card.")
    if refusal := door.kind_refusal(card, what):
        return _error(refusal.status, refusal.message)
    return await memory_write.send(request, memory.base, card["id"], editor, body, what)


async def _admin(who) -> str:
    """The family's admin, who changes cards on the Mac; "" on any other device."""
    return (family_view.admin_of(await devices.host.family()) or {}).get("id", "") if who.here else ""


async def _body(request: Request, what: str) -> tuple[dict, str]:
    """The request's JSON, and what is wrong with it ("" when nothing)."""
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        return {}, "The change is no JSON."
    problem = door.fields_problem(body) if what == door.FIELDS else door.items_problem(body)
    return (body if not problem else {}), problem


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)
