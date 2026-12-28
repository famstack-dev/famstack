"""`source`: the pages of one Paperless document that fit a question.

`stack memory source ask` runs it, with one JSON object on stdin:

    echo '{"paperless_id": 72, "title": "Duff Insurance policy", "question": "..."}' \\
        | python cli_entrypoint.py source
    {"answer": null, "why_none": null, "title": "Duff Insurance policy", "page_count": 82,
     "pages": [{"page": 47, "link": "http://..."}], "quotes": [], "seconds": 0.4}
    {"error": "The document archive does not answer."}                              (exit 1)

SAFETY: it checks no access. The host command does that before it calls, because
memory owns the rule. The agent cannot reach it, because there is no `stack docs source`.
"""

from __future__ import annotations

import json
import os
import sys
import time

from stack.documents.page_search import PageIndex
from stack.documents.pages import UnreadablePdf, pages_of

from ..pipeline import PaperlessAPI
from ..vault_entry import document_resource_url
from ._source_pdf import source_pdf

BEST_PAGES = 5

NO_ANSWER = "The document archive does not answer."
NOT_THERE = "The document archive no longer has this document."
NO_PDF = "This document is not a PDF that I can read."
NO_TEXT = "This document has no text."
NO_PAGE = "No page of this document has the words of the question."


async def run(paperless: PaperlessAPI) -> int:
    started = time.monotonic()
    asked = json.load(sys.stdin)
    try:
        pdf = await source_pdf(paperless, asked["paperless_id"])
        if pdf is None:
            return _failed(NOT_THERE)
        pages = pages_of(pdf)
    except ConnectionError as e:
        print(e, file=sys.stderr)
        return _failed(NO_ANSWER)
    except UnreadablePdf:
        return _failed(NO_PDF)

    hits = PageIndex(pages).search(asked["question"], limit=BEST_PAGES)
    why_none = None
    if not any(page.text for page in pages):
        why_none = NO_TEXT
    elif not hits:
        why_none = NO_PAGE
    # Each page links the whole document, because Paperless has no address for one page.
    link = document_resource_url(os.environ.get("PAPERLESS_PUBLIC_URL", ""), asked["paperless_id"])
    print(json.dumps({
        "answer": None, "why_none": why_none, "title": asked["title"], "page_count": len(pages),
        "pages": [{"page": number, "link": link} for number, _lines in hits],
        "quotes": [], "seconds": round(time.monotonic() - started, 1)}))
    return 0


def _failed(said: str) -> int:
    print(json.dumps({"error": said}))
    return 1
