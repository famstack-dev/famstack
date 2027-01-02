"""The fields of a `remind` call, read as the scheduler takes them.

    time_asked({"at": "2026-11-03T17:00", "repeat": "weekly"})    # "weekly tue 17:00"
    name_asked({"name": "remind-homer-3f9a1c"})                   # "remind-homer-3f9a1c"

Adding a reminder (`reminders.py`) and moving one (`moves.py`) read the same
fields. A field that cannot be read raises a ValueError. Its one line names the
field and gives an example, because the model repairs its call from it.
"""

from __future__ import annotations

import re
from datetime import datetime

__all__ = ["clock_in", "field", "name_asked", "time_asked"]

# The scheduler's weekdays, Monday first (`lib/stack/schedule.py`).
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# A local time as the tool asks for it.
_AT = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?")
# A clock time, which a daily reminder and a move may give alone.
_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def time_asked(fields: dict) -> str:
    """The scheduler's time for the time fields. Raises ValueError naming the field."""
    at, minutes = field(fields, "at"), field(fields, "in_minutes")
    repeat = field(fields, "repeat").lower()
    if minutes:
        if at or repeat:
            raise ValueError('give `at` or `in_minutes`, not both: e.g. "in_minutes": 10.')
        if not minutes.isdigit() or int(minutes) < 1:
            raise ValueError(f'`in_minutes` must be a whole number of minutes, e.g. '
                             f'"in_minutes": 10, not {minutes!r}.')
        return f"in {int(minutes)}m"
    if repeat not in ("", "daily", "weekly"):
        raise ValueError(f'`repeat` must be "daily" or "weekly", e.g. "repeat": "daily", '
                         f"not {repeat!r}.")
    if not at:
        raise ValueError('no time: give `at` as local time, e.g. "at": "2026-11-03T08:00", '
                         'or `in_minutes`, e.g. "in_minutes": 10.')
    if repeat == "daily" and (clock := clock_in(at)):
        return f"daily {clock}"
    try:
        when = datetime.fromisoformat(at) if _AT.fullmatch(at) else None
    except ValueError:
        when = None
    if when is None:
        raise ValueError(f'`at` must be local time as YYYY-MM-DDTHH:MM, e.g. '
                         f'"at": "2026-11-03T08:00", not {at!r}.')
    clock = when.strftime("%H:%M")
    if repeat == "daily":
        return f"daily {clock}"
    if repeat == "weekly":
        return f"weekly {_DAYS[when.weekday()]} {clock}"
    return f"at {when.strftime('%Y-%m-%d')} {clock}"


def clock_in(at: str) -> str:
    """`at` as HH:MM when it is a clock time alone, else ""."""
    clock = _CLOCK.fullmatch(at)
    return f"{int(clock[1]):02d}:{clock[2]}" if clock else ""


def name_asked(fields: dict) -> str:
    """The name of the reminder to move or remove."""
    if name := field(fields, "name"):
        return name
    raise ValueError('`name` is missing: the reminder\'s name, e.g. "name": "remind-homer-3f9a1c".')


def field(fields: dict, name: str) -> str:
    """A field's value as text, "" when it is missing or empty.

    Raises ValueError for a value that is no text or whole number. It names the field."""
    value = fields.get(name)
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"`{name}` must be text or a whole number, not {value!r}.")  # noqa: TRY004, the tool reports a ValueError
    return str(value).strip()
