"""Label the Sources heading and clip a long quote under it on a card page.

A note shows its text, then `## Sources` with the message as sent. A long
message repeats the whole text below the card's own, so each quote past
`LONG_QUOTE_CHARS` is wrapped as a clipped quote: the page's script
(`static/memory.js`) cuts it to its first lines, fades it out and adds
"Show all" / "Show less" from the wrapper's `data-more` and `data-less`.
The server only marks the quote. Without the script nothing is cut, so
every quote shows in full.

    html = label_sources_heading(html, "Sources")
    clip_sources(html, more="Show all", less="Show less")
    # '<h3 class="label subhead sources-heading">Sources</h3><div class="quoteclip" data-more="Show all" ...><blockquote>…'

`label_sources_heading` runs first. It swaps the stored heading for the
small label in the page's language, the one Details uses, and
`clip_sources` finds the heading only in that form: called without the
label first, it clips nothing.

A card with no text of its own, nothing before its Sources heading, keeps
every quote in full, because the quote is all the card has.

Pure: no I/O.
"""

from __future__ import annotations

import re
from html import escape

from stack.cards.sources import SOURCES_HEADING

__all__ = ["clip_sources", "label_sources_heading", "LONG_QUOTE_CHARS"]

# About six lines of a phone's width at the sheet's type size: a quote
# longer than this would push the card's own parts far down the page.
LONG_QUOTE_CHARS = 400   # the script also checks the quote is taller than its box

# The heading as the card file writes it, in every language; the page's
# renderer sets its level.
_STORED_HEADING = re.compile(rf"<h([1-6])[^>]*>\s*{re.escape(SOURCES_HEADING.lstrip('# '))}\s*</h\1>")
# The page's own form of the heading: Details labels its sources the same way.
_LABELLED = '<h3 class="label subhead sources-heading">'
_SOURCES_HEADING = re.compile(rf"{re.escape(_LABELLED)}[^<]*</h3>")
_QUOTE_TAG = re.compile(r"<(/?)blockquote\b")
_TAG = re.compile(r"<[^>]+>")


def label_sources_heading(html: str, label: str) -> str:
    """`html` with the stored `Sources` heading as the small label `label`
    in the page's language, as Details writes it. Without the heading the
    html comes back unchanged."""
    return _STORED_HEADING.sub(lambda _: f"{_LABELLED}{escape(label)}</h3>", html, count=1)


def clip_sources(html: str, *, more: str, less: str) -> str:
    """`html` (a card's rendered text) with each long quote after its
    Sources heading wrapped as a clipped quote. `more` and `less` are the
    two button words. `html` comes back unchanged without a heading, or
    when nothing stands before it. A quote that holds a quoted reply is
    one quote: it ends at its own closing tag."""
    heading = _SOURCES_HEADING.search(html)
    if not heading or not _TAG.sub("", html[:heading.start()]).strip():
        return html
    return html[:heading.end()] + "".join(
        _wrapped(part, more, less) if is_quote else part
        for part, is_quote in _split_quotes(html[heading.end():]))


def _split_quotes(html: str) -> list[tuple[str, bool]]:
    """`html` cut into its top-level quotes (True) and what lies between
    them (False), by the depth of `<blockquote>` tags."""
    parts, depth, start = [], 0, 0
    for tag in _QUOTE_TAG.finditer(html):
        if tag.group(1):
            depth = max(depth - 1, 0)
            if depth == 0:
                end = html.index(">", tag.end()) + 1
                parts.append((html[start:end], True))
                start = end
        else:
            if depth == 0 and tag.start() > start:
                parts.append((html[start:tag.start()], False))
                start = tag.start()
            depth += 1
    if start < len(html):
        parts.append((html[start:], False))
    return parts


def _wrapped(quote: str, more: str, less: str) -> str:
    if len(_TAG.sub("", quote)) <= LONG_QUOTE_CHARS:
        return quote
    return f'<div class="quoteclip" data-more="{escape(more)}" data-less="{escape(less)}">{quote}</div>'
