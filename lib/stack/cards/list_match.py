"""Which list item a spoken name means.

Used by `list_pick.find`. A name is compared with item texts in two
levels, and the first level with any match wins. They are the exact text,
then every item whose words start with the name or contain it. A name that
fits several items ("Milch" in "Hafermilch" and "Milch 1,5 %") is
ambiguous, and the caller asks which one. Case, umlaut spelling and
punctuation do not count. The lists API has its
own levels (`stacklets/memory/lists/name_levels.py`).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

from ..list_items import words

T = TypeVar("T")

def _starts_with_words(item_words: list[str], wanted: list[str]) -> bool:
    """Whether the item's first words are `wanted`; the last one may be cut short."""
    if not wanted or len(item_words) < len(wanted):
        return False
    *whole, last = wanted
    return item_words[:len(whole)] == whole and item_words[len(whole)].startswith(last)


def best_matches(items: Sequence[T], name: str, text_of: Callable[[T], str]) -> list[T]:
    """The items at the first level (exact, then contained) that matches `name`."""
    wanted = words(name)
    if not wanted:
        return []
    folded = [(i, words(text_of(i))) for i in items]
    joined = " ".join(wanted)
    levels = (
        [i for i, w in folded if w == wanted],
        [i for i, w in folded if _starts_with_words(w, wanted) or joined in " ".join(w)],
    )
    return next((level for level in levels if level), [])
