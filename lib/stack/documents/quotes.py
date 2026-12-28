"""stack.documents.quotes: whether a quote stands on a page, and where.

    locate(page, "drei Monate vor dem Ablauf")    # Span(page=47, parts=((812, 838),))
    locate(page, "jederzeit kündbar")             # None

A quote counts as checked only when `locate` finds it.
The picture of the page marks the same `Span` (`stack.documents.picture`).
"""

from __future__ import annotations

import difflib
import unicodedata
from dataclasses import dataclass

from .pages import Page

__all__ = ["Span", "locate"]


@dataclass(frozen=True)
class Span:
    """Where a quote stands: the page, and each part as (start, end) in `Page.as_drawn`.

    An exact quote has one part. One that differs in a few letters has several.
    """

    page: int
    parts: tuple[tuple[int, int], ...]


# A scan misreads letters. This share of a quote must stand on the page, in
# pieces of at least this many letters.
_FOUND_SHARE = 0.9
_MIN_PIECE = 5
# What a misread letter leaves between two pieces: "m" for "rn" is one for two.
_MISREAD_LETTERS = 2


def locate(page: Page, quote: str) -> Span | None:
    """Where `quote` stands on `page`, or None.

    Case, spaces, punctuation and accents do not count. A tenth of the letters
    may be misread, each in its place. No word may be missing or added, because
    "is insured" is not a quote of "is not insured".
    A digit must be right: "90 days" for "30 days" is a wrong answer.
    This is the one rule for a checked quote and for the mark in the page's picture.

    The limit: one exchanged letter counts as misread, also when it makes another word.
    """
    wanted, _ = _letters(quote)
    there, at = _letters(page.as_drawn)
    if not wanted:
        return None
    start = there.find(wanted)
    pieces = [(0, start, len(wanted))] if start >= 0 else _pieces(wanted, there)
    if not pieces or not _only_misread(wanted, pieces):
        return None
    return Span(page.number, tuple((at[b], at[b + size - 1] + 1) for _, b, size in pieces))


def _pieces(wanted: str, there: str) -> list[tuple[int, int, int]]:
    """The pieces of `wanted` in `there`, in order, each as (start in `wanted`, start in `there`, size).

    They are looked for only around the longest one, because a page repeats its
    wording and an earlier sentence would match too.
    """
    longest = difflib.SequenceMatcher(None, wanted, there, autojunk=False).find_longest_match()
    slack = int(len(wanted) * (1 - _FOUND_SHARE)) + 1
    first = max(0, longest.b - longest.a - slack)
    around = there[first:longest.b - longest.a + len(wanted) + slack]
    blocks = difflib.SequenceMatcher(None, wanted, around, autojunk=False).get_matching_blocks()
    return [(b.a, first + b.b, b.size) for b in blocks if b.size >= _MIN_PIECE]


def _only_misread(wanted: str, pieces: list[tuple[int, int, int]]) -> bool:
    """Whether what `pieces` leave open in `wanted` can be misread letters."""
    unread = wanted[:pieces[0][0]], wanted[pieces[-1][0] + pieces[-1][2]:]
    if any(len(letters) > _MISREAD_LETTERS for letters in unread):
        return False
    open_letters = "".join(unread)
    for (a, b, size), (next_a, next_b, _) in zip(pieces, pieces[1:]):
        in_quote, on_page = next_a - a - size, next_b - b - size
        # A misread letter stands for another one. With nothing on one side,
        # letters were left out or put in.
        if not (1 <= in_quote <= _MISREAD_LETTERS and 1 <= on_page <= _MISREAD_LETTERS):
            return False
        open_letters += wanted[a + size:next_a]
    return (len(open_letters) <= (1 - _FOUND_SHARE) * len(wanted)
            and not any(letter.isdigit() for letter in open_letters))


def _letters(text: str) -> tuple[str, list[int]]:
    """The letters and digits of `text`, small and without accents, and where each stands in it."""
    letters, at = [], []
    for i, char in enumerate(text):
        for letter in unicodedata.normalize("NFKD", char).lower():
            if letter.isalnum():
                letters.append(letter)
                at.append(i)
    return "".join(letters), at
