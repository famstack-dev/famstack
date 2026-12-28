"""`source`: a question about one Paperless document, answered or with the pages that fit.

`stack memory source ask` runs it, with one JSON object on stdin:

    echo '{"paperless_id": 72, "title": "Duff Insurance policy", "question": "...",
           "model": "Qwen3.6-35B", "seconds_left": 79.5}' | python cli_entrypoint.py source

It prints one JSON object, whose fields are in the header of `questions/__init__.py`.
`{"error": "..."}` comes with exit 1.

`model` is the model that answers, which the host has checked. Null means that this Mac
gives only the pages. Then no model is asked, and no other question is in the way.
`seconds_left` is what the host has left of the command's time.

SAFETY: it checks no access. The host command does that before it calls, because
memory owns the rule. The agent cannot reach it, because there is no `stack docs source`.
"""

from __future__ import annotations

import json
import os
import sys
import time

from stack.documents.pages import UnreadablePdf

from ..pipeline import PaperlessAPI
from ..questions import Answer, Document, ask, one_question_at_a_time
from ..vault_entry import document_resource_url
from ._source_pdf import source_pdf

BEST_PAGES = 5

BUSY = "I am reading another document. Ask again in a minute."
NO_ANSWER = "The document archive does not answer."
NOT_THERE = "The document archive no longer has this document."
NO_PDF = "This document is not a PDF that I can read."
NO_TEXT = "This document has no text."
NO_PAGE = "No page of this document has the words of the question."


async def run(paperless: PaperlessAPI) -> int:
    started = time.monotonic()
    asked = json.load(sys.stdin)
    if asked["model"] is None:
        found = await _found(paperless, asked, started)
    else:
        with one_question_at_a_time() as free:
            found = await _found(paperless, asked, started) if free else {"error": BUSY}
    print(json.dumps(found))
    return 1 if "error" in found else 0


async def _found(paperless: PaperlessAPI, asked: dict, started: float) -> dict:
    """What the command prints: the answer and the pages, or the error."""
    try:
        pdf = await source_pdf(paperless, asked["paperless_id"])
        if pdf is None:
            return {"error": NOT_THERE}
        document = Document(asked["title"], pdf)
    except ConnectionError as e:
        print(e, file=sys.stderr)
        return {"error": NO_ANSWER}
    except UnreadablePdf:
        return {"error": NO_PDF}

    hits = [number for number, _lines in document.index.search(asked["question"], limit=BEST_PAGES)]
    if not document.has_text:
        got = Answer(why_none=NO_TEXT)
    elif asked["model"] is None:
        got = Answer(why_none=None if hits else NO_PAGE)
    else:
        got = await ask(document, asked["question"], model=asked["model"],
                        deadline=started + asked["seconds_left"])

    quoted = [quote.page for quote in got.quotes if quote.page]
    pages = list(dict.fromkeys([*quoted, *hits]))[:BEST_PAGES]
    # Each page links the whole document, because Paperless has no address for one page.
    link = document_resource_url(os.environ.get("PAPERLESS_PUBLIC_URL", ""), asked["paperless_id"])
    return {
        "answer": got.answer, "why_none": got.why_none,
        "title": document.title, "page_count": len(document.pages),
        "pages": [{"page": number, "link": link} for number in pages],
        "quotes": [{"page": q.page, "text": q.text, "checked": q.checked} for q in got.quotes],
        "seconds": round(time.monotonic() - started, 1)}
