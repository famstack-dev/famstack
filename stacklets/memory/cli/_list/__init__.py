"""The parts of `stack memory list` that have a module of their own.

    from ._list import OwnCalendar, mark_items

| Module | What it holds |
|---|---|
| `marks.py` | a request to the curator's lists API: an add, a move, a tick, an untick or a remove |
| `own_calendar.py` | a person's own calendar, for `--private` |

`list.py` has the command line and the verbs that edit a list on the host.
The underscore keeps the CLI loader from registering this package as a command.
"""

from __future__ import annotations

from .own_calendar import NotKept, OwnCalendar, Shown, keeper_of, shown_to
from .marks import combined, mark_items, place_items, told

__all__ = ["NotKept", "OwnCalendar", "Shown", "combined", "keeper_of", "mark_items", "place_items",
           "shown_to", "told"]
