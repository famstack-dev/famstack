"""The days of a month: a heading for each day with entries, and its entries under it.

    days(answer["entries"], heading=lambda day: f"{day:%A}, {day.day} {day:%B}",
         draw=lambda entry: items.row(entry, context, when=""))

The entries come in the order the memory gives them, oldest day first, and
a day's entries stay together in that order. This module draws no entry
itself: `draw` turns one entry into the HTML of a list item, so the entry
looks as it does on any other list of cards.

Why two functions: a day's entries sit in a different container, by what
`draw` gives. `days` is for list items (`items.row`) and wraps them in a
`<ul class="fl-rows">`. `day_blocks` is for whole blocks, such as the
diary's `<article>`, and wraps them in a `<div class="entries">`. A list
item outside a list, or an article inside one, is invalid markup, so the
caller picks the function that matches its `draw`. The grouping by day is
one private function that both share.

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from html import escape
from itertools import groupby

__all__ = ["day_blocks", "days"]


def days(entries: list[dict], *, heading: Callable[[date], str], draw: Callable[[dict], str]) -> str:
    """The days of `entries` (each with a `day`, `2026-11-28`): per day a heading
    `heading(day)` and a list of `draw(entry)`, which gives a list item. "" for no entry."""
    return _by_day(entries, heading, draw, ('<ul class="fl-rows">', "</ul>"))


def day_blocks(entries: list[dict], *, heading: Callable[[date], str], draw: Callable[[dict], str]) -> str:
    """As `days`, for a `draw` that gives a whole block (an `<article>`): the blocks of a
    day sit in a `<div class="entries">`, not in a list."""
    return _by_day(entries, heading, draw, ('<div class="entries">', "</div>"))


def _by_day(entries: list[dict], heading: Callable[[date], str], draw: Callable[[dict], str],
            around: tuple[str, str]) -> str:
    return "".join(
        f'<h2 class="day">{escape(heading(date.fromisoformat(day)))}</h2>'
        f'{around[0]}{"".join(draw(entry) for entry in group)}{around[1]}'
        for day, group in groupby(entries, key=lambda entry: entry["day"]))
