"""One source of a card, as the card page's Details list shows it.

A card's sidecar records each message it was made from: who sent it and
when. The page says it as History does, the person's name and the day in
words, so "marge · 2026-11-11T08:30:00+00:00" reads "Marge · yesterday".

    source_html({"person": "marge", "time": "2026-11-11T08:30:00+00:00", "quote": "Buy charcoal."},
                name="Marge", today=date(2026, 11, 12), language="en")
    # '<p class="source-sender">Marge · yesterday</p><blockquote><p>Buy charcoal.</p></blockquote>'

It lives apart from `card_page.py` because that module draws the whole
page; this one only turns a source into HTML. Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from html import escape

from memory_ui.text import to_html
from memory_ui.words import day_of, plain_day

__all__ = ["source_html"]


def source_html(source: Mapping, *, name: str, today: date, language: str,
                said: str | None = None) -> str:
    """The source's line (`name`, then its day) and its quote, or `said` in
    the quote's place. A source with no person or no day leaves that part
    out; one with neither has no line."""
    said = str(source.get("quote") or "") if said is None else said
    day = day_of(source.get("time"))
    when = plain_day(day, today=today, language=language) if day else ""
    by = " · ".join(part for part in (name if source.get("person") else "", when) if part)
    return (f'<p class="source-sender">{escape(by)}</p>' if by else "") + \
        (f"<blockquote>{to_html(said)}</blockquote>" if said else "")
