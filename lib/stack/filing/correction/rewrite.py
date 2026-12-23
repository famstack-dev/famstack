"""rewrite: step 3 of a correction, the card's text with a wrong fact fixed.

    messages = rewrite_messages("Swimming on Monday at 4.", ["Marge: it is Tuesday"],
                                [FactChange("Monday", "Tuesday")], language="en")
    answer = await classifier.corrected_text(messages)
    read_text(answer)     # 'Swimming on Tuesday at 4.'

Step 1 (`extract`) says that a fact in the card's text is wrong and names
its old and new value. Only then does this step run: the model gets the
card's text, the replies and the values, and answers the text with the
fact fixed. A correction of people, a title, a date or a tag changes no
text, so it takes no second call.

The step sees only the text and the values, never the card's other
fields, so it has nothing else to rewrite. The caller checks the new text
against the source where one exists (`stack.filing.clean_words`). The
module is pure.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from stack.ai.transcripts import fingerprint
from stack.filing.correction.extract import FactChange

__all__ = ["REWRITE_TEMPLATE", "read_text", "rewrite_messages"]

_SYSTEM = """You update a family card's text or summary to fix one or more wrong facts.
Return ONLY a JSON object: {"text": "the updated text"}

Rules:
- Keep the card's language, structure, lists, and every unchanged detail verbatim.
- Replace only the wrong fact(s) named in the reply and fact_changes; remove the old wrong value completely.
- Do not append the reply as a new sentence or mention who wrote the reply.
- Do not add new facts, commentary, or headings."""

# A short hash of the step's prompt; the card's sidecar records it.
REWRITE_TEMPLATE = fingerprint(_SYSTEM)


def rewrite_messages(text: str, corrections: Sequence[str], facts: Sequence[FactChange], *,
                     language: str = "") -> list[dict[str, str]]:
    """The step 3 messages: fix `facts` in `text`, as `corrections` ask.

    ``corrections`` are the replies with their writer, as for
    `extract.extract_messages`. ``language`` is the card's language code;
    empty leaves it to the text.
    """
    changes = [{"old": f.old, "new": f.new} for f in facts]
    lines = [f"Card language: {language}"] if language else []
    lines += [f"Current card text:\n---\n{text}\n---",
              "Reply:\n" + "\n".join(corrections),
              f"Fact changes to apply: {json.dumps(changes, ensure_ascii=False)}"]
    return [{"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "\n\n".join(lines)}]


def read_text(answer: object) -> str:
    """The new text of the model's step 3 `answer`; "" when it holds none.

        read_text({"text": " Swimming on Tuesday. "})   # 'Swimming on Tuesday.'
        read_text({}), read_text("no")                  # ('', '')
    """
    if not isinstance(answer, dict):
        return ""
    text = answer.get("text")
    return text.strip() if isinstance(text, str) else ""
