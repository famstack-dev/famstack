"""What becomes of the model's last reply: an answer with its quotes, or a fixed line.

    read_reply('{"found": true, "answer": "...", "citations": [...]}')    # the dict, or None
    answer_from(reply, document)      # Answer(answer="...", quotes=(Quote(...),), why_none=None)

SAFETY: the reply is the model's text, made from a document that can come from outside.
A line break in it could forge a line of the command's output, such as a checked quote.
Each text therefore becomes one printable line with a limit.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from stack.documents.quotes import locate

from .document import Document

NOT_FINISHED = "I did not finish reading."
CANNOT_ANSWER = "I cannot answer now."
NOT_IN_THE_DOCUMENT = "I found no answer to that in this document. It is {title}."

MAX_ANSWER, MAX_QUOTE, MAX_QUOTES = 600, 300, 5


@dataclass(frozen=True)
class Quote:
    """Words the model quoted. `checked` says that the code found them on `page`."""

    page: int | None
    text: str
    checked: bool


@dataclass(frozen=True)
class Answer:
    """An answer with its quotes. Without an answer, `why_none` can say why."""

    answer: str | None = None
    quotes: tuple[Quote, ...] = ()
    why_none: str | None = None


def read_reply(text: str) -> dict | None:
    """The last JSON object in `text` that has the asked shape, or None.

    A model can write words around it, or stop in the middle of it.
    """
    decoder = json.JSONDecoder()
    for start in reversed([i for i, char in enumerate(text) if char == "{"]):
        try:
            reply, _end = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if _as_asked(reply):
            return reply
    return None


def _as_asked(reply: object) -> bool:
    if not isinstance(reply, dict) or not isinstance(reply.get("found"), bool):
        return False
    text = reply.get("answer")
    return not reply["found"] or (isinstance(text, str) and bool(text.strip()))


def answer_from(reply: dict, document: Document) -> Answer:
    """The answer that `reply` gives about `document`.

    The model's own words are dropped when it found nothing, because they can
    hold what it knows from elsewhere.
    """
    if not reply["found"]:
        return Answer(why_none=NOT_IN_THE_DOCUMENT.format(title=document.title))
    cited = reply.get("citations")
    cited = [c for c in cited if isinstance(c, dict)] if isinstance(cited, list) else []
    return Answer(_one_line(reply["answer"], MAX_ANSWER),
                  tuple(_quote(c, document) for c in cited[:MAX_QUOTES]))


def _quote(cited: dict, document: Document) -> Quote:
    page, words = document.page(cited.get("page")), str(cited.get("quote") or "")
    # A quotation mark inside the quote could end it early in the output.
    shown = _one_line(words, MAX_QUOTE).replace('"', "'")
    return Quote(page.number if page else None, shown,
                 checked=page is not None and locate(page, words) is not None)


def _one_line(text: str, limit: int) -> str:
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"
