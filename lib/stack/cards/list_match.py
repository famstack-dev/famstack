"""Which list item a spoken name means.

Used by `lists.find`. A name is compared with item texts in two
levels: the exact text, then every item whose words start with the
name or contain it. The first level with any match wins. A name that
fits several items ("Milch" in "Hafermilch" and "Milch 1,5 %") is
ambiguous, and the caller asks which one. `starts_with` tells a name at
an item's start from one found only inside it. Case, umlaut spelling and
punctuation do not count.

It lives apart from `lists`, because the
list format and the name matching each stay small that way.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TypeVar

T = TypeVar("T")

# Umlauts and ß spelled out, so "Brötchen" and "Broetchen" fold to one form.
_TRANSLITERATE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def words(text: str) -> list[str]:
    """The words of `text`, folded: lower case, umlauts spelled out, no punctuation."""
    return re.findall(r"\w+", text.casefold().translate(_TRANSLITERATE))


def _starts_with_words(item_words: list[str], wanted: list[str]) -> bool:
    """Whether the item's first words are `wanted`; the last one may be cut short."""
    if not wanted or len(item_words) < len(wanted):
        return False
    *whole, last = wanted
    return item_words[:len(whole)] == whole and item_words[len(whole)].startswith(last)


def starts_with(text: str, name: str) -> bool:
    """Whether `name` is the start of the item text `text`, or all of it.

    >>> [starts_with(t, "Milch") for t in ("Milch", "Milch 1,5 %", "Hafermilch")]
    [True, True, False]
    """
    return _starts_with_words(words(text), words(name))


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
