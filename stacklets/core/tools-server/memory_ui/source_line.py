"""One source of a card, as the card page's Details list shows it.

A card's sidecar records each message it was made from: who sent it and
when. The page says it as History does, the person's name and the day in
words, so "marge · 2026-11-11T08:30:00+00:00" reads "Marge · yesterday".

    source_html({"person": "marge", "time": "2026-11-11T08:30:00+00:00", "quote": "Buy charcoal."},
                name="Marge", now=now, language="en")  # now: 12 Nov 2026
    # '<p class="source-sender">Marge · yesterday</p><blockquote><p>Buy charcoal.</p></blockquote>'

It lives apart from `card_page.py` because that module draws the whole
page; this one only turns a source into HTML. Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from html import escape

from memory_ui.text import to_html
from memory_ui.words import in_zone, plain_day

__all__ = ["source_html"]


def source_html(source: Mapping, *, name: str, now: datetime, language: str,
                said: str | None = None) -> str:
    """The source's line (`name`, then its day in `now`'s zone, as History
    says it) and its quote, or `said` in the quote's place. A source with no
    person, no time or an unreadable one leaves that part out; one with neither has no line."""
    said = str(source.get("quote") or "") if said is None else said
    try:
        when = plain_day(in_zone(str(source["time"]), now=now).date(), today=now.date(), language=language)
    except (KeyError, ValueError):   # no time, or one that is no ISO time: the line says no day
        when = ""
    by = " · ".join(part for part in (name, when) if part)
    return (f'<p class="source-sender">{escape(by)}</p>' if by else "") + \
        (f"<blockquote>{to_html(said)}</blockquote>" if said else "")
