"""The diary month's "month in short" box: the kept text, with its stamp, in the household's words.

    month_box(answer, context, route="managed")

`answer["box"]` is `{"text": ..., "written": "2026-11-26", "newer": 2}` or None. The
text is kept by the memory, never written here: the page does not ask the AI. No
`box` field (an older memory service), None, or an empty text draws nothing.
An odd `written` or `newer` draws nothing too. `newer` entries after the text was written make the stamp the older text's.

Pure: no I/O.
"""

from __future__ import annotations

from datetime import date

from memory_home.items import Context
from memory_home.words import counted, words
from memory_ui import aibox

__all__ = ["month_box"]


def month_box(answer: dict, context: Context, *, route: str = "") -> str:
    """The box of the month in `answer`, or "" when it has none; `route` is the AI's (`ai_route.of`)."""
    kept = answer.get("box")
    if not isinstance(kept, dict) or not kept.get("text"):
        return ""
    w = words(context.language)["diary"]["box"]
    try:
        day = _day(str(kept.get("written", "")), context)
        newer = int(kept.get("newer") or 0)
    except (ValueError, TypeError):  # a date or a count that is none: no box, never an error
        return ""
    more = (w["show_all"], w["show_less"])
    if newer > 0:
        return aibox.box(text=kept["text"], label=w["label"], stamp=counted(newer, w["newer"]),
                         tip=w["tip"].format(day=day), ident="month-box", more=more)
    return aibox.box(text=kept["text"], label=w["label"], stamp=w["written"][route if route in w["written"] else ""].format(day=day), ident="month-box", more=more)


def _day(written: str, context: Context) -> str:
    """`2026-11-26` as "26 November" ("26. November"), in the household's language."""
    card = words(context.language)["card"]
    when = date.fromisoformat(written[:10])
    return card["date"].format(day=when.day, month=card["months"][when.month - 1])
