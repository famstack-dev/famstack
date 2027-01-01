"""When something happens, in the words people say: the day, the time and the part of the day.

    now = datetime(2026, 12, 31, 9, 0)                             # a Thursday
    when_in_words(datetime(2027, 1, 1, 18, 15), now, "de")         # "morgen, Freitag, 18:15 Uhr, abends"
    when_in_words(datetime(2027, 1, 1, 18, 15), now, "en")         # "tomorrow, Friday, 18:15, in the evening"

A language model reads these lines and copies the words. A model that puts a
bare "18:15" into words itself can get it wrong.
"""

from __future__ import annotations

from datetime import date, datetime

from ..ai.language import language_code

__all__ = ["when_in_words"]

# A household in any other language reads the English words.
_WORDS = {
    "de": {"today": "heute", "tomorrow": "morgen",
           "weekdays": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
           "months": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
                      "Oktober", "November", "Dezember"),
           "date": "{day}. {month}", "clock": "{clock} Uhr",
           "morning": "morgens", "afternoon": "nachmittags", "evening": "abends", "night": "nachts"},
    "en": {"today": "today", "tomorrow": "tomorrow",
           "weekdays": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
           "months": ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                      "October", "November", "December"),
           "date": "{day} {month}", "clock": "{clock}",
           "morning": "in the morning", "afternoon": "in the afternoon", "evening": "in the evening",
           "night": "at night"},
}
# The hour each part of the day starts, latest first. Before the first one it is still night.
_PARTS = ((22, "night"), (18, "evening"), (12, "afternoon"), (5, "morning"), (0, "night"))
# From this many days ahead, the weekday alone would name an earlier day.
_NEXT_WEEK = 7


def when_in_words(moment: datetime, now: datetime, language: str) -> str:
    """The day, the time and the part of the day of `moment`.

    `moment` is `now` or later. Pass both in the household's zone.
    `language` is the household's (`[core] language`).
    """
    words = _WORDS.get(language_code(language), _WORDS["en"])
    part = next(name for start, name in _PARTS if moment.hour >= start)
    return ", ".join([*_day(moment.date(), now.date(), words),
                      words["clock"].format(clock=f"{moment:%H:%M}"), words[part]])


def _day(day: date, today: date, words: dict) -> list[str]:
    """The day's words: "morgen" and "Freitag", "Sonntag" alone, or "Freitag" and "22. Januar"."""
    weekday, ahead = words["weekdays"][day.weekday()], (day - today).days
    if ahead in (0, 1):
        return [words["tomorrow" if ahead else "today"], weekday]
    if ahead < _NEXT_WEEK:
        return [weekday]
    return [weekday, words["date"].format(day=day.day, month=words["months"][day.month - 1])]
