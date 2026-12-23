"""The household's clock, as the model is told it with every message.

The containers run in UTC, and the model counts weekdays badly. Asked on
a Saturday for "Saturday", it named the wrong date. It had counted the
calendar's weekdays wrong. Because of this, each message comes with
the time it was sent on the family's clock. The week ahead comes with
its dates too. The model reads a date off instead of working it out.

    sent = sent_at(event.server_timestamp, "Europe/Berlin")
    when_sent(sent)    # "Sent Saturday, 2026-10-17 09:00 (CEST)."
    days_ahead(sent)   # "Days: Sat 2026-10-17 (today), Sun 2026-10-18 (tomorrow), ..."

A worked example. Marge writes "What's on Saturday?" on Thursday
29 October 2026 at 23:30 in Berlin. The server's clock says 22:30 UTC.
`sent_at` reads it as 23:30 on the family's clock, and the model gets
"Days: Thu 2026-10-29 (today), Fri 2026-10-30 (tomorrow), Sat 2026-10-31,
...". It reads Saturday's date off that line.

The line is in English in every household, because it is for the model
and not for a person.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = ["DAYS_AHEAD", "days_ahead", "sent_at", "when_sent"]

# A week ahead: "on Saturday" and "next Friday" need no more.
DAYS_AHEAD = 7


def sent_at(server_ms: int, timezone_name: str) -> datetime:
    """When a message was sent, on the household's clock.

    The time is read in the household's timezone (famstack's `[core]
    timezone`), because "today" and "tomorrow" are the family's. Without one, or
    with one the system does not know, it stays in UTC.

    >>> sent_at(1793313000000, "Europe/Berlin").isoformat()
    '2026-10-29T23:30:00+01:00'
    >>> sent_at(1793313000000, "Mars/Olympus").isoformat()
    '2026-10-29T22:30:00+00:00'
    """
    try:
        zone = ZoneInfo(timezone_name) if timezone_name else UTC
    except ZoneInfoNotFoundError:
        zone = UTC
    return datetime.fromtimestamp(server_ms / 1000, zone)


def days_ahead(now: datetime) -> str:
    """Today and the week after it, each weekday with its date.

    >>> days_ahead(datetime(2026, 10, 29, 23, 30))[:76]
    'Days: Thu 2026-10-29 (today), Fri 2026-10-30 (tomorrow), Sat 2026-10-31, Sun'
    """
    days = []
    for n in range(DAYS_AHEAD + 1):
        day = (now + timedelta(days=n)).date()
        label = {0: " (today)", 1: " (tomorrow)"}.get(n, "")
        days.append(f"{day:%a %Y-%m-%d}{label}")
    return "Days: " + ", ".join(days) + "."


def when_sent(now: datetime) -> str:
    """When the message was sent, on the household's clock.

    The line stays with its message in the history. Thus it also dates
    every earlier message, for "what did we say yesterday".

    >>> when_sent(sent_at(1793313000000, "Europe/Berlin"))
    'Sent Thursday, 2026-10-29 23:30 (CET).'
    """
    return f"Sent {now:%A, %Y-%m-%d %H:%M} ({now.tzname()})."
