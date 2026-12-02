"""Clip a long quote under Sources on a note's card page.

A note shows its text, then `## Sources` with the message as sent. A long
message repeats the whole text below the card's own, so each quote past
`LONG_QUOTE_CHARS` is wrapped as a clipped quote: the page's script
(`static/memory.js`) cuts it to its first lines, fades it out and adds
"Show all" / "Show less" from the wrapper's `data-more` and `data-less`.
The server only marks the quote. Without the script nothing is cut, so
every quote shows in full.

    clip_sources(html, more="Show all", less="Show less")
    # '<h3>Sources</h3><div class="quoteclip" data-more="Show all" ...><blockquote>…'

A card with no text of its own, nothing before its Sources heading, keeps
every quote in full, because the quote is all the card has.

Pure: no I/O.
"""

from __future__ import annotations

import re
from html import escape

__all__ = ["clip_sources", "LONG_QUOTE_CHARS"]

# About six lines of a phone's width at the sheet's type size: a quote
# longer than this would push the card's own parts far down the page.
LONG_QUOTE_CHARS = 400

# The heading is "Sources" in every language, as the card file writes it
# (`stack.cards.sources.SOURCES_HEADING`); the page's renderer sets its level.
_SOURCES_HEADING = re.compile(r"<h([1-6])[^>]*>\s*Sources\s*</h\1>")
_QUOTE = re.compile(r"<blockquote\b.*?</blockquote>", re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


def clip_sources(html: str, *, more: str, less: str) -> str:
    """`html` (a card's rendered text) with each long quote after its
    Sources heading wrapped as a clipped quote. `more` and `less` are the
    two button words. `html` comes back unchanged without a heading, or
    when nothing stands before it."""
    heading = _SOURCES_HEADING.search(html)
    if not heading or not _TAG.sub("", html[:heading.start()]).strip():
        return html
    head, tail = html[:heading.end()], html[heading.end():]
    return head + _QUOTE.sub(lambda m: _wrapped(m.group(0), more, less), tail)


def _wrapped(quote: str, more: str, less: str) -> str:
    if len(_TAG.sub("", quote)) <= LONG_QUOTE_CHARS:
        return quote
    return f'<div class="quoteclip" data-more="{escape(more)}" data-less="{escape(less)}">{quote}</div>'
