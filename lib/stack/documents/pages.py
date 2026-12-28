"""stack.documents.pages: the pages of a filed PDF, with their text.

    pages = pages_of(pdf)
    pages[46].number, pages[46].text      # (47, "§ 11 Kündigung ...")

Every reader takes the PDF at `SOURCE_PATH` and counts from 1.
Only then page 47 is the same page in an answer, a link and a picture.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

__all__ = ["SOURCE_PATH", "Page", "UnreadablePdf", "opened", "pages_of", "text_of"]

# Paperless's address of the archived PDF. It has a text layer, also for a scan.
# The original file can have other pages, or be no PDF.
SOURCE_PATH = "/api/documents/{id}/download/"


class UnreadablePdf(ValueError):
    """The bytes are no PDF, or a broken or an encrypted one."""


@dataclass(frozen=True)
class Page:
    """One page: its number from 1, its text, and what a person sees that the text lacks.

        Page(number=47, text="§ 11 Kündigung\\n...", missing=("drawn symbols",))

    `as_drawn` is the text exactly as the PDF gives it. A `quotes.Span` counts in it.
    """

    number: int
    text: str
    missing: tuple[str, ...] = ()
    as_drawn: str = field(default="", repr=False)


# ── A PDF becomes pages ───────────────────────────────────────────────

# A table's dots and ticks are often drawn, and the text layer then lacks them.
# Fewer than this many small shapes are decoration.
_MIN_SYMBOLS = 20
_SYMBOL_POINTS = (3, 16)
# A picture smaller than this share of the page is a logo.
_MIN_PICTURE_SHARE = 0.05
# Shapes can sit in groups inside groups.
_GROUP_DEPTH = 4


def pages_of(pdf: bytes) -> list[Page]:
    """Every page of `pdf`, in order. Raises `UnreadablePdf` for bytes that pdfium cannot open."""
    with opened(pdf) as document:
        return [_page(number, page) for number, page in enumerate(document, 1)]


@contextlib.contextmanager
def opened(pdf: bytes) -> Iterator[pdfium.PdfDocument]:
    """The open document while the block runs. Raises `UnreadablePdf` as `pages_of` does."""
    try:
        document = pdfium.PdfDocument(pdf)
    except pdfium.PdfiumError as e:
        raise UnreadablePdf(str(e)) from e
    try:
        yield document
    finally:
        document.close()


def _page(number: int, page: pdfium.PdfPage) -> Page:
    as_drawn = text_of(page.get_textpage())
    return Page(number, _readable(as_drawn), _missing(page), as_drawn)


def text_of(textpage: pdfium.PdfTextPage) -> str:
    """The page's text as the PDF gives it.

    The range is named, because pypdfium2 4 reads a call without one another way.
    """
    count = textpage.count_chars()
    return textpage.get_text_range(0, count) if count else ""


# A hyphen at a line end, before the rest of the word. pdfium writes U+FFFE for
# it and drops the line break. "Kranken- und Unfallversicherung" keeps its
# hyphen, because a word follows and not a rest.
_SPLIT_WORD = re.compile(r"(?<=\w)(?:\ufffe|-\n\s*)(?=[a-zß-öø-ÿ])(?!(?:und|oder|bzw|and|or)\b)")


def _readable(text: str) -> str:
    """`text` with ligatures as letters, and a word that a line end splits joined again."""
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\u00ad", "")
    return _SPLIT_WORD.sub("", text).replace("\ufffe", "-").strip()


def _missing(page: pdfium.PdfPage) -> tuple[str, ...]:
    """What the page shows and its text layer does not hold."""
    width, height = page.get_size()
    smallest, largest = _SYMBOL_POINTS
    symbols, picture = 0, False
    for drawn in page.get_objects(max_depth=_GROUP_DEPTH):
        if drawn.type not in (pdfium_c.FPDF_PAGEOBJ_PATH, pdfium_c.FPDF_PAGEOBJ_IMAGE):
            continue
        left, bottom, right, top = _bounds(drawn)
        wide, high = right - left, top - bottom
        if drawn.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
            picture = picture or wide * high > _MIN_PICTURE_SHARE * width * height
        elif smallest <= wide <= largest and smallest <= high <= largest:
            symbols += 1
    return (("drawn symbols",) if symbols >= _MIN_SYMBOLS else ()) + (("a picture",) if picture else ())


def _bounds(drawn: pdfium.PdfObject) -> tuple[float, float, float, float]:
    """Left, bottom, right and top. pypdfium2 5 renamed the method, and the containers allow 4 and 5."""
    return drawn.get_bounds() if hasattr(drawn, "get_bounds") else drawn.get_pos()
