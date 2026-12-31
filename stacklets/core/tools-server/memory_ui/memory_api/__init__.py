"""Requests to the memory with core's own token.

| Module | What it does |
|---|---|
| `write_token.py` | the token, from core's environment, and the headers of a read |
| `read.py` | one read of the memory's cards API, for the pages (`memory_ui/reads.py`) |
| `browser_media.py` | the headers of a browser's read of a photo or a recording |
"""

from memory_ui.memory_api.browser_media import browser_headers
from memory_ui.memory_api.read import read
from memory_ui.memory_api.write_token import write_token

__all__ = ["browser_headers", "read", "write_token"]
