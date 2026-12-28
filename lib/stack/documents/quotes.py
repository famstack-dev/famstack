"""stack.documents.quotes: whether a quote stands on a page, and where.

    locate(page, "drei Monate vor dem Ablauf")    # Span(page=47, parts=((812, 838),))
    locate(page, "jederzeit kündbar")             # None

A quote counts as checked only when `locate` finds it.
The picture of the page marks the same `Span` (`stack.documents.picture`).
"""

from __future__ import annotations

import difflib
import unicodedata
from collections.abc import Iterator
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
# A shorter quote proves nothing, because it stands on nearly every page.
_MIN_QUOTE = 4
# What a misread letter leaves between two pieces: "m" for "rn" is one for two.
_MISREAD_LETTERS = 2
# What stands inside one number: "12,50", "1.500.000", "1'500". A space is not
# here, because "1 500" can also be two cells of a table.
_NUMBER_SEPARATORS = (".", ",", "'", "\u2019")


def locate(page: Page, quote: str) -> Span | None:
    """Where `quote` stands on `page`, or None.

    Case, spaces, punctuation and accents do not count. A tenth of the letters
    may be misread, each in its place. No word may be missing or added, because
    "is insured" is not a quote of "is not insured".
    A digit must be right: "90 days" for "30 days" is a wrong answer. A quote
    starts and ends with a word, because "30 days" is no quote of "130 days".

    This is the one rule for a checked quote and for the mark in the page's picture.

    The limit: one exchanged letter counts as misread, also when it makes another word.
    """
    wanted, _ = _letters(quote)
    text = page.as_drawn
    there, at = _letters(text)
    if len(wanted) < _MIN_QUOTE:
        return None
    start = next((i for i in _places(wanted, there)
                  if _between_words(text, at, i) and _between_words(text, at, i + len(wanted))), None)
    pieces = [(0, start, len(wanted))] if start is not None else _pieces(wanted, there)
    if not pieces or not _only_misread(wanted, pieces) or not _whole_words(wanted, pieces, text, at):
        return None
    return Span(page.number, tuple((at[b], at[b + size - 1] + 1) for _, b, size in pieces))


def _places(wanted: str, there: str) -> Iterator[int]:
    """Every place where `wanted` stands in `there`."""
    start = there.find(wanted)
    while start >= 0:
        yield start
        start = there.find(wanted, start + 1)


def _between_words(text: str, at: list[int], i: int) -> bool:
    """Whether a word or a number starts or ends before letter `i` of `text`.

    Something that is no letter stands there, and it does not part the digits of one number.
    """
    if i in (0, len(at)):
        return True
    before, after = at[i - 1], at[i]
    between = text[before + 1:after]
    in_a_number = text[before].isdigit() and text[after].isdigit() and between in _NUMBER_SEPARATORS
    return bool(between) and not in_a_number


def _whole_words(wanted: str, pieces: list[tuple[int, int, int]], text: str, at: list[int]) -> bool:
    """Whether the quote starts and ends with a word of the page.

    An end of the quote that was misread may be one or two letters on the page.
    """
    (first_a, first_b, _), (last_a, last_b, size) = pieces[0], pieces[-1]
    after = len(wanted) - last_a - size
    misread = range(1, _MISREAD_LETTERS + 1)
    starts = [first_b - n for n in (misread if first_a else (0,))]
    ends = [last_b + size + n for n in (misread if after else (0,))]
    return (any(_between_words(text, at, i) for i in starts if i >= 0)
            and any(_between_words(text, at, i) for i in ends if i <= len(at)))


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
