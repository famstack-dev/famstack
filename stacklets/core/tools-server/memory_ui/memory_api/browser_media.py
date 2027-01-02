"""The headers of a browser's read of a card's media or a font, `/card/api/<path>`.

    browser_headers("media/2026/11/x.png", Who("person", "marge"), "family")
    # {"authorization": "Bearer 3f9a...", "famstack-audience": "marge"}
    browser_headers("fonts/inter.woff2", Who("person", "marge"), "family")    # {}

Core reads a photo for the device, because a browser cannot carry the memory's token.
Every header comes from core. What the browser sent goes nowhere, because any device
can write a token or an audience into a request.
"""

from __future__ import annotations

from devices import Who
from memory_ui.memory_api.write_token import headers_for

__all__ = ["browser_headers"]

# Who core lends its token to: a paired device, and the Mac with the admin key.
_KNOWN = ("person", "household", "mac")


def browser_headers(path: str, who: Who, shared_bucket: str) -> dict[str, str]:
    """What goes to the memory with `who`'s read of `path`, a path that `cards_page.BROWSER_ROUTES` holds."""
    # SAFETY: a container on the internal listener is nobody, and must bring its own token.
    if who.kind not in _KNOWN or not path.strip("/").startswith("media/"):
        return {}
    return headers_for(who.audience(shared_bucket))
