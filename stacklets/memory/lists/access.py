"""Who asks for a list, and which lists they may read.

    homer = Who("homer", frozenset({"homer", "bart"}))
    readable_lists(homer, ["family/lists/groceries.md", "marge/lists/gifts.md"])
    # ["family/lists/groceries.md"]

The rule for one path is the memory's own (`stack.cards.audience`). It is applied to the
paths, before a file is opened. Therefore no answer can name a list that the audience may not read.

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from stack.cards.audience import SHARED_BUCKET, readable

__all__ = ["Who", "readable_lists"]


@dataclass(frozen=True)
class Who:
    """The person a request is by, and the people who will see its answer.

    `audience` is None for the admin on the Mac, who sees every list. An empty
    audience sees only the shared lists. `actor` is "" for a read that names nobody.
    """

    actor: str
    audience: frozenset[str] | None = None


def readable_lists(who: Who, paths: Iterable[str], *, shared_bucket: str = SHARED_BUCKET) -> list[str]:
    """Those of `paths` that everyone in the audience may read, in their order."""
    if who.audience is None:
        return list(paths)
    return [path for path in paths if readable(path, who.audience, shared_bucket=shared_bucket)]
