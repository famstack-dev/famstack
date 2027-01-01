"""`page`: one page of a Paperless document as a picture, for `stack memory look`.

    python cli_entrypoint.py page 72 3
    # {"page_count": 82, "mime": "image/png", "data": "<base64>"}
    python cli_entrypoint.py page 72 90
    # {"page_count": 82}

It prints one JSON object. The picture goes in it as base64, because the host
reads the output as text. A page past the end gives the count alone.
`{"error": "..."}` comes with exit 1.

SAFETY: it checks no access. The host command does that before it calls, because
memory owns the rule. The agent cannot reach it, because there is no `stack docs page`.
"""

from __future__ import annotations

import base64
import json
import sys

from stack.documents.pages import UnreadablePdf, opened
from stack.documents.picture import render

from ..pipeline import PaperlessAPI
from ._source_pdf import source_pdf
from .source import NO_ANSWER, NO_PDF, NOT_THERE


async def run(paperless: PaperlessAPI, argv: list[str]) -> int:
    document, number = map(int, argv)
    found = await _page(paperless, document, number)
    print(json.dumps(found))
    return 1 if "error" in found else 0


async def _page(paperless: PaperlessAPI, document: int, number: int) -> dict:
    """What the command prints: the page and the count, or the error."""
    try:
        pdf = await source_pdf(paperless, document)
        if pdf is None:
            return {"error": NOT_THERE}
        with opened(pdf) as pages:
            count = len(pages)
        if number > count:
            return {"page_count": count}
        picture = render(pdf, number)
    except ConnectionError as e:
        print(e, file=sys.stderr)
        return {"error": NO_ANSWER}
    except UnreadablePdf:
        return {"error": NO_PDF}
    return {"page_count": count, "mime": "image/png", "data": base64.b64encode(picture).decode()}
