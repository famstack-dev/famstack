"""stack.documents: a filed document's archived PDF, searched, quoted and shown.

    pages = pages_of(pdf)                                    # pages: one Page per page, counted from 1
    PageIndex(pages).search("Kündigung Frist", limit=5)      # page_search: [(47, "... drei Monate ..."), ...]
    span = locate(pages[46], "drei Monate vor dem Ablauf")   # quotes: where the quote stands, or None
    render(pdf, 47, span)                                    # picture: the page as a PNG, the quote marked

Everything here is pure: bytes and text go in, and nothing is stored.
A caller reads the PDF from Paperless at `pages.SOURCE_PATH`.

This package needs pypdfium2 and Pillow, which the containers have.
The host's command line must not import it, because the host has only the standard library.
"""
