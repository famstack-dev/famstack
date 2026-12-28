"""A card's page: one layout for every card type.

`/card/<card id>` shows one card of the family memory as a paper
sheet, from the top:

    ┌──────────────────────────────────────────────────┐
    │ ▢ DOCUMENT                              today    │  kicker, created
    │ Duff Insurance policy                            │  title
    │ Duff Insurance · 2 October · Policy              │  facts line
    │ Insurance                                        │  the type's extra
    │ ┃ OPEN IN PAPERLESS  Paperless  …/72/details ↗   │  outside link
    │ Read the pages                                   │  a document's page view
    │ ▣ photo, Open the image ↗  · "caption"           │  a note from a photo
    │ The policy covers the car.                       │  the text
    │ ▶ 1:12  "Grandma is here! ..."                   │  a diary entry's sections
    │ › FULL TEXT                                      │  a note from a file
    │ PEOPLE  (Homer)     TAGS  (#medical) (#car-ins.) │  chips
    │ › HISTORY                                        │  closed, lazy
    │ › DETAILS                                        │  closed
    └──────────────────────────────────────────────────┘

    html = page(card, names={"homer": "Homer"}, now=now, language="en")

A diary entry or a note filed from a chat (`entry/`) shows famstack's
summary as its text. Then come its sections in the order they were sent.
Each section is one of these: a voice message with its transcript, a
photo, 2 to 10 photos as a mosaic, a video, a file. Each reply shows under
who added it. A note the AI wrote has
✦ beside its date, and a note filed from a room has "Something wrong?"
with how to correct it there.

A note made from a file (`file_notes.py`) shows its summary as a
bookmark does: the panel opens the file from the media store. Its full
text waits behind "Full text", closed. The page's script asks for it only
when it is opened (`addresses.text_address`). A PDF's text can run to many
pages, and most visits read only the summary.

A note made from a photo shows the photo in a bordered panel with "Open
the image". Then come the sender's caption, quoted, and famstack's
description, which is the card's text.

What changes per type (facts, extra, outside link, icon) is in
`card_types.py`. The text comes from the type's renderer
(`stack.card_render`, ADR-016 §4), the same the chat shows. `text.py`
makes it safe HTML.

Its people, its tags and a document's sender lead on into the memory's
pages. A person opens their page, and a sender opens theirs. A tag opens
its topic's page or the page of the cards with that tag. The frame's side leads back to the
memory.

Which page a name or a tag opens is the memory's answer, never worked out
here. The card comes with the page of each person it names
(`person_pages`, `{"Mom": "marge", "grampa": ""}`), the topic of each tag
(`tag_topics`) and its sender's card (`sender_page`). The memory's graph
linked them for the device's audience. "" means no page the device may
read. The chip then shows the name without a link. A link to the memory's
"not found" page would still say that the page exists for someone else.

What it deliberately does not show: links between cards ("linked from",
"links to", a graph).

A reader gets the card read only. A person whose device may change the card
gets more. On a list it is a tap on an item (`lists.py`). On a note or a
diary entry it is a pencil next to the creation date. The pencil makes the
title, the people and the tags editable in place (`editing/controls.py`).

Pure: no I/O. `card` is the cards API's answer to `GET /card/<id>`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from html import escape

from memory_ui.card_types import Head, Part, head_of
from memory_ui.chips import person_name
from memory_ui.due_days import due_days
from memory_ui.entry import draw, sections_of
from memory_ui.entry.body import rendered
from memory_ui.entry.made import correction, mark
from memory_ui.addresses import diary_month, history_address, media_address, page_address, text_address
from memory_ui.editing import controls
from memory_ui.file_notes import FileNote, file_of
from memory_ui.frame import Frame, icon
from memory_ui.lists import body as list_body
from memory_ui.outside import draw_panels, hold_links, links_in, panel
from memory_ui.preview import description
from memory_ui.source_line import source_html
from memory_ui.sources_clip import clip_sources, label_sources_heading
from memory_ui.text import to_html
from memory_ui.words import created, words
from stack.cards import ARCHIVE

__all__ = ["page", "description_of", "notice", "full_text", "head_html"]


def page(card: Mapping, *, names: Mapping[str, str], now: datetime, language: str, frame: Frame,
         tones: dict[str, str], kept: Mapping | None = None, paperless: str = "", has_pages: bool = False,
         media: Mapping[str, Mapping | None] | None = None, route: str = "", editor: str = "") -> str:
    """The whole page of `card`, its sheet in `frame` (the memory's header
    and menu for the device, `frame.Frame`).

    - `names` maps a person id to the name a reader knows.
    - `now` is aware, in the instance's time zone.
    - `kept` is the media store's record of the file a note was made from.
      It is None when the store has none, and the page then shows no panel for it.
    - `tones` is each person's avatar tone (`person_tone.tones`).
    - `paperless` is Paperless's public address today, for a document's
      "Open in Paperless" (`card_types`).
    - `has_pages` says that the card opens the pages of a document (`Reads.document_of`).
    - `media` is the store's record of each file of a diary entry, by its
      path (`entry.media_paths`).
    - `route` is the AI's (`ai_route.of`), which ✦ names.
    - `editor` is the name of the person whose device may change this
      card on the page. It is "" for a reader.

        page({"id": "note-0b6e2d91aa", "type": "note", "title": "Grill",
              "path": "homer/notes/grill.md", "meta": {}, "text": "Buy charcoal."},
             names={}, now=now, language="en", frame=frame)
        # an HTML document whose sheet says "Note", "Grill", "Buy charcoal."
    """
    w = words(language)
    head = head_of(card, names=names, today=now.date(), language=language, kept=kept,
                   paperless=paperless, route=route)
    found = file_of(card)
    title = str(card.get("title") or card.get("id") or "")
    sections = _sections(card, found)
    body = rendered(card, names, language, summary_only=found is not None,
                     narrative_only=bool(sections))
    # A list's editor changes its items (`lists.py`), any other card's its fields.
    editing = bool(editor) and card.get("type") not in _LISTS
    sheet = "".join([
        f'<article class="sheet card{" cardedit" if editing else ""}" '
        f'data-type="{escape(str(card.get("type") or ""))}"'
        f'{controls.data(card, w) if editing else ""}>',
        f'<div class="cardtop">{_created(card, now, language)}'
        f'{controls.pencil(w) + controls.script() if editing else ""}</div>',
        head_html(head, title),
        panel(head.outside),
        _pages_link(card, w) if has_pages else "",
        _photo(found, kept, title, w),
        (f'<div class="body">{_body(card, body, names, now, language, editor)}</div>'
         if body.strip() or not sections else ""),
        draw(sections, media=media or {}, names=names, language=language, now=now),
        _correction(card, sections, language),
        _full_text(card, found, w),
        controls.rows(card, names=names, tones=tones, w=w, editing=editing),
        _diary_line(card, w) if card.get("type") == "diary" else "",
        _history(card, w),
        _details(card, found, w, names=names, now=now, language=language),
        "</article>"])
    # A chat app previews a link to the card by this description.
    return frame(sheet, title=title, description=_described(body, head))


def description_of(card: Mapping, *, names: Mapping[str, str], today: date, language: str) -> str:
    """The one line that describes `card`, as its page tells a chat app's
    link preview: the first paragraph of its text, else its facts line.
    The memory's pages show the same line when a card link is previewed,
    so both previews of one card agree.

        description_of({"type": "note", "title": "Grill", "path": "homer/notes/grill.md",
                        "meta": {}, "text": "Buy charcoal."}, names={}, today=today, language="en")
        # 'Buy charcoal.'
    """
    head = head_of(card, names=names, today=today, language=language)
    found = file_of(card)
    body = rendered(card, names, language, summary_only=found is not None,
                     narrative_only=bool(_sections(card, found)))
    return _described(body, head)


def _described(body: str, head: Head) -> str:
    return description(body) or " · ".join(p.text for p in head.facts)


def notice(text: str, *, frame: Frame) -> str:
    """A page that says one thing instead of a card, in `frame`: no card
    has the address, or the memory does not answer.

        notice(words("en")["missing"], frame=frame)
    """
    sheet = f'<article class="sheet card"><p class="notice">{escape(text)}</p></article>'
    return frame(sheet, title=text)


def full_text(card: Mapping, *, language: str) -> str | None:
    """The full text of a note made from a file, as the fragment "Full
    text" puts in its place: the file's words its source quotes, as safe
    HTML. None for a card that is no note made from a file, or a photo.

        full_text(uno_rules, language="en")
        # '<p>Each player gets seven cards. ...</p>'
    """
    found = file_of(card)
    if found is None or found.is_image:
        return None
    if not found.text:
        return f'<p class="empty-text">{escape(words(language)["nothing"])}</p>'
    return to_html(found.text, here=str(card.get("path") or ""))


# ── The head ───────────────────────────────────────────────────────────────

def _sections(card: Mapping, found: FileNote | None) -> list:
    """The sections of the card's own messages: a diary entry's and a note's
    filed from messages. A note made from a file has none: its panel or
    photo shows the file, and its source is the file."""
    return [] if found else sections_of(card)


def _correction(card: Mapping, sections: list, language: str) -> str:
    """"Something wrong?" with how to correct a note in its room; "" for a
    card that is not a note filed from a room."""
    heading, line = correction(card, language=language) if sections else ("", "")
    return (f'<aside class="correction"><h3 class="label subhead">{escape(heading)}</h3>'
            f'<p>{escape(line)}</p></aside>' if line else "")


def _created(card: Mapping, now: datetime, language: str) -> str:
    """When the card was made, in plain words, from its `timestamp`; nothing
    for a card that has none (a person, a list)."""
    stamp = str((card.get("meta") or {}).get("timestamp") or "")
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return ""
    plain, full = created(at, now=now, language=language)
    return (f'<time class="created" datetime="{escape(stamp)}" title="{escape(full)}" '
            f'aria-label="{escape(full)}">{escape(plain)}</time>')


def head_html(head: Head, title: str, *, back: str = "") -> str:
    """The head of a card's page: the kicker, the title and the facts.

    `back` makes the title a link, for a page that belongs to the card (`document_page`).
    """
    name = f'<a class="internal quiet" href="{escape(back)}">{escape(title)}</a>' if back else escape(title)
    extra = f'<p class="extra">{_parts(head.extra)}</p>' if head.extra else ""
    facts = f'<p class="facts">{_parts(head.facts)}</p>' if head.facts else ""
    return (f'<div class="family-head"><p class="kicker">{icon(head.icon)}{escape(head.label)}</p>'
            f'<h1 class="title">{name}</h1>{facts}{extra}</div>')


def _pages_link(card: Mapping, w: dict) -> str:
    """"Read the pages" of the card's document, from its first page."""
    href = page_address(str(card.get("id") or ""), 1)
    return f'<p class="pages-link"><a class="internal" href="{escape(href)}">{escape(w["page_view"]["read"])}</a></p>'


def _parts(parts: list[Part]) -> str:
    def one(p: Part) -> str:
        clip = icon("clip", 12) if p.clip else ""
        text = escape(p.text)
        star = f" {mark(p.ai_hint)}" if p.ai_hint else ""
        return clip + (f'<a class="internal quiet" href="{escape(p.href)}">{text}</a>' if p.href else text) + star
    return " · ".join(one(p) for p in parts)


# ── A note made from a file ────────────────────────────────────────────────

def _photo(found: FileNote | None, kept: Mapping | None, title: str, w: dict) -> str:
    """A photo in the bordered panel, a link to it at full size, and the
    sender's caption under it, quoted. Without the media store's record
    only the caption shows: no broken image."""
    if found is None or not found.is_image:
        return ""
    caption = (f'<blockquote class="caption">{to_html(found.text)}</blockquote>'
               if found.text else "")
    if not kept:
        return caption
    src = escape(media_address(found.path))
    return (f'<figure class="photo"><img src="{src}" alt="{escape(title)}" loading="lazy">'
            f'<figcaption><a class="external" href="{src}" target="_blank" rel="noopener">'
            f'{escape(w["open"]["image"])} <span class="bt-arrow" aria-hidden="true">↗</span></a>'
            f'</figcaption></figure>{caption}')


def _full_text(card: Mapping, found: FileNote | None, w: dict) -> str:
    """"Full text", closed. It carries no text: the page's script asks for
    it when it is opened (`addresses.text_address`)."""
    if found is None or found.is_image:
        return ""
    src = text_address(str(card.get("id") or ""))
    return (f'<details class="more fulltext" data-src="{escape(src)}">'
            f'<summary><span class="label">{escape(w["full_text"])}</span></summary>'
            f'<p class="loading" role="status">{escape(w["loading_text"])}</p></details>')


# ── The text, people and tags ──────────────────────────────────────────────

def _body(card: Mapping, body: str, names: Mapping[str, str], now: datetime,
          language: str, editor: str = "") -> str:
    """The rendered text as safe HTML, its to-dos' due days as words, or
    a line that nothing is written yet. A list shows its sections and
    items instead (`lists.py`): its rendered text is the file's checkbox
    lines, with every ticked item."""
    if card.get("type") in _LISTS:
        return list_body(card, names=names, today=now.date(), language=language, editor=editor)
    if not body.strip():
        return f'<p class="empty-text">{escape(words(language)["nothing"])}</p>'
    # A to-do's day reads as the memory writes days, not as the file's
    # `📅 2026-11-30` (`due_days`).
    w = words(language)
    html = due_days(to_html(hold_links(body, w["to_read"]), here=str(card.get("path") or "")),
                    today=now.date(), language=language)
    html = draw_panels(html, links_in(str(card.get("text") or "")), w["open"]["page"])
    html = label_sources_heading(html, w["sources"])
    return clip_sources(html, more=w["show_all"], less=w["show_less"])


# A list and a month of its archive (the graph's card type for it).
_LISTS = ("list", ARCHIVE)


def _diary_line(card: Mapping, w: dict) -> str:
    """"In the diary: November 2026 ›", the card's entry on its month page;
    "" for a card with no date, which has no month."""
    day = str((card.get("meta") or {}).get("date") or "")[:10]
    try:
        month = date.fromisoformat(day)
    except ValueError:
        return ""
    name = f'{w["months"][month.month - 1]} {month.year}'
    return (f'<p class="diary-line"><a class="internal" href="{escape(diary_month(day[:7], str(card.get("id") or "")))}">'
            f'{escape(w["in_diary"].format(month=name))}</a></p>')


# ── History and details, closed ────────────────────────────────────────────

def _history(card: Mapping, w: dict) -> str:
    """History, closed. It carries no versions: the page's script asks for
    them when it is opened (`addresses.history_address`)."""
    src = history_address(str(card.get("id") or ""))
    return (f'<details class="more history" data-src="{escape(src)}">'
            f'<summary><span class="label">{escape(w["history"])}</span></summary>'
            f'<p class="loading" role="status">{escape(w["loading"])}</p></details>')


def _details(card: Mapping, found: FileNote | None, w: dict, *, names: Mapping[str, str],
             now: datetime, language: str) -> str:
    rows = (f'<dt>{escape(w["card_id"])}</dt><dd><code>{escape(str(card.get("id") or ""))}</code></dd>'
            f'<dt>{escape(w["lives"])}</dt><dd><code>{escape(str(card.get("path") or ""))}</code></dd>')
    # An entry's sources are its sections (`entry/`); listing them again
    # here would show each photo twice, and a missing one broken.
    listed = ([] if _sections(card, found)
              else [s for s in card.get("sources") or [] if isinstance(s, Mapping)])
    # A file's source is named by the file: its words wait behind "Full
    # text", and a photo and its caption show above.
    sources = "".join(source_html(s, name=person_name(str(s.get("person") or ""), names), now=now,
                                  language=language, said=found.name if found and i == 0 else None)
                      for i, s in enumerate(listed))
    sources_html = (f'<h3 class="label subhead">{escape(w["sources"])}</h3>{sources}' if sources else "")
    return (f'<details class="more details"><summary><span class="label">{escape(w["details"])}</span>'
            f'</summary><dl class="facts-grid">{rows}</dl>{sources_html}</details>')

