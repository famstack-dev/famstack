"""The sheet of the diary's month page: the head, the months, the days.

    title, sheet = sheet(answer, context, chat_server="simpson")

The days are the timeline's (`memory_ui.timeline`), each entry read in full
(`entries.py`): its recording, its words, its replies and its links. The month's box (`month_box.py`) sits between the months and the first day. A month
with no entry shows the head and the months with a line saying so. A diary with no month at all is
the empty diary (`empty.py`).

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, tzinfo
from html import escape

from memory_home import addresses
from memory_home.diary.empty import empty
from memory_home.diary.entries import entry
from memory_home.diary.head import head, month_title
from memory_home.diary.month_box import month_box
from memory_home.items import Context
from memory_home.words import words
from memory_ui import timeline

__all__ = ["sheet"]


def sheet(answer: dict, context: Context, *, chat_server: str, media: Mapping[str, Mapping | None],
          zone: tzinfo | None = None, route: str = "") -> tuple[str, str]:
    """(the tab's title, the sheet) of the overview `answer` of the diary; `chat_server`
    is the chat's server name, which the empty diary's button and each entry's link into the room
    need; `media` is the media store's record of each file; `zone` is the time zone of the times; `route` is the AI's (`memory_ui.ai_route`),
    which the month's box names."""
    if not answer.get("months"):
        return empty(context, chat_server=chat_server)
    w = words(context.language)
    labels = timeline.Labels(nav=w["diary"]["nav"], no_earlier=w["diary"]["no_earlier"],
                             no_later=w["diary"]["no_later"], years=w["diary"]["years"],
                             months=w["card"]["months"], entries=w["diary"]["entries"])
    nav = timeline.months_nav(answer, address=_address, labels=labels)
    entries = answer.get("entries", [])
    body = (timeline.day_blocks(entries, heading=lambda day: _day(day, context),
                                draw=lambda item: entry(item, context, media=media, zone=zone))
            or f'<p class="empty-text">{escape(w["diary"]["month_empty"])}</p>')
    return month_title(answer["month"], context), (
        f'<article class="sheet home diary">{head(answer, context)}{nav}{month_box(answer, context, route=route)}<div class="days">{body}</div></article>')


def _address(month: str) -> str:
    """The page of `month` (`2026-11`)."""
    return addresses.diary(month)


def _day(day: date, context: Context) -> str:
    """"Saturday, 28 November", in the household's language."""
    card = words(context.language)["card"]
    return f'{card["weekdays"][day.weekday()]}, ' + card["date"].format(day=day.day, month=card["months"][day.month - 1])

