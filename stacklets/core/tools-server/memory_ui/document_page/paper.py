"""What a PDF says about one of its pages, and the page's picture.

    seen = await look(pdf, 4, "three months")      # Seen(count=12, is_there=True, mark="812-824")
    png = await picture(pdf, 4, seen.mark)         # b"\x89PNG..."

A mark names the marked letters by their places, `812-838.845-900`. It carries
no words, because it stands in an address. The search for the quote and the
drawing are the framework's (`stack.documents`).
"""

from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass

from stack.documents.pages import Page, UnreadablePdf, opened, text_of
from stack.documents.picture import render
from stack.documents.quotes import Span, locate

__all__ = ["Seen", "look", "picture"]

# pdfium is not made for two threads at once, and each page is read in a worker thread.
_ONE_PDF_AT_A_TIME = threading.Lock()

_MARK = re.compile(r"\d{1,9}-\d{1,9}(\.\d{1,9}-\d{1,9})*", re.ASCII)


@dataclass(frozen=True)
class Seen:
    """How many pages the PDF has, and whether the asked one is among them.

    `mark` names the places of the quote on it. It is "" when the quote does not stand there.
    """

    count: int
    is_there: bool
    mark: str = ""


async def look(pdf: bytes, number: int, quote: str) -> Seen | None:
    """What `pdf` says about page `number` and `quote`. None for bytes that are no readable PDF."""
    return await asyncio.to_thread(_look, pdf, number, quote)


async def picture(pdf: bytes, number: int, mark: str) -> bytes | None:
    """Page `number` as a PNG with `mark` in yellow. None when the PDF, the page or the mark does not exist."""
    return await asyncio.to_thread(_drawn, pdf, number, mark)


def _look(pdf: bytes, number: int, quote: str) -> Seen | None:
    try:
        with _ONE_PDF_AT_A_TIME, opened(pdf) as document:
            if not 1 <= number <= len(document):
                return Seen(len(document), False)
            page = Page(number, "", as_drawn=text_of(document[number - 1].get_textpage()))
            span = locate(page, quote)
            mark = ".".join(f"{start}-{end}" for start, end in span.parts) if span else ""
            return Seen(len(document), True, mark)
    except UnreadablePdf:
        return None


def _drawn(pdf: bytes, number: int, mark: str) -> bytes | None:
    try:
        with _ONE_PDF_AT_A_TIME:
            with opened(pdf) as document:
                if not 1 <= number <= len(document):
                    return None
                letters = len(text_of(document[number - 1].get_textpage()))
            if not mark:
                return render(pdf, number)
            span = _span(number, mark, letters)
            return render(pdf, number, span) if span else None
    except UnreadablePdf:
        return None


def _span(number: int, mark: str, letters: int) -> Span | None:
    """The places that `mark` names on page `number`; None when its `letters` letters do not reach them."""
    if not _MARK.fullmatch(mark):
        return None
    parts = tuple((int(start), int(end)) for start, end in (part.split("-") for part in mark.split(".")))
    if not all(start < end <= letters for start, end in parts):
        return None
    return Span(number, parts)
