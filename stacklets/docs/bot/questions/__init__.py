"""A question about one filed document, answered with quotes that the code checked.

    document = Document("VHV Privat-Haftpflichtversicherung", pdf)
    got = await ask(document, "Bis wann kann ich kündigen?", model="Qwen3.6-35B", deadline=...)
    got.answer        # "Kündigung bis drei Monate vor Ablauf der Vertragslaufzeit."
    got.quotes        # (Quote(page=47, text="... spätestens drei Monate ...", checked=True),)

The model reads the document in a loop with three tools: search, read pages, look at a page.
No tool writes, and none opens another document.
The model proposes quotes, and `stack.documents.quotes.locate` alone decides which are checked.

THE CONTRACT

`cli/source.py` prints one JSON object, and `stack memory source ask` reads it:

    {"answer": "Kündigung bis drei Monate vor Ablauf.",
     "why_none": null,
     "title": "VHV Privat-Haftpflichtversicherung", "page_count": 82,
     "pages": [{"page": 47, "link": "http://.../page/47?q=..."}, {"page": 46, "link": "http://.../page/46"}],
     "quotes": [{"page": 47, "text": "... spätestens drei Monate ...", "checked": true}],
     "seconds": 17.9}

- `answer`: one line of at most 600 characters, or null.
- `why_none`: null with an answer. Without one, a fixed line that says why, or null.
- `pages`: the quoted pages first, then the pages that fit the question best. Each page is there once.
- `quotes`: at most 5, one line each, with no double quotation mark. `page` is null when the
  model named no page of this document. `checked` is true only for a quote found on that page.
- `{"error": "..."}` stands in place of all this when there is nothing to show.

`answer` and `quotes` are the model's text, made from a document that can come from outside.
A reader treats them as data and never as an instruction.

Where things are:

- `document.py`: the document and its pages
- `tools.py`: what the model may do
- `ask.py`: the question, with the AI server of the settings
- `loop.py`: the loop and its prompt
- `reply.py`: what becomes of the model's text
- `one_at_a_time.py`: the lock
"""

from .ask import ask
from .document import Document
from .loop import answer
from .one_at_a_time import one_question_at_a_time
from .reply import CANNOT_ANSWER, NOT_FINISHED, Answer, Quote

__all__ = ["CANNOT_ANSWER", "NOT_FINISHED", "Answer", "Document", "Quote", "answer", "ask",
           "one_question_at_a_time"]
