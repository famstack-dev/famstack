"""Requests to the memory with core's own token.

| Module | What it does |
|---|---|
| `write_token.py` | the token, from core's environment |
| `read.py` | one read of the memory's cards API, for the pages (`memory_ui/reads.py`) |
"""

from memory_ui.memory_api.read import read
from memory_ui.memory_api.write_token import write_token

__all__ = ["read", "write_token"]
