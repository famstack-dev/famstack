"""Dated entries read one month at a time: the month, and the counts of every month.

    timeline([(date(2026, 11, 3), 1, entry), ...], "2026-11", oldest_first=True)
    # {"month": "2026-11",
    #  "entries": [the entries of November, oldest day first],
    #  "months": [{"year": 2026, "count": 10, "months": [{"month": "2026-10", "count": 1},
    #                                                    {"month": "2026-11", "count": 9}]},
    #             {"year": 2019, "count": 1, "months": [{"month": "2019-05", "count": 1}]}]}

A page that reads any kind of card by month (the diary now, a topic later)
gets the same answer from here. This module knows no diary and no card:
the caller says which day each entry stands on and in which order the
entries of one day were made (`order`, for example the time sent), and
what the entry is (a dict it has built). The caller also decides what
makes a day, so a card whose day is a guess stands on the day its page
shows.

**The order of the days is the caller's option.** `oldest_first` sorts the
days ascending, the diary's choice; `False` sorts them descending. The
entries of one day keep the order they were made in either way, because
the day's heading reads in the order it happened.

**The counts hold every month with an entry**, by year, newest year first
and the months of a year in calendar order, whichever month is asked. A
month without an entry answers its name, no entries and the same counts.
Without a month the answer is the newest month with an entry; with no
entry at all, `month` is "" and nothing else is there.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

__all__ = ["Dated", "is_month", "month_key", "timeline"]

# An entry, the day it stands on, and its place among the entries of one day.
Dated = tuple[date, int, dict[str, Any]]


def month_key(day: date) -> str:
    """The month of `day` as the answer names it: `2026-11`."""
    return f"{day:%Y-%m}"


def is_month(name: str) -> bool:
    """Whether `name` reads as a month (`2026-11`), a real one."""
    year, dash, month = name.partition("-")
    return bool(dash) and len(year) == 4 and year.isdigit() and len(month) == 2 and month.isdigit() \
        and 1 <= int(month) <= 12


def timeline(dated: list[Dated], month: str = "", *, oldest_first: bool = True) -> dict:
    """The entries of `month` (`2026-11`; the newest month with an entry when
    "") with the counts of every month, from `dated` entries.

    The days run oldest first, or newest first when `oldest_first` is false;
    the entries of a day keep the order of their `order`."""
    counts = Counter(month_key(day) for day, _, _ in dated)
    shown = month or max(counts, default="")
    chosen = sorted((d for d in dated if month_key(d[0]) == shown), key=lambda d: d[1])
    chosen.sort(key=lambda d: d[0], reverse=not oldest_first)
    return {"month": shown, "entries": [entry for _, _, entry in chosen], "months": _by_year(counts)}


def _by_year(counts: Counter) -> list[dict]:
    """The counts of every month grouped by year: newest year first, a year's months in order."""
    years: dict[int, list[dict]] = {}
    for key in sorted(counts):
        years.setdefault(int(key[:4]), []).append({"month": key, "count": counts[key]})
    return [{"year": year, "count": sum(m["count"] for m in months), "months": months}
            for year, months in sorted(years.items(), reverse=True)]
