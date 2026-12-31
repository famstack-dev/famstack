"""How well a spoken name fits the text of a list item, level by level.

    first_fits("Milch", ["Vollmilch", "Milchreis"], str)    # ["Vollmilch"]
    first_fits("Bananne", ["Bananen", "Butter"], str)       # ["Bananen"]

The first level that fits any item decides, and the later levels are not asked:

1. the exact words;
2. whole words of the item in the same order: "Eis" fits "Eis am Stiel", never "Reis";
3. the end of a word, for a name of one long word: "Milch" fits "Vollmilch", never "Milchreis";
4. a near spelling: words side by side as at level 2, but a long word may be misspelled.
   Only the nearest items count.

A long word has four letters or more. Shorter words must be exact, because "Eis" and "Reis"
are as near to each other as a word and its typo. Digits do not count as letters, because
"100g" is not a typo of "1000g".
Case, umlaut spelling and punctuation do not count (`stack.cards.list_match.words`).

Pure: it knows texts, not lists. `changes.py` decides what a tick makes of the items that fit.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from difflib import SequenceMatcher
from typing import TypeVar

from stack.cards.list_match import words

__all__ = ["first_fits"]

T = TypeVar("T")

_LONG = 4
# At 0.85 "Bananne" fits "Bananen". At 0.8 "Kasse" would fit "Käse".
_NEAR = 0.85


def first_fits(name: str, items: Sequence[T], text_of: Callable[[T], str]) -> list[T]:
    """The items at the first level that `name` fits, in their order. A name without a word fits none."""
    wanted = words(name)
    if not wanted:
        return []
    read = [(item, words(text_of(item))) for item in items]
    return [item for item, own in read if own == wanted] \
        or [item for item, own in read if wanted in _runs(own, len(wanted))] \
        or [item for item, own in read if _ends_a_word(own, wanted)] \
        or _nearest(read, wanted)


def _runs(own: list[str], length: int) -> list[list[str]]:
    """Every `length` words that stand side by side in `own`."""
    return [own[n:n + length] for n in range(len(own) - length + 1)]


def _ends_a_word(own: list[str], wanted: list[str]) -> bool:
    return len(wanted) == 1 and _is_long(wanted[0]) and any(word.endswith(wanted[0]) for word in own)


def _nearest(read: Sequence[tuple[T, list[str]]], wanted: list[str]) -> list[T]:
    """The items with the best score of all, none when no item is near."""
    scored = [(item, max((_nearness(run, wanted) for run in _runs(own, len(wanted))), default=0.0))
              for item, own in read]
    best = max((score for _, score in scored), default=0.0)
    return [item for item, score in scored if score == best > 0]


def _nearness(run: list[str], wanted: list[str]) -> float:
    """The mean likeness of the words, pair by pair. It is 0 when one pair is not near."""
    ratios = [_likeness(word, own) for word, own in zip(wanted, run)]
    return sum(ratios) / len(ratios) if min(ratios) >= _NEAR else 0.0


def _likeness(word: str, own: str) -> float:
    """How alike two words are, from 0 to 1. Two words that are not both long are the same or unlike."""
    if word == own:
        return 1.0
    return SequenceMatcher(None, word, own).ratio() if _is_long(word) and _is_long(own) else 0.0


def _is_long(word: str) -> bool:
    return sum(map(str.isalpha, word)) >= _LONG
