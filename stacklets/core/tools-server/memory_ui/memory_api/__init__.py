"""Core's requests to the memory, with its own token or a client's.

| Module | What it does |
|---|---|
| `write_token.py` | the token, from core's environment, and the headers of a read |
| `read.py` | one read of the memory's cards API, for the pages (`memory_ui/reads.py`) |
| `browser_media.py` | the headers of a browser's read of a photo or a recording |
| `doors.py` | the routes that pass a client's request on, `/cards/api` and `/card/api` |
"""

from memory_ui.memory_api.doors import routes
from memory_ui.memory_api.read import read
from memory_ui.memory_api.write_token import write_token

__all__ = ["read", "routes", "write_token"]
