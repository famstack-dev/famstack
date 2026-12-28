"""A small PDF with a text layer, made from the lines of its pages.

    pdf_of(["Duff Insurance policy", "Notice period"], ["The end"])     # two pages
    pdf_of(["Benefits"], dots=25)                                       # with 25 drawn dots on each page

Paperless keeps such a PDF for every document. The bytes are written by hand,
because the test extra has no package that lays out a PDF.
"""

from __future__ import annotations

PAGE_WIDTH, PAGE_HEIGHT = 595, 842
LEFT, TOP, LINE_HEIGHT, FONT_SIZE = 72, 770, 20, 12


def pdf_of(*pages: list[str], dots: int = 0) -> bytes:
    """The PDF whose pages show these lines, one below the other from the top."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for i, lines in enumerate(pages):
        drawn = _drawn(lines, dots)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(drawn), drawn))
    return _file(objects)


def _drawn(lines: list[str], dots: int) -> bytes:
    text = b"".join(
        b"BT /F1 %d Tf %d %d Td (%s) Tj ET\n"
        % (FONT_SIZE, LEFT, TOP - n * LINE_HEIGHT, _escaped(line)) for n, line in enumerate(lines))
    return text + b"".join(b"%d 100 6 6 re f\n" % (LEFT + 10 * n) for n in range(dots))


def _escaped(line: str) -> bytes:
    return line.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _file(objects: list[bytes]) -> bytes:
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + (b"xref\n0 %d\n0000000000 65535 f \n%s" % (len(objects) + 1, table)
                  + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                  % (len(objects) + 1, len(out)))
