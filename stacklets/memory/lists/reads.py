"""What a read of the lists answers: which list a name means, and which ticks belong to its history.

    groceries = list_to_read("Groceries", lists, why_no_list)
    ticked_in(14, groceries, files.archives, date(2027, 1, 1))    # the items ticked since 2026-12-19, newest first

A tick stays on its list until the night, and then moves to the archive of its month.
The history therefore needs both. It is apart from the items of the list, because an
archived tick is no longer on the list and nobody can untick it there.

No I/O of its own: the caller gives the functions that read a file.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from stack.cards.list_names import list_name, slug_named
from stack.lists import FamilyList, Item

from ..cards import Sync
from .matching import ListFile
from .request import Problem, bad_request, list_named

__all__ = ["Overview", "Shown", "list_to_read", "ticked_in"]


@dataclass(frozen=True)
class Overview:
    """Every list that the audience may read. `sync` says whether the clone has the latest of Forgejo."""

    files: Sequence[ListFile]
    sync: Sync


@dataclass(frozen=True)
class Shown:
    """One list as it is read. `history` is None when the request did not ask for it. `sync` is as in `Overview`."""

    file: ListFile
    sync: Sync
    history: tuple[Item, ...] | None = None


def list_to_read(name: str, lists: Sequence[ListFile], why_no_list: Callable[[str], str]) -> ListFile:
    """The one of `lists` that `name` means. Raises `Problem` when none does.

    The refusal quotes the name as it is spelled for a list. `why_no_list` says what is
    wrong with a file of that name that is no list. The refusal then says that.
    """
    spelled = slug_named(name, [(file.path, file.list) for file in lists]) or list_name(name)
    try:
        return list_named(spelled, lists)
    except Problem as refused:
        if refused.code == "no_list" and (why := why_no_list(spelled)):
            raise Problem(422, "broken_list", why) from None
        raise


def ticked_in(days: int, file: ListFile, archives: Callable[[Sequence[ListFile]], list[tuple[str, FamilyList]]],
              today: date) -> tuple[Item, ...]:
    """The items ticked in the last `days` days, from the list `file` and its archive. The newest comes first.

    `today` is the last of the days. A tick by hand has no day. It counts while it is on
    the list, because it can be from today. Raises `Problem` for a calendar.
    """
    if file.is_calendar:
        raise bad_request(f"{file.list.title} is a calendar. A history is for a to-do list or a checklist")
    first = (today - timedelta(days=days - 1)).isoformat()
    ticked = [item for item in file.list.items if item.done and (not item.done_on or item.done_on >= first)]
    ticked += [item for _, month in archives([file]) for item in month.items if item.done and item.done_on >= first]
    return tuple(sorted(ticked, key=lambda item: item.done_on or "9999", reverse=True))
