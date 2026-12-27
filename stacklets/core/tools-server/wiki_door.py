"""wiki_door.py: the old address of the family wiki sends a browser to the memory pages.

    app.middleware("http")(wiki_door.forward)   # after the listener rule (server.py)
    GET simpson.local:42070/homer/about         # 302 to http://simpson.local:42000/memory

famstack has no wiki any more, but bookmarks and old chat messages still
name its port 42070. Core listens there (`access.WIKI_PORT`) and answers
every path with one redirect. The redirect shows nothing of the family, and
therefore asks for no device key. The home address checks the device. In
domain mode the proxy redirects `wiki.<domain>` itself (memory's
`caddy.snippet`).
"""

from __future__ import annotations

import os
from urllib.parse import urljoin

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from access import MEMORY_PREFIX, WIKI_PORT

__all__ = ["forward"]


async def forward(request: Request, call_next):
    """The middleware of the old address: a 302 to the memory pages for every
    path on the wiki's listener. Any other listener goes on to core's routes.

    The target is the whole home address (`LINK_BASE_URL`), because a bare
    `/memory` would lead back to this listener. Without that setting it
    answers 503. The redirect is temporary, because a browser keeps a
    permanent one for good.
    """
    if (request.scope.get("server") or (None, None))[1] != WIKI_PORT:
        return await call_next(request)
    home = os.environ.get("LINK_BASE_URL", "")
    if not home:
        return JSONResponse({"error": "The home address is not known yet. Is core set up?"},
                            status_code=503)
    return RedirectResponse(urljoin(home, MEMORY_PREFIX), status_code=302)
