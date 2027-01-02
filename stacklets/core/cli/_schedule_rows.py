"""The rows of `stack core schedule list`, as a person and the agent read them.

    print_rows(entries, now, "en")
    # pills  Take the pills  homer for bart  daily 18:15  last ok  next today, Thursday, 18:15, in the evening

The next time is in the household's language, because the agent copies those
words into its answer.
"""

from __future__ import annotations

from datetime import datetime

from stack.day_words import when_in_words


def print_rows(entries: list[dict], now: datetime, language: str) -> None:
    """One line for each of `entries`, the dicts that `list --json` gives.

    `now` is in the household's zone, and each next time is shown in it.
    """
    for entry in entries:
        who = entry["by"] + (f" for {entry['for']}" if entry["for"] else "")
        print(f"{entry['name']:<18} {entry['title'][:34]:<34} {who:<20} {entry['when']:<18} "
              f"last {entry['last'] or '-':<8} next {_next(entry, now, language)}")


def _next(entry: dict, now: datetime, language: str) -> str:
    if not entry["next"]:
        return "-"
    return when_in_words(datetime.fromisoformat(entry["next"]).astimezone(now.tzinfo), now, language)
