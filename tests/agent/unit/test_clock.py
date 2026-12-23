"""The household's clock: when a message was sent, and the days ahead."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from stacklets.agent.familiar.kernel.clock import days_ahead, sent_at


def test_a_weekday_in_a_message_becomes_a_date_by_reading_it_off():
    """The model counted "Saturday" to the wrong day. The days ahead are
    listed with their dates, because then it reads the date instead of
    working it out."""
    sent = datetime(2026, 10, 17, 16, 0, tzinfo=timezone(timedelta(hours=2), "CEST"))  # a Saturday

    line = days_ahead(sent)

    assert "Sat 2026-10-17 (today)" in line
    assert "Sun 2026-10-18 (tomorrow)" in line
    assert "Sat 2026-10-24" in line
    assert "Sun 2026-10-25" not in line


def test_a_message_after_midnight_is_about_the_households_new_day():
    """The bot runs in UTC. At 01:12 in Berlin it is Sunday there, not
    Saturday. "Tomorrow" in a message sent then is Monday. Because of this,
    the days are counted in the household's timezone."""
    sent = sent_at(1792278756000, "Europe/Berlin")  # 2026-10-17 23:12:36 UTC

    assert "Sun 2026-10-18 (today)" in days_ahead(sent)
    assert "Mon 2026-10-19 (tomorrow)" in days_ahead(sent)


def test_without_a_timezone_the_message_time_stays_as_it_was_sent():
    assert sent_at(1792278756000, "").utcoffset() == timedelta(0)


def test_an_unknown_timezone_falls_back_to_utc():
    assert sent_at(1792278756000, "Mars/Olympus").utcoffset() == timedelta(0)
