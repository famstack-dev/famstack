"""The parts of `stack memory list` that have a module of their own.

    from ._list import OwnCalendar, mark_items

| Module | What it holds |
|---|---|
| `marks.py` | a request to the curator's lists API: an add, a move, a tick, an untick or a remove |
| `reads.py` | `show` as a client of the lists API: every list, or one with its history |
| `printed.py` | what `show` prints |
| `own_calendar.py` | a person's own calendar, for `--private` |

`list.py` has the command line and the verbs that edit a list on the host.
The underscore keeps the CLI loader from registering this package as a command.
"""

from __future__ import annotations

from .marks import combined, mark_items, place_items, told
from .own_calendar import NotKept, OwnCalendar, keeper_of, shown_to
from .printed import print_list, print_lists
from .reads import HISTORY_DAYS, every_list, one_list

__all__ = ["HISTORY_DAYS", "NotKept", "OwnCalendar", "combined", "every_list", "keeper_of", "mark_items", "one_list",
           "place_items", "print_list", "print_lists", "shown_to", "told"]
