"""The memory's write token, as core's environment holds it.

    write_token()    # "3f9a...", or "" when core started before the memory was set up

    headers_for("marge")    # {"authorization": "Bearer 3f9a...", "famstack-audience": "marge"}

The only place the tools server reads `CARDS_WRITE_TOKEN`. Three modules send it:
the pages' reads (`read.py`) and a browser's reads of media (`browser_media.py`), each for the
device's audience, and a page's change (`memory_ui/editing/memory_write.py`). The Mac's card door
(`/cards/api`) never adds it, because every container reaches that door.
"""

from __future__ import annotations

import os

__all__ = ["headers_for", "write_token"]


def write_token() -> str:
    """The token, read again for each request."""
    return os.environ.get("CARDS_WRITE_TOKEN", "")


def headers_for(audience: str) -> dict[str, str]:
    """The headers of a read for `audience` (`Who.audience`): a person's slug or the shared folder's name.

    "" is the admin's view. The memory gives it to a request without an audience.
    """
    return {"authorization": f"Bearer {write_token()}", **({"famstack-audience": audience} if audience else {})}
