"""Which lists the one who asks may read (`bearer.Who`).

    homer = Who("homer", frozenset({"homer", "bart"}))
    readable_lists(homer, ["family/lists/groceries.md", "marge/lists/gifts.md"])
    # ["family/lists/groceries.md"]

The rule for one path is the memory's own (`stack.cards.audience`). It is applied to the
paths, before a file is opened. Therefore no answer can name a list that the audience may not read.

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Iterable

from stack.cards.audience import SHARED_BUCKET, readable

from ..bearer import Who

__all__ = ["readable_lists"]


def readable_lists(who: Who, paths: Iterable[str], *, shared_bucket: str = SHARED_BUCKET) -> list[str]:
    """Those of `paths` that everyone in the audience may read, in their order."""
    if who.audience is None:
        return list(paths)
    return [path for path in paths if readable(path, who.audience, shared_bucket=shared_bucket)]
