"""The months of a timeline: the steps to the next month with entries, the year's strip and the years.

    labels = Labels(nav="Months", no_earlier="No earlier month", no_later="No later month",
                    years="Years", months=("January", ...), entries=("1 entry", "{n} entries"))
    months_nav({"month": "2026-11", "months": [...]}, address=lambda m: f"/memory/diary/{m[:4]}/{m[5:]}",
               labels=labels)

Three rows, each a different way to move:

- **Steps.** The nearest month before and after the shown one that has
  entries, so a month without any is skipped. At the ends the step is plain
  text ("No later month").
- **Strip.** The twelve months of the shown month's year with their counts.
  A month without an entry is dashed text, not a link, and the shown month
  is marked, also when it has no entry.
- **Years.** Each year with its count, linking to its newest month with an
  entry.

A step names the year only when it is not the shown month's year. The
shown month is told by its name (`2026-11`); `address` turns a name into
the page's address. Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from html import escape

__all__ = ["Labels", "months_nav"]

# The strip writes a month with the first letters of its name.
SHORT_MONTH = 3
# The strip shows a month with no entry as this.
NO_COUNT = "–"


@dataclass(frozen=True)
class Labels:
    """The words of the months' rows in the page's language: `nav` and `years` name the
    rows for a screen reader, `months` are the twelve month names, `entries` the
    singular and plural of the count ("1 entry", "{n} entries")."""

    nav: str
    no_earlier: str
    no_later: str
    years: str
    months: tuple[str, ...]
    entries: tuple[str, str]


def months_nav(answer: dict, *, address: Callable[[str], str], labels: Labels) -> str:
    """The three rows for the overview `answer`, "" while no month has an entry."""
    counts = {m["month"]: m["count"] for year in answer.get("months", []) for m in year["months"]}
    if not counts:
        return ""
    shown = answer.get("month", "")
    return (f'<nav class="months" aria-label="{escape(labels.nav)}">'
            + _steps(shown, sorted(counts), address, labels)
            + _strip(shown, counts, address, labels)
            + _years(shown, answer["months"], address, labels) + "</nav>")


def _steps(shown: str, filled: list[str], address, labels: Labels) -> str:
    before = [m for m in filled if m < shown]
    after = [m for m in filled if m > shown]
    back = (f'<a href="{escape(address(before[-1]))}">‹ {escape(_step_name(before[-1], shown, labels))}</a>'
            if before else f'<span>‹ {escape(labels.no_earlier)}</span>')
    forward = (f'<a href="{escape(address(after[0]))}">{escape(_step_name(after[0], shown, labels))} ›</a>'
               if after else f'<span>{escape(labels.no_later)} ›</span>')
    return f'<div class="steps">{back}{forward}</div>'


def _step_name(month: str, shown: str, labels: Labels) -> str:
    """The month's name, with its year when that is not the shown month's."""
    name = labels.months[int(month[5:]) - 1]
    return name if month[:4] == shown[:4] else f"{name} {month[:4]}"


def _strip(shown: str, counts: dict[str, int], address, labels: Labels) -> str:
    year = shown[:4] or max(counts)[:4]
    cells = []
    for number, name in enumerate(labels.months, start=1):
        month, count = f"{year}-{number:02d}", counts.get(f"{year}-{number:02d}", 0)
        mark = ' aria-current="page"' if month == shown else ""
        text = f'{escape(name[:SHORT_MONTH])}<small>{count or NO_COUNT}</small>'
        cells.append(f'<a href="{escape(address(month))}"{mark}>{text}</a>' if count
                     else f'<span{mark}>{text}</span>')
    return f'<div class="strip">{"".join(cells)}</div>'


def _years(shown: str, years: list[dict], address, labels: Labels) -> str:
    links = []
    for year in years:
        newest = year["months"][-1]["month"]
        mark = ' aria-current="page"' if newest[:4] == shown[:4] else ""
        text = f'{year["year"]} · {_counted(year["count"], labels.entries)}'
        links.append(f'<a href="{escape(address(newest))}"{mark}>{escape(text)}</a>')
    return f'<p class="years" aria-label="{escape(labels.years)}">{" ".join(links)}</p>'


def _counted(n: int, forms: tuple[str, str]) -> str:
    return forms[0] if n == 1 else forms[1].format(n=n)
