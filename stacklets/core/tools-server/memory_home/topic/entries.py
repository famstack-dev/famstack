"""A topic's entries: its newest notes and bookmarks in full, as one stream.

    entries.section(answer, context, media=records, names=names, route="managed", own=True)   # "Entries 4", "" for none
    entries.media_paths(answer)                                    # the media store paths the section draws

An entry is a note, or a bookmark sent alone, read from top to bottom on
the topic's page. The page draws only its frame (`memory_ui.entry.article`):
the head with the day and ✦ when the AI wrote the text
(`memory_ui.entry.made.ai_made`, the card page's rule, from the sidecar's
`made`, named for the AI's `route`), the title, a quiet "About" line, a fold
and the card's link. Inside the frame is the card renderer's body
(`memory_ui.entry.body.rendered`), the text the card page shows. After the
text come the photos at the column's width, then a panel for each link, with
its bookmark's title, then a panel for each file.

The head of an entry in the looking person's own topic writes the day out as
the diary's headings do ("Today, Monday 7 December"), because the topic is
theirs and the sender is known. A shared topic keeps the avatar, the name and
the short day.

The fold holds the messages the note was filed from, as sent, drawn as the
card page draws them (`memory_ui.entry`), without the photos and files that
the entry shows already. A card with no text of its own (the AI read the
messages and left them as written) shows those messages in place of the
text and has no fold, because the fold would hold them twice. The answer
holds the newest ten (`entries`) on the first part only; older notes and
bookmarks of the part the page shows stay rows.

A reply in the note's thread that came after the AI wrote the text is
counted above the text: the text stays as written and the reply is under
"Added by" in the folded messages. A reply before that moment is part of
the text, so it is not counted. A note filed as sent has no prompt template,
so it has no ✦ and no count: its text is the messages.

Why it does not read the card: the memory's answer carries each entry with
its sources, so the page asks nothing twice.

Pure: no I/O. `media` is the media store's record of each path
(`Reads.kept`), `names` maps a person id to the name a reader knows.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import re
from html import escape

from memory_home import sections
from memory_home.items import Context, person_name, row
from memory_home.words import words
from memory_ui.chips import avatar
from memory_ui.entry import article, draw, media_paths as card_media_paths, sections_of
from memory_ui.entry.body import rendered
from memory_ui.entry.made import ai_hint, ai_made, mark
from memory_ui.outside import Outside, address, host, panel, take_links
from memory_ui.text import to_html
from memory_ui.words import day_heading, day_of, words as card_words
from stack.cards.sources import briefing_after, sums_up

__all__ = ["section", "media_paths", "without_entries"]

# The sections of a note that show after its text; the other messages wait in the fold.
PHOTO_KINDS = ("image", "images")
ENTRY_TYPES = ("note", "bookmark")


def section(answer: dict, context: Context, *, media: Mapping[str, Mapping | None],
            names: Mapping[str, str], route: str = "", own: bool = False) -> str:
    """The "Entries" section: the entries in full, then the older ones of
    the part as rows; "" for a topic with no note or bookmark on this part.
    Its count is the topic's notes and bookmarks sent alone. `route` is the
    AI's, which ✦ names (`memory_ui.ai_route.of`); `own` says the topic is the
    looking person's, which writes each day out."""
    found = answer.get("entries") or []
    older = _older(answer, found)
    if not found and not older:
        return ""
    counts = answer.get("counts") or {}
    count = sum(counts.get(t, 0) for t in ENTRY_TYPES) or len(found) + len(older)
    hint = ai_hint(route, language=context.language)
    body = "".join(_entry(e, context, media, names, hint, own) for e in found)
    body += sections.rows(row(i, context) for i in older) if older else ""
    return sections.section("entries", context, body, count)


def media_paths(answer: dict) -> list[str]:
    """The media store paths of the entries' files, for the page to read their records."""
    return [p for e in answer.get("entries") or [] for p in card_media_paths(_card_of(e))]


def without_entries(answer: dict) -> dict:
    """The answer with the notes and bookmarks taken out of its cards list: the entries section draws them."""
    part = answer.get("cards") or {}
    shown = sum((answer.get("counts") or {}).get(t, 0) for t in ENTRY_TYPES)
    items = [i for i in part.get("items", []) if i.get("type") not in ENTRY_TYPES]
    return {**answer, "cards": {**part, "items": items, "count": max(part.get("count", 0) - shown, 0)}}


# ── One entry ──────────────────────────────────────────────────────────────

def _entry(e: dict, context: Context, media: Mapping[str, Mapping | None], names: Mapping[str, str],
           hint: str, own: bool) -> str:
    """One entry in its frame: the text, the photos, the panels and the files.

    A card with a text of its own shows that text, and the messages it was
    made from wait in the fold. A card with none (the AI read the messages
    and left them as written, or the note was filed as sent) shows those
    messages in place, as the card's page does, and has no fold, because
    the fold would hold them a second time."""
    w = words(context.language)
    parts = sections_of(_card_of(e))
    drawn = {"language": context.language, "media": media, "names": names}
    photos = draw([p for p in parts if p.kind in PHOTO_KINDS], **drawn)
    files = draw([p for p in parts if p.kind == "file"], **drawn)
    rest = [p for p in parts if p.kind not in PHOTO_KINDS and p.kind != "file"]
    text, links = _text(e, names, context.language)
    text = to_html(_without_repeats(text, [p.words for p in parts if p.kind in PHOTO_KINDS], _urls(e, links)))
    messages = draw(rest, now=context.now, **drawn)
    bare = not text.strip()
    in_place = messages if bare else ""
    fold = (f'<details class="entry-messages"><summary class="show-messages">{escape(w["entry_show"])}'
            f'</summary>{messages}</details>' if rest and not bare else "")
    shown = f'<div class="entry-photos">{photos}</div>' if photos else ""
    body = (f'{_about(e, context)}{_later(e, w)}<div class="entry-text">{text}{in_place}</div>'
            f'{shown}{_panels(e, links, context)}{files}')
    return article(e["id"], head=_head(e, context, own, mark(hint) if ai_made(e) else ""),
                   title=e.get("title") or e["id"], body=body, foot=fold, card_label=w["entry_card"])


def _head(e: dict, context: Context, own: bool, ai: str) -> str:
    """The head: the written-out day in an own topic, else the sender's avatar, name and short day; then ✦."""
    if own:
        day = day_of(e.get("day"))
        when = day_heading(day, language=context.language, today=context.today) if day else ""
        return f'<span class="entry-date">{escape(when)}</span>{ai}'
    who = e.get("sender") or ""
    return (f'{avatar(person_name(who, context), context.tone(who)) if who else ""}'
            f'<span class="entry-who">{escape(person_name(who, context)) if who else ""}</span>'
            f'<span class="entry-date">{escape(context.day_words(e.get("day")))}</span>{ai}')


def _about(e: dict, context: Context) -> str:
    """"About Marge and Lisa" as a quiet line; "" for an entry about nobody."""
    w = words(context.language)
    pages = e.get("person_pages") or {}
    who = [person_name(pages.get(p) or p, context) for p in e.get("persons") or []]
    if not who:
        return ""
    named = f' {w["entry_and"]} '.join([", ".join(who[:-1]), who[-1]] if len(who) > 1 else who)
    return f'<p class="entry-about">{escape(w["entry_about"].format(names=named))}</p>'


def _text(e: dict, names: Mapping[str, str], language: str) -> tuple[str, list[str]]:
    """The entry's text as markdown, as the card page shows it, and its links.

    A note's links are the list under "To read", which the entry draws
    after its photos; a bookmark sent alone is its own link. A summary that
    follows a note's clean version (a group with a photo or a file) shows on
    the card's page only: the entry shows the person's words and the file."""
    markdown = rendered(_words_only(e), names, language, narrative_only=True)
    if e.get("type") == "bookmark":
        resource = str((e.get("meta") or {}).get("resource") or "")
        return markdown, [resource] if resource else []
    markdown, links = take_links(markdown, card_words(language)["to_read"])
    return markdown, links


def _words_only(e: dict) -> dict:
    """The entry without the summary that follows its clean version, if any."""
    text = str(e.get("text") or "")
    if not (briefing := briefing_after(text, summed_up=sums_up(e))):
        return e
    return {**e, "text": text.replace(briefing, "", 1)}


def _urls(e: dict, links: list[str]) -> list[str]:
    """The addresses the entry draws as panels: its links, then its group's bookmarks'."""
    return links + [k["url"] for k in e.get("links") or [] if k["url"] not in links]


_URL_END = r"(?![\w/#?=&%~+-]|[.,:;!?][\w/])"


def _without_repeats(markdown: str, captions: list[str], urls: list[str]) -> str:
    """The text without what the entry shows again below it: a sentence that
    is a photo's caption word for word (one photo shows it under itself) and
    an address that has a panel. The words around them stay. The card's
    stored text is not changed."""
    for url in urls:
        # The address ends where no address character follows, so a panel for
        # ".../timer" leaves ".../timer-2" whole; a full stop after it still ends it.
        markdown = re.sub(rf"\s*(?:<{re.escape(url)}>|{re.escape(url)}{_URL_END})", "", markdown)
    shown = {c.strip() for c in captions if c.strip()}
    lines = []
    for line in markdown.split("\n"):
        sentences = re.split(r"(?<=[.!?])\s+", line)
        kept = [s for s in sentences if s.strip() not in shown]
        lines.append(" ".join(kept) if len(kept) != len(sentences) else line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def _panels(e: dict, links: list[str], context: Context) -> str:
    """One panel for each link, with its bookmark's title when it has one. A
    group's bookmarks are links of the entry even when its text lost the list."""
    titles = {link["url"]: link.get("title") or "" for link in e.get("links") or []}
    label = card_words(context.language)["open"]["page"]
    urls = _urls(e, links)
    own_title = (e.get("title") or "") if e.get("type") == "bookmark" else ""
    return "".join(panel(Outside(label, u, host(u), address(u), title=titles.get(u) or own_title)) for u in urls)


def _later(e: dict, w: dict) -> str:
    """"↩ 1 message added after this text", "" when no reply came after the AI wrote it."""
    n = _replies_after(e)
    if not n:
        return ""
    one, many = w["entry_later"]
    return f'<p class="entry-later">{escape((one if n == 1 else many).format(n=n))}</p>'


def _replies_after(e: dict) -> int:
    """How many replies came after the model wrote the text; 0 for a note it did not write."""
    made = _moment((e.get("made") or {}).get("at"))
    if not ai_made(e) or made is None:
        return 0
    return sum(1 for s in e.get("sources") or []
               if s.get("role") == "reply" and (at := _moment(s.get("time"))) is not None and at > made)


def _moment(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _card_of(e: dict) -> dict:
    """The entry as the card shape `memory_ui.entry` reads its sections from."""
    return {"type": "note", "id": e.get("id"), "sources": e.get("sources") or []}


def _older(answer: dict, found: list[dict]) -> list[dict]:
    """The notes and bookmarks of the part the page shows that are not drawn in full."""
    drawn = {e["id"] for e in found}
    return [i for i in (answer.get("cards") or {}).get("items", [])
            if i.get("type") in ENTRY_TYPES and i.get("id") not in drawn]
