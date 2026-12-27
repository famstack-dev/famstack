"""The words a family reads in the diary, in the household language.

    configure_language("en")          # once per run, from LANGUAGE
    phrase("vocab_people")            # "The people in this family are {names}."
    day_label(date(2026, 9, 20))      # "Sunday, 20 September 2026"
    kind_label(entry)                 # "Voice note, 2:05"

Every string a family member reads on a page comes from the table here. The
compiler selects the household language once, at startup, with
`configure_language`. English is the default and the test baseline. The
selection is process state. The other modules ask for a phrase when they
render (`phrase`) and never keep a copy of the table. A language selected
later therefore still reaches them.

`configure_language` also selects the language of the dating sentences
(`dating.configure_language`), which keep their own table.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

from . import dating

if TYPE_CHECKING:
    from .entries import Entry


# ── Language ──────────────────────────────────────────────────────────
#
# Every string a family member reads on a page comes from this table.
# The compiler selects the household language once, at startup, via
# configure_language(). English is the default and the test baseline.
# Other modules read it through `phrase` when they render, because
# `configure_language` replaces the table a copy would still point at.

_STRINGS = {
    "en": {
        "and": "and",
        "months": ["January", "February", "March", "April", "May",
                   "June", "July", "August", "September", "October",
                   "November", "December"],
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday",
                 "Friday", "Saturday", "Sunday"],
        "day_heading": "{day}, {dom} {month}",
        "vocab_people": "The people in this family are {names}.",
        "vocab_topics": "They often talk about {topics}.",
        "kind_image": "Photo", "kind_video": "Video",
        "kind_file": "File", "kind_text": "Written note",
        "kind_attachment": "Attachment",
        "kind_voice": "Voice note", "kind_dialogue": "Conversation",
    },
    "de": {
        "and": "und",
        "months": ["Januar", "Februar", "M\u00e4rz", "April", "Mai",
                   "Juni", "Juli", "August", "September", "Oktober",
                   "November", "Dezember"],
        "days": ["Montag", "Dienstag", "Mittwoch", "Donnerstag",
                 "Freitag", "Samstag", "Sonntag"],
        "day_heading": "{day}, {dom}. {month}",
        "vocab_people": "Die Personen in dieser Familie sind {names}.",
        "vocab_topics": "Sie sprechen oft \u00fcber {topics}.",
        "kind_image": "Foto", "kind_video": "Video",
        "kind_file": "Datei", "kind_text": "Notiz",
        "kind_attachment": "Anhang",
        "kind_voice": "Sprachnotiz", "kind_dialogue": "Gespr\u00e4ch",
    },
}

_L = _STRINGS["en"]


def configure_language(code: str) -> None:
    """Select the render language. Unknown codes keep English."""
    global _L
    _L = _STRINGS.get((code or "").strip().lower()[:2], _STRINGS["en"])
    dating.configure_language(code)


def phrase(key: str, *default):
    """The household language's text for `key`. When the language has none,
    `default` if given, else KeyError.

        phrase("kind_image")                         # "Photo"
        phrase("kind_sticker", phrase("kind_attachment"))
    """
    return _L.get(key, default[0]) if default else _L[key]


def month_name(on: date) -> str:
    return _L["months"][on.month - 1]


def day_heading(on: date) -> str:
    return _L["day_heading"].format(
        day=_L["days"][on.weekday()], dom=on.day, month=month_name(on))


def day_label(on: date) -> str:
    """A day as a family reads it, with the year: "Sunday, 20 September 2026"."""
    return f"{day_heading(on)} {on.year}"


def and_list(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + f" {_L['and']} {names[-1]}"


def duration(ms: int | None) -> str:
    if not ms:
        return ""
    total = round(ms / 1000)
    return f"{total // 60}:{total % 60:02d}"


# What each kind of entry is called on the page. Every kind the
# compiler accepts needs a name here: falling through to the internal
# word prints "video" in a line of otherwise written English.
def kind_label(entry: "Entry") -> str:
    if entry.kind == "voice":
        noun = (_L["kind_dialogue"] if entry.mode == "dialogue"
                else _L["kind_voice"])
    else:
        noun = _L.get(f"kind_{entry.kind}", _L["kind_attachment"])
    length = duration(entry.duration_ms)
    return f"{noun}, {length}" if length else noun


def plain_title(entry: "Entry") -> str:
    """A title that needs no model: what the entry is, and its day.

    For a record whose reading failed. It says nothing the room does not
    say, so a later run with a working model can replace it.
    """
    return f"{kind_label(replace(entry, duration_ms=None))}, {day_heading(entry.on)}"
