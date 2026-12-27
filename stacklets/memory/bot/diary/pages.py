"""What a diary page shows of an entry, and how the diary's months are named.

    distills(entry)              # True: the gist, the quotes, the folded transcript
    addressee_of(entry)          # "Bart", or "" for none
    month_digest(month_entries)  # changes when the month's entries do

The page itself is core's (`memory_home/diary/`). It draws the fields of
`overview.diary_view`, which decides them here.
"""

from __future__ import annotations

import hashlib
from datetime import date

from .entries import DISTILL_MIN_WORDS, Entry

DIARY_DIR = "diary"


def distills(entry: Entry) -> bool:
    """Whether a page shows the distilled view for this entry.

    Without a gist the full text is the only faithful rendering. Short
    entries are already the right amount of detail. A distilled entry
    therefore has a gist and a long body.

    A message addressed to one person never distills, whatever its length.
    (An addressee who is the sender is a misread and does not count.) It is
    a personal message. The diary posts it whole, with the addressee in its
    heading.
    """
    return (bool(entry.gist)
            and not addressee_of(entry)
            and len(entry.body.split()) >= DISTILL_MIN_WORDS)


def addressee_of(entry: Entry) -> str:
    """Whom the entry is for, as the message names them ("Bart", "kids"). "" for
    none.

    A message whose addressee resolves to its own sender has none, because
    that is a misread and not a dedication.

        addressee_of(entry)   # 'Bart' for a note Lisa sent to Bart; '' when she "sent it to Lisa"
    """
    to = (entry.addressee or "").strip()
    return to if to and to.lower() != entry.sender.lower() else ""


def year_key(on: date) -> str:
    return on.strftime("%Y")


def month_key(on: date) -> str:
    """A month's number, "03": with the year it names the month, `2026-03`."""
    return on.strftime("%m")


def month_digest(entries) -> str:
    """A fingerprint of everything a month's text is written from: who, when,
    and the words, including replies attached later.

    A text kept with this digest is current while the digest stays. The
    paragraphs that releases up to 0.5 kept in `summaries.json` carry it too
    (`aibox.store.wiki_paragraph`). Its parts must therefore not change.
    """
    parts = []
    for entry in sorted(entries, key=lambda e: (e.on, e.at)):
        parts.append("\x1f".join([
            ",".join(entry.event_ids), entry.on.isoformat(),
            entry.confidence, entry.sender, entry.body,
            "|".join(f"{who}:{text}" for who, text in entry.comments),
        ]))
    return hashlib.sha256("\x1e".join(parts).encode("utf-8")).hexdigest()
