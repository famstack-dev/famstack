"""One change, sent to the memory with its write token.

The only place the tools server reads `CARDS_WRITE_TOKEN`. The memory checks
the token, the version in `If-Match` and the person in `Famstack-Actor`.
This module sends only what the card door (`routes.py`) let through:

    await send(request, "http://stack-memory-curator:8090", "note-0b6e2d91aa", "marge",
               {"fields": {"tags": ["paint"]}}, door.FIELDS)    # the memory's own answer
"""

from __future__ import annotations

import json
import os
from urllib.parse import quote

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from memory_ui.editing import door

__all__ = ["send"]

MERGE_PATCH = "application/merge-patch+json"
# How long the memory may take to commit a change.
WRITE_TIMEOUT_SECS = 30
# The memory's headers a page needs: the card's new version, and the answer's type.
_PASSED_ON = ("etag", "content-type")


async def send(request: Request, base: str, card_id: str, editor: str, body: dict, what: str) -> Response:
    """Send the change to the memory as `editor`, with its token.

    The memory's answer goes back to the page as it came.
    """
    token = os.environ.get("CARDS_WRITE_TOKEN", "")
    if not token:
        return _failed(503, "Changes are not set up: the memory's write token is missing.")
    url = f"{base}/cards/{quote(card_id, safe='')}" + ("/items" if what == door.ITEMS else "")
    headers = {"authorization": f"Bearer {token}", "famstack-actor": editor,
               "content-type": MERGE_PATCH if what == door.FIELDS else "application/json"}
    if "if-match" in request.headers:
        headers["if-match"] = request.headers["if-match"]
    try:
        async with httpx.AsyncClient(timeout=WRITE_TIMEOUT_SECS) as client:
            r = await client.request(request.method, url, content=json.dumps(_marked(body, what)),
                                     headers=headers)
    except httpx.HTTPError:
        return _failed(503, "The family memory does not answer.")
    return Response(r.content, status_code=r.status_code,
                    headers={k: r.headers[k] for k in _PASSED_ON if k in r.headers})


def _marked(body: dict, what: str) -> dict:
    """A change of fields names the page as its surface, for the card's record."""
    return {**body, "via": "page"} if what == door.FIELDS else body


def _failed(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)
