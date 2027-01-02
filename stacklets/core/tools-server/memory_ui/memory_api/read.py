"""One read of the memory's cards API, with core's token.

    status, body = await read("http://stack-memory-curator:8090", "card/note-0b6e2d91aa",
                              {}, audience="marge", timeout=10)
    # (200, {...}), (404, {...}), or (None, None) when the memory does not answer
"""

from __future__ import annotations

import logging
import re

import httpx

import cards_page
from memory_ui.memory_api.write_token import headers_for

__all__ = ["read"]

_log = logging.getLogger(__name__)

# The cards API's routes the pages read, one per method of `Reads`.
# A route no method uses stays off it, because a page must not ask for more
# than it shows.
PAGE_ROUTES = re.compile(r"^(card/.+|people|history|find|cards/[^/]+/versions"
                         r"|media/[\w./-]+\.json|overview/.+)$")


async def read(base: str, path: str, params: dict, *, audience: str,
               timeout: float) -> tuple[int | None, dict | None]:
    """The memory's status and JSON for a GET of `path` for `audience`, 404 for a route that no page reads.

    "" is the admin's view (`headers_for`).

    A memory that refuses the token gives (None, None), as one that is down
    does. A page would else say that a card is missing.
    """
    url = cards_page.upstream(path, params, base, routes=PAGE_ROUTES)
    if url is None:
        return 404, None
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url, headers=headers_for(audience))
    except httpx.HTTPError:
        return None, None
    if r.status_code == 401:
        _log.warning("the memory refused core's token: run `stack up core` to give core the current one")
        return None, None
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, None
