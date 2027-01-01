"""The doors that pass a request on to the memory's cards API, and its answer back.

    routes(app, base=lambda: "http://stack-memory-curator:8090", shared_bucket="family")

| Route | Who uses it | What goes with the request |
|---|---|---|
| `GET`, `PATCH`, `POST /cards/api/<path>` | the host's commands, on this Mac only | the client's own headers (`cards_page.forwarded`) |
| `GET /card/api/<path>` | a page in a browser, for its media and fonts | core's own headers (`browser_media.py`) |

`cards_page.py` holds the paths that each door lets through. Any other path
answers 404, and the memory is not asked.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

import cards_page
import devices
from access import CARD_PREFIX
from memory_ui.memory_api.browser_media import browser_headers

__all__ = ["routes"]

# How long the memory may take to answer. A commit runs git.
TIMEOUT_SECS = 30
# The memory's headers that core repeats. They say how long to keep a file. They also keep a
# media file from being sniffed into a page, or shown inline when it is sent to download.
# A card's version (`etag`) is what a client sends back to change it.
_PASSED_ON = ("cache-control", "x-content-type-options", "content-disposition", "etag")


def routes(app: FastAPI, *, base: Callable[[], str], shared_bucket: str) -> None:
    """Add the doors to `app`. `base` gives the memory's address, read for each request.

    Call it before the route that takes any card address (`/card/<ref>`).
    """

    @app.get("/cards/api/{path:path}", include_in_schema=False)
    async def mac_reads(path: str, request: Request) -> Response:
        # The server decoded the path. It is encoded again, because a `?` in a list's name would start a query.
        url = cards_page.upstream(quote(path), dict(request.query_params), base(), routes=cards_page.MAC_ROUTES)
        return await _pass_on("GET", url, cards_page.forwarded(request.headers))

    @app.api_route("/cards/api/{path:path}", methods=["PATCH", "POST"], include_in_schema=False)
    async def mac_writes(path: str, request: Request) -> Response:
        url = cards_page.write_upstream(request.method, path, base())
        return await _pass_on(request.method, url, cards_page.forwarded(request.headers), body=await request.body())

    @app.get(f"{CARD_PREFIX}/api/{{path:path}}", include_in_schema=False)
    async def browser_reads(path: str, request: Request) -> Response:
        # SAFETY: the browser's own query and headers are dropped, because core asks with its own token.
        url = cards_page.upstream(path, {}, base(), routes=cards_page.BROWSER_ROUTES)
        return await _pass_on("GET", url, browser_headers(path, devices.who(request), shared_bucket))


async def _pass_on(method: str, url: str | None, headers: dict[str, str], *, body: bytes = b"") -> Response:
    """The memory's answer to the request, 404 for a path that the door does not let through (`url` None)."""
    if url is None:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECS) as client:
            r = await client.request(method, url, content=body or None, headers=headers)
    except httpx.HTTPError:
        return JSONResponse({"error": "the family memory does not answer; is the memory stacklet running?"},
                            status_code=503)
    kept = {k: r.headers[k] for k in _PASSED_ON if k in r.headers}
    return Response(r.content, status_code=r.status_code,
                    media_type=r.headers.get("content-type", "application/json"), headers=kept)
