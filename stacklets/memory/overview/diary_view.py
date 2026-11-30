"""The answer for the family diary: one month of it, its entries in full, in one reply.

    diary_view(diary_cards, "2026-11")
    # {"month": "2026-11",
    #  "entries": [{"id": "diary-9f2c", "day": "2026-11-28", "time": "2026-11-28T07:30:00Z",
    #               "sender": "lisa", "addressee": "bart", "distilled": False, "kind": "voice",
    #               "mode": "monologue", "duration_ms": 70000,
    #               "title": "First recital", "gist": "Lisa tells ...", "moments": ["..."],
    #               "body": "...", "replies": [{"person": "bart", "words": "Proud!"}],
    #               "sources": [...], "made": {...}, "confidence": "sent", "basis": "",
    #               "recorded_on": "", "entry_id": "b48902f591"}, ...],
    #  "months": [{"year": 2026, "count": 10, "months": [...]}, ...],
    #  "recorded_by": ["homer", "bart", "marge", "lisa"]}

`views._diary` calls it with the diary cards the audience may read, and the
diary page then draws and never asks twice. The months and their order
come from the neutral timeline (`timeline.py`); this module adds what only
the diary knows: which day a card stands on, the entry's fields as the
wiki's month page shows them, and who recorded in the month.

**The entry is the card read back.** `bot/diary/card.py` turns the card file
and its sidecar into the entry the wiki renders (`parse`, `to_entry`), so
both surfaces show the same gist, the same verified quotes (`verify_moments`)
and the same words. Where the wiki turns those into markdown, this answer
keeps them as fields. `basis` is the sentence that says how the day was
found, and only an entry whose day nobody could tell carries it, because
the page explains that day and no other. `recorded_on` is the day the first
message was sent, and only an entry recorded a week or more after its day
carries it: a memory told long afterwards says so.

**The wiki decides what the page shows.** `addressee` is empty when the
message names its own sender, and `distilled` says that the page shows the
gist, the verified quotes and the folded transcript in place of the whole
body: a gist, no addressee, and a body of `DISTILL_MIN_WORDS` or more. Both
come from the wiki's own functions (`bot.diary.pages`), so the month page
draws what the answer says and holds no rule of its own.

**Who recorded** is each sender of the month's entries once, in the order
they first appear on the page. A sender is an account and so a fact;
whom an entry is for is the model's reading and is no part of it.

A card that does not read back (its file has lost its day, or its header
does not parse) is no entry: the month shows the cards it can read, and
the counts and the total count only those, so they agree with the entries.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from stack.cards.sources import UNKNOWN
from stack.frontmatter import FrontmatterError

from ..bot.diary.card import Card as DiaryCard
from ..bot.diary.card import parse, to_entry
from ..bot.diary.pages import addressee_of, distills
from ..graph import Card
from .timeline import Dated, timeline

__all__ = ["RECORDED_LATE_DAYS", "diary_view"]

# An entry sent this many days after its day or later says when it was recorded.
RECORDED_LATE_DAYS = 7


def diary_view(cards: list[Card], month: str = "") -> dict:
    """The answer for `month` (`2026-11`, the newest month with an entry when "")
    from the diary `cards` the audience may read: `month`, `entries`, `months`,
    `recorded_by` and `counts` (the entries read, by type). An empty diary
    answers no month, no entry and no count."""
    dated: list[Dated] = [found for card in cards if (found := _dated(card)) is not None]
    answer = timeline(dated, month, oldest_first=True)
    answer["recorded_by"] = list(dict.fromkeys(e["sender"] for e in answer["entries"] if e["sender"]))
    answer["counts"] = {"diary": len(dated)} if dated else {}
    return answer


def _dated(card: Card) -> Dated | None:
    """The card's entry with the day it stands on and the time it was sent, or None for a
    card that does not read back."""
    try:
        read = parse(card.text, json.dumps(card.sidecar or {}))
    except (FrontmatterError, ValueError):
        return None
    return read.on, read.at, _entry(card, read)


def _entry(card: Card, read: DiaryCard) -> dict:
    """The entry of the graph's `card`, read back as `read`: the fields the month page draws."""
    entry = to_entry(read)
    first = (read.originals or [None])[0]
    sent = first.time if first is not None and first.time != UNKNOWN else ""
    return {"id": card.id, "entry_id": read.entry_id, "day": read.on.isoformat(), "time": sent,
            "sender": read.sender, "addressee": addressee_of(entry), "distilled": distills(entry),
            "kind": read.kind, "mode": read.mode,
            "duration_ms": read.duration_ms, "title": read.title, "gist": entry.gist,
            "moments": entry.moments, "body": read.body,
            "replies": [{"person": who, "words": words} for who, words in read.replies],
            "sources": [s.shown() for s in read.sources], "made": dict((card.sidecar or {}).get("made") or {}),
            "confidence": read.confidence,
            "basis": entry.basis if read.confidence == "uncertain" else "",
            "recorded_on": _recorded_on(read.on, sent)}


def _recorded_on(day: date, sent: str) -> str:
    """The day the first message was sent, when it was `RECORDED_LATE_DAYS` or more after `day`; else "".

        _recorded_on(date(2026, 11, 22), "2027-01-15T11:00:00Z")   # '2027-01-15'
    """
    try:
        sent_on = datetime.fromisoformat(sent.replace("Z", "+00:00")).date()
    except ValueError:
        return ""
    return sent_on.isoformat() if (sent_on - day).days >= RECORDED_LATE_DAYS else ""
