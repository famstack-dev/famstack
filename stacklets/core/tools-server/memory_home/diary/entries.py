"""One diary entry read in full on its month: the diary's own parts of an entry.

    entry_html = entry(item, context, media=records,
                       zone=ZoneInfo("Europe/Berlin"))

The month's answer gives each entry with its gist, the verified quotes, the
whole body, the replies and the sources (the files). This module reads them
as the mock draws an entry:

| Part | Shows |
|---|---|
| head | who, "for Bart", "FOR YOU" on the addressee's phone, the kind with its length, the time, the day it was recorded on |
| unknown-day box | when the AI could not tell the day: why, and how to fix it |
| recording | the player, photos or video, before the words; another file as "The file itself" after them |
| words | a long recording: the gist with ✦, the quotes and the transcript folded; any other entry: the whole body alone, with no gist |
| replies | each reply after the entry, as the card page draws it: who added it and the day |
| foot | the link to the card only |

The frame (title, card link, `<article>`) is `memory_ui.entry.article`, which
the topic page uses as well. The files are drawn by `memory_ui.entry.draw`.

The memory's answer decides two rules, as the wiki's month page does: `distilled`
(a long recording with a gist and no addressee shows the gist, the quotes and the
folded transcript) and `addressee` (empty when it is the sender). This module only draws
them.

Pure: no I/O. `media` is the media store's record of each file path.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, tzinfo
from html import escape

from memory_home.frame import avatar
from memory_home.items import Context, person_name
from memory_home.words import words
from memory_ui.addresses import media_address
from memory_ui.entry import Section, article, draw, sections_of
from memory_ui.entry.made import mark
from memory_ui.frame import icon
from memory_ui.text import to_html

__all__ = ["entry"]

# The kinds of entry whose recording is heard: the player stands above the words.
HEARD = ("voice", "dialogue")


def entry(item: dict, context: Context, *, media: Mapping[str, Mapping | None],
          zone: tzinfo | None = None) -> str:
    """The entry `item` of the month's answer as an `<article>` whose anchor is its card id.
    `zone` is the instance's time zone, in which the time of day is told.

        entry(item, context, media={})   # '<article class="entry" id="diary-v2">...'
    """
    w = words(context.language)["diary"]
    names = context.names
    files = _files(item)
    recording = draw([s for s in files if s.kind == "voice"], media=media, names=names, language=context.language)
    others = (draw([s for s in files if s.kind not in ("voice", "file")], media=media, names=names,
                   language=context.language)
              + "".join(_file_link(m.path, w) for s in files if s.kind == "file" for m in s.media
                        if media.get(m.path)))
    body = (_unknown_day(item, w) + (recording if item.get("kind") in HEARD else "")
            + _words(item, context, w, empty_hint=bool(files)) + _replies(item, context, media)
            + ("" if item.get("kind") in HEARD else recording) + others)
    return article(item["id"], head=_head(item, context, w, zone), title=item.get("title") or item["id"],
                   body=body, foot="", card_label=w["card"], anchor="id")


# ── The head ──────────────────────────────────────────────────────────────

def _head(item: dict, context: Context, w: dict, zone: tzinfo | None) -> str:
    """Who, for whom, and the quiet line: kind with length, time, the day it was recorded on."""
    sender = item.get("sender") or ""
    name = person_name(sender, context) if sender else ""
    who = (avatar(name, context.tone(sender)) if sender else "") + f'<span class="entry-who">{escape(name)}</span> '
    addressee = (item.get("addressee") or "").strip()
    if addressee:
        who += f'<span class="entry-for">{escape(w["for"].format(name=_called(addressee, context)))}</span> '
        if _is_person(addressee, context.looker, context):
            who += f'<span class="entry-you">{escape(w["for_you"])}</span> '
    quiet = [_kind_with_length(item, w), _time_of_day(item.get("time"), zone)]
    if item.get("recorded_on"):
        quiet.append(w["recorded_on"].format(day=context.day_words(item["recorded_on"])))
    line = " · ".join(part for part in quiet if part)
    return f'{who}<span class="entry-meta">· {escape(line)}</span>'


def _is_person(name: str, person: str, context: Context) -> bool:
    """Whether the written `name` ("Bart", "bart") is `person`: their id or their first name,
    whatever the case. The reading stores the name as the message says it, not the id."""
    if not person:
        return False
    first = (context.names.get(person) or "").split(" ")[0]
    return name.lower() in {person.lower(), first.lower()} - {""}


def _called(addressee: str, context: Context) -> str:
    """The name to show for `addressee`: a family member by the name the pages know them by, a
    group ("kids") as written."""
    member = next((p for p in context.names if _is_person(addressee, p, context)), "")
    return person_name(member, context) if member else addressee


def _kind_with_length(item: dict, w: dict) -> str:
    """"Voice note, 1:10"; the kind alone for an entry with no length.

        a voice note of 70 000 ms   →  'Voice note, 1:10'
    """
    kind = w["kinds"].get(item.get("kind") or "", w["kinds"]["text"])
    seconds = round((item.get("duration_ms") or 0) / 1000)
    return f"{kind}, {seconds // 60}:{seconds % 60:02d}" if seconds > 0 else kind


def _time_of_day(sent: object, zone: tzinfo | None) -> str:
    """"08:30", the time the entry was sent in the instance's time zone; "" when the answer has none."""
    try:
        moment = datetime.fromisoformat(str(sent or "").replace("Z", "+00:00"))
    except ValueError:
        return ""
    return moment.astimezone(zone).strftime("%H:%M") if zone else moment.strftime("%H:%M")


# ── The words ─────────────────────────────────────────────────────────────

def _unknown_day(item: dict, w: dict) -> str:
    """The dashed box of an entry whose day nobody could tell: that, why, and how to fix it."""
    if item.get("confidence") != "uncertain":
        return ""
    why = (item.get("basis") or "").strip()
    why = (why[:1].upper() + why[1:]).rstrip(".")
    return (f'<p class="unsure"><b>{escape(w["unsure_lead"])}</b> '
            f'{escape(why + ". " if why else "")}{escape(w["unsure_fix"])}</p>')


def _words(item: dict, context: Context, w: dict, *, empty_hint: bool) -> str:
    """The family's words: whole, or the gist with the quotes and the folded transcript.
    A recording with no words says so, because the page then holds the player alone."""
    body = (item.get("body") or "").strip()
    gist = (item.get("gist") or "").strip()
    if not body:
        quiet = item.get("kind") in HEARD and empty_hint and not item.get("replies")
        return f'<p class="quiet">{escape(w["unwritten"])}</p>' if quiet else ""
    if item.get("distilled"):
        return _gist(gist) + _quotes(item, context, w) + _transcript(body, w)
    return f'<div class="words">{to_html(body)}</div>'


def _gist(gist: str) -> str:
    return f'<p class="gist">{mark("")} {escape(gist)}</p>'


def _quotes(item: dict, context: Context, w: dict) -> str:
    """\"In Lisa's words\" (\"In their words\" for a conversation), then each verified quote."""
    moments = item.get("moments") or []
    if not moments:
        return ""
    who = person_name(item.get("sender") or "", context) if item.get("sender") else ""
    label = w["in_words"].format(name=who) if who and item.get("mode") != "dialogue" else w["in_their_words"]
    return (f'<p class="quote-label">{escape(label)}</p>'
            + "".join(f'<blockquote class="quote">{escape(m)}</blockquote>' for m in moments))


def _transcript(body: str, w: dict) -> str:
    """The whole transcript, folded."""
    return f'<details class="transcript"><summary>{escape(w["transcript"])}</summary>{to_html(body)}</details>'


def _replies(item: dict, context: Context, media: Mapping[str, Mapping | None]) -> str:
    """Each reply after the entry as the card page draws it: "Added by Bart, 12 November", then
    his words and his file. `media` is the media store's record of each file, so a kept photo is
    drawn and not reported as missing."""
    card = {"type": "diary", "sources": item.get("sources") or []}
    return draw([s for s in sections_of(card) if s.kind == "added"], media=media, names=context.names,
                language=context.language, now=context.now)


# ── The files and the foot ────────────────────────────────────────────────

def _files(item: dict) -> list[Section]:
    """The entry's recording, photos, video and files, without their words (the page draws the
    words from the answer) and without the replies, which `_replies` draws with their files."""
    card = {"type": "diary", "sources": item.get("sources") or []}
    return [replace(s, words="") for s in sections_of(card) if s.kind not in ("text", "added")]


def _file_link(path: str, w: dict) -> str:
    """"The file itself": any other file is a download, because an embedded document
    would push the rest of the day off the screen."""
    return (f'<a class="filelink" href="{escape(media_address(path))}" target="_blank" rel="noopener">'
            f'{icon("document", 15)}{escape(w["file_itself"])}</a>')
