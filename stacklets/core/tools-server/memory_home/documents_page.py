"""The documents page: the family's documents by kind, newest first.

"All documents" and the documents chips of the other pages open
`/memory/documents` and `/memory/documents/<kind>`, drawn from the memory's
overview of the documents (`/overview/documents[/<kind>]`):

    title, sheet = documents_page.sheet(answer, context, kind="Receipt")

The page opens with the tile "All documents" and one tile per kind that has
documents, most first. A tile shows the count, the kind and the day of the
newest document. It names no title, because the tiles stay small. The tile
of the kind shown is the current page.

On the page of all documents, "Needs attention" follows: the documents that
ask the family to act, when there are any. Then come the newest documents,
each with its kind, 40 at a time. "Newer" and "Older" link the parts
(`paging`). The senders, people and topics they name are last.

The memory narrows the newest documents to the kind. It keeps every kind's
tile (`documents.kinds` stays whole), because the page always offers the
others. The "All documents" tile shows the memory's count of every document
(`documents.total`). A document without a kind is only under "All".

Pure: no I/O.
"""

from __future__ import annotations

from html import escape

from memory_home import addresses, sections
from memory_home.frame import page_head
from memory_home.items import Context, row
from memory_home.paging import pager
from memory_home.words import counted, words
from memory_ui.chips import type_icon

__all__ = ["sheet"]


def sheet(answer: dict, context: Context, *, kind: str = "") -> tuple[str, str]:
    """(the browser tab's title, the page's sheet) for the overview
    `answer` of the documents, of one `kind` ("Receipt") or of all ("")."""
    w = words(context.language)
    part = answer.get("documents") or {}
    title = kind or w["documents"]
    facts = escape(counted(part.get("count", 0), w["document_count"]))
    if kind:
        facts += f' · <a href="{escape(addresses.documents())}">{escape(w["all_documents"])}</a>'
    head = page_head("document", w["documents"] if kind else w["everything"], title,
                     f'<span class="count-line">{facts}</span>', kind=kind)
    newest = sections.section("documents", context, sections.listed(part, context),
                              part.get("count") or None, key="newest")
    body = (_attention(answer, context) + newest + pager(part, addresses.documents(kind), context)
            + sections.links(answer, context))
    return title, (f'<article class="sheet home">{head}{_tiles(part, context, kind)}'
                   f'<div class="sections">{body}</div></article>')


# ── Parts ────────────────────────────────────────────────────────────────

def _attention(answer: dict, context: Context) -> str:
    """The documents that ask the family to act, from the answer's
    `attention` part; "" with none, so the page then starts with the newest."""
    part = answer.get("attention") or {}
    items, count = part.get("items", []), part.get("count", 0)
    if not items:
        return ""
    shown = words(context.language)["shown_of"].format(shown=len(items), n=count)
    more = f'<p class="empty-text">{escape(shown)}</p>' if count > len(items) else ""
    return sections.section("attention", context, sections.rows(_asking(i, context) for i in items) + more, count)


def _asking(item: dict, context: Context) -> str:
    """One document that asks: its to-do's due day, or "Overdue" once that
    has passed, else the document's own day. The quiet line names the letter
    behind a to-do and the kind, without the sender and the people, because
    the row is about what to do."""
    due = item.get("due", "")
    overdue = bool(due) and due < context.today.isoformat()
    when = words(context.language)["overdue"] if overdue else context.day_words(due or item.get("day"))
    line = {k: v for k, v in item.items() if k not in ("sender", "persons")}
    return row(line, context, when=when, line=escape(item.get("source", "")), overdue=overdue)


def _tiles(part: dict, context: Context, chosen: str) -> str:
    """"All documents" and one tile per kind with documents, most first,
    from the answer's `documents` part; the tile of the page shown carries
    `aria-current`. "" with none."""
    kinds = part.get("kinds", [])
    named = [k for k in kinds if k.get("kind") and k.get("count")]
    if not kinds:
        return ""
    w = words(context.language)
    newest = max((k["newest"] for k in kinds if k.get("newest")), key=lambda i: i.get("day", ""),
                 default=None)
    tiles = [_tile(addresses.documents(), w["all_documents"], "", part.get("total", 0),
                   newest, context, current=not chosen)]
    tiles += [_tile(addresses.documents(k["kind"]), k["kind"], k["kind"], k["count"], k.get("newest"),
                    context, current=k["kind"] == chosen) for k in named]
    return (f'<nav class="kindcards" aria-label="{escape(w["kinds_label"])}">'
            f'{"".join(tiles)}</nav>')


def _tile(href: str, label: str, kind: str, count: int, newest: dict | None, context: Context, *,
          current: bool) -> str:
    """One tile: the count first, then the kind, then the day of its
    newest document. The title is left out because it made every tile
    two lines taller; the "Newest" list under the tiles names the documents."""
    w = words(context.language)
    when = ""
    if newest:
        day = context.day_words(newest.get("day"))
        when = w["newest_on"].format(day=day) if day else ""
    mark = ' aria-current="page"' if current else ""
    return (f'<a class="kindcard" data-type="document" href="{escape(href)}"{mark}>'
            f'<span class="kc-top">{type_icon("document", kind=kind, size=16)}'
            f'<span class="kc-n">{count}</span></span>'
            f'<span class="kc-label">{escape(label)}</span>'
            + (f'<span class="kc-day">{escape(when)}</span>' if when else "") + "</a>")
