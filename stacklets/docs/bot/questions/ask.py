"""A question asked with the AI server that the bot runner's settings name.

    got = await ask(document, "When can I cancel?", model="Qwen3.6-35B", deadline=time.monotonic() + 80)
"""

from __future__ import annotations

import sys

from stack.ai.client import LLM, LLMError

from .document import Document
from .loop import answer
from .reply import CANNOT_ANSWER, Answer


async def ask(document: Document, question: str, *, model: str, deadline: float) -> Answer:
    """`loop.answer` with a client of its own. A stack without an AI server cannot answer."""
    try:
        # No retries of the client's own: a call that timed out would start
        # again and take the time that is kept for the last call.
        llm = LLM.from_env(max_retries=0)
    except LLMError as e:
        print(e, file=sys.stderr)
        return Answer(why_none=CANNOT_ANSWER)
    try:
        return await answer(document, question, llm, model=model, deadline=deadline)
    finally:
        await llm.aclose()
