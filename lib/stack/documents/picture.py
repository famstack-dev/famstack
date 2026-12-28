"""stack.documents.picture: one page of a filed PDF as a PNG, with a quote marked.

    render(pdf, 47)                                  # the page
    render(pdf, 47, locate(pages[46], "drei Monate"))   # with the quote behind a colour

It takes a `Span` and never a text, because a picture must not show words that the page does not have.
"""

from __future__ import annotations

import ctypes
import io
from collections.abc import Iterator

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageChops, ImageDraw

from .pages import opened, text_of
from .quotes import Span

__all__ = ["render"]

# Small print stays readable, and an A4 page is about 900 by 1300 pixels.
_DPI = 110
_POINTS_PER_INCH = 72
_MARK_COLOUR = (255, 235, 90)


def render(pdf: bytes, number: int, span: Span | None = None) -> bytes:
    """Page `number` of `pdf` as a PNG, with `span` marked.

    Raises ValueError for a page that the document does not have, and for a
    span of another page. Raises `UnreadablePdf` as `pages_of` does.
    """
    with opened(pdf) as document:
        if not 1 <= number <= len(document):
            raise ValueError(f"no page {number}: the document has {len(document)}")
        if span and span.page != number:
            raise ValueError(f"the quote stands on page {span.page}, not on page {number}")
        page = document[number - 1]
        picture = page.render(scale=_DPI / _POINTS_PER_INCH).to_pil().convert("RGB")
        if span:
            picture = _marked(picture, page, span)
    png = io.BytesIO()
    picture.save(png, format="PNG")
    return png.getvalue()


def _marked(picture: Image.Image, page: pdfium.PdfPage, span: Span) -> Image.Image:
    """`picture` with the parts of `span` behind a colour, their letters still black."""
    marker = Image.new("RGB", picture.size, "white")
    draw = ImageDraw.Draw(marker)
    for box in _boxes(page, span):
        (left, top), (right, bottom) = (_pixel(page, picture.size, *corner) for corner in box)
        # A page can be turned, and its top left corner is then another one.
        draw.rectangle((min(left, right), min(top, bottom), max(left, right), max(top, bottom)),
                       fill=_MARK_COLOUR)
    return ImageChops.multiply(picture, marker)


def _boxes(page: pdfium.PdfPage, span: Span) -> Iterator[tuple[tuple[float, float], tuple[float, float]]]:
    """The top left and bottom right corner of each line that `span` covers, in the page's points."""
    text = page.get_textpage()
    as_drawn = text_of(text)
    for start, end in span.parts:
        first, last = (_char_index(text, as_drawn, i) for i in (start, end - 1))
        for i in range(text.count_rects(first, last - first + 1)):
            left, bottom, right, top = text.get_rect(i)
            yield (left, top), (right, bottom)


def _char_index(text: pdfium.PdfTextPage, as_drawn: str, position: int) -> int:
    """pdfium's number of the character at `position` of the text.

    pdfium leaves some characters out of the text, and it counts UTF-16 units.
    """
    units = len(as_drawn[:position].encode("utf-16-le")) // 2
    return pdfium_c.FPDFText_GetCharIndexFromTextIndex(text, units)


def _pixel(page: pdfium.PdfPage, size: tuple[int, int], x: float, y: float) -> tuple[int, int]:
    """Where the point (x, y) of the page is in a picture of `size`, for a turned or cropped page too."""
    across, down = ctypes.c_int(), ctypes.c_int()
    pdfium_c.FPDF_PageToDevice(page, 0, 0, *size, 0, x, y, across, down)
    return across.value, down.value
