"""A timeline of dated cards, one month at a time: the months to step through and the days.

    from memory_ui import timeline

    nav = timeline.months_nav(answer, address=lambda month: f"/memory/notes/{month}", labels=labels)
    body = timeline.days(answer["entries"], heading=day_heading,
                         draw=lambda entry: items.row(entry, context, when=""))

The memory's overview answers a month with `month` (`2026-11`), `entries`
(each with a `day`) and `months` (the counts of every month, by year, newest
year first). This package draws that shape and nothing about what an entry
is: the caller gives the address of a month, the labels in its language, the
heading of a day and the drawing of one entry. The family diary is one
caller; any list of dated cards can be another.

Pure: no I/O.
"""

from memory_ui.timeline.days import day_blocks, days
from memory_ui.timeline.months import Labels, months_nav

__all__ = ["Labels", "day_blocks", "days", "months_nav"]
