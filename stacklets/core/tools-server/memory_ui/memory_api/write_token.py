"""The memory's write token, as core's environment holds it.

    write_token()    # "3f9a...", or "" when core started before the memory was set up

The only place the tools server reads `CARDS_WRITE_TOKEN`. Two modules send it:
the pages' reads (`read.py`), each for the device's audience, and a page's
change (`memory_ui/editing/memory_write.py`). The doors that pass a client's request on
to the memory never add it.
"""

from __future__ import annotations

import os

__all__ = ["write_token"]


def write_token() -> str:
    """The token, read again for each request."""
    return os.environ.get("CARDS_WRITE_TOKEN", "")
