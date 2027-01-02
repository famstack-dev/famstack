"""When something happens, in words: which day word, weekday, date and part of the day it gets."""

from __future__ import annotations

from datetime import datetime

import pytest
from stack.day_words import when_in_words

NOW = datetime(2026, 12, 31, 23, 30)  # a Thursday, half an hour before the new year


@pytest.mark.parametrize("moment, words", [
    (datetime(2026, 12, 31, 23, 45), "heute, Donnerstag, 23:45 Uhr, nachts"),
    (datetime(2027, 1, 1, 0, 0), "morgen, Freitag, 00:00 Uhr, nachts"),
    (datetime(2027, 1, 2, 9, 0), "Samstag, 09:00 Uhr, morgens"),
    (datetime(2027, 1, 6, 9, 0), "Mittwoch, 09:00 Uhr, morgens"),
    # A week ahead has today's weekday, and only the date tells the two apart.
    (datetime(2027, 1, 7, 9, 0), "Donnerstag, 7. Januar, 09:00 Uhr, morgens"),
])
def test_the_day_is_named_so_that_no_other_day_fits(moment, words):
    assert when_in_words(moment, NOW, "de") == words


@pytest.mark.parametrize("clock, part", [
    ("04:59", "nachts"), ("05:00", "morgens"), ("11:59", "morgens"), ("12:00", "nachmittags"),
    ("17:59", "nachmittags"), ("18:00", "abends"), ("21:59", "abends"), ("22:00", "nachts"),
])
def test_each_time_has_its_part_of_the_day(clock, part):
    moment = datetime.fromisoformat(f"2027-01-01T{clock}")

    assert when_in_words(moment, NOW, "de") == f"morgen, Freitag, {clock} Uhr, {part}"


@pytest.mark.parametrize("language", ["en", "EN-GB", "fr", ""])
def test_a_household_without_words_of_its_own_reads_english(language):
    assert when_in_words(datetime(2027, 1, 1, 18, 15), NOW, language) == "tomorrow, Friday, 18:15, in the evening"
