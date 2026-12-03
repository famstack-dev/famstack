"""The head of a diary month: the kicker, the month's name and what the month holds.

    head(answer, context)
    # kicker "Family diary", title "November 2026",
    # facts "9 entries so far · recorded by Lisa, Marge, Homer and Bart"

"so far" is said only of the current month, because only it can still
grow. A month with no entry says "No entries". The people who recorded are
the senders of the month's entries, by the names the household uses.

Pure: no I/O.
"""

from __future__ import annotations

from html import escape

from memory_home.frame import page_head
from memory_home.items import Context, person_name
from memory_home.words import counted, words

__all__ = ["head", "month_title"]


def month_title(month: str, context: Context) -> str:
    """`2026-11` as "November 2026", in the household's language."""
    names = words(context.language)["card"]["months"]
    return f"{names[int(month[5:]) - 1]} {month[:4]}"


def head(answer: dict, context: Context) -> str:
    """The head of the month the `answer` holds."""
    w = words(context.language)["diary"]
    month = answer["month"]
    entries = len(answer.get("entries", []))
    if not entries:
        facts = w["no_entries"]
    else:
        facts = counted(entries, w["entries"])
        if month == f"{context.today:%Y-%m}":
            facts += f' {w["so_far"]}'
        recorded = [person_name(p, context) for p in answer.get("recorded_by", [])]
        if recorded:
            facts += f' · {w["recorded_by"]} {_names(recorded, w["and"])}'
    return page_head("diary", w["kicker"], month_title(month, context), escape(facts))


def _names(names: list[str], joiner: str) -> str:
    """"Lisa", "Lisa and Marge", "Lisa, Marge and Homer"."""
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} {joiner} {names[-1]}'
