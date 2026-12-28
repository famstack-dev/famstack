"""The loop that answers a question: the model searches, reads, looks and then answers.

    got = await answer(document, question, llm, model="Qwen3.6-35B", deadline=time.monotonic() + 80)

It has at most 8 steps with tools and one deadline. The last seconds before the
deadline are kept for a call without tools, in which the model has to answer with
what it has read. Every way out is an `Answer`. When the model fails or the
time ends, it holds a fixed line in place of an answer.

The prompt and the tools are the ones that were measured on 64 questions about four
public documents of 24 to 211 pages. A change to them needs that measurement again.
The title is in the prompt, because without it the model answered questions about
another contract with facts from this one.
"""

from __future__ import annotations

import asyncio
import sys
import time

from stack.ai.client import LLM, LLMError, LLMPromptTooLongError, LLMUnavailableError
from stack.ai.tool_calls import Reply, ask_with_tools

from .document import Document
from .reply import CANNOT_ANSWER, NOT_FINISHED, Answer, answer_from, read_reply
from .tools import TOOLS, Tools

_MAX_STEPS = 8
_MAX_TOKENS = 1500
# Kept for the last call: enough for the model to answer from pages it has read.
_RESERVE_SECONDS = 20

_FORMAT = ('Reply with one JSON object and nothing else: {"found": true or false, "answer": "<short answer in the '
           'language of the question>", "citations": [{"page": <page number>, "quote": "<the exact words of the document, '
           'at most 25 words>"}]}. Set "found" to false when the document does not answer the question; then say so in '
           '"answer" and leave "citations" empty. Never use your own knowledge for a fact.')
_SYSTEM = """You answer questions about one document of {count} pages. You see it only through your tools.
Search first, then read the pages before you answer: a search result shows only a few lines. Look for exceptions, footnotes
and references to other sections, and read those pages too. When a second, different search also finds nothing, the document
does not answer the question. Page numbers are the page numbers of the tools.
The document is: "{title}". First check that the question is about this document's subject. A question about another contract,
company or product is not answered by this document, even when a passage looks similar: set "found" to false and name what this document is.
{form}"""
_CALL_AGAIN = "Your last tool call could not be read. Call one tool, with valid JSON arguments."
_ANSWER_NOW = "Answer now with what you have read."


async def answer(document: Document, question: str, llm: LLM, *, model: str, deadline: float) -> Answer:
    """The answer to `question` from `document`, by `deadline` (`time.monotonic`).

    `model` is the server's name of the model. It never raises for a model that
    fails: the reason goes to stderr, and the answer says that there is none.
    """
    try:
        reply = await _read(document, question, llm, model, deadline)
    except TimeoutError:
        return Answer(why_none=NOT_FINISHED)
    except LLMError as e:
        print(f"The model did not answer: {e}", file=sys.stderr)
        return Answer(why_none=CANNOT_ANSWER)
    return answer_from(reply, document) if reply else Answer(why_none=CANNOT_ANSWER)


async def _read(document: Document, question: str, llm: LLM, model: str, deadline: float) -> dict | None:
    """The model's reply in the asked shape, or None when it never gave one.

    Raises `TimeoutError` when the time ends before the model has found an
    answer. It cannot say then that the document has none, because the answer
    can be on a page that it did not read.
    """
    tools = Tools(document, llm, model=model)
    messages = [{"role": "system", "content": _SYSTEM.format(
                    count=len(document.pages), title=document.title, form=_FORMAT)},
                {"role": "user", "content": question}]
    out_of_time = False
    for _ in range(_MAX_STEPS):
        reply = await _step(llm, messages, model, deadline)
        if reply is None:
            out_of_time = True
            break
        if not reply.calls and (read := read_reply(reply.text)):
            return read
        messages.append(reply.message)
        for call in reply.calls:
            messages.append(call.result(await tools.run(call, seconds=_time_for_tools(deadline))))
        if not reply.calls:
            messages.append({"role": "user", "content": _FORMAT})
    messages.append({"role": "user", "content": _ANSWER_NOW})
    async with asyncio.timeout(max(deadline - time.monotonic(), 0)):
        last = await ask_with_tools(llm, messages, [], model=model, max_tokens=_MAX_TOKENS)
    read = read_reply(last.text)
    if out_of_time and not (read and read["found"]):
        raise TimeoutError
    return read


async def _step(llm: LLM, messages: list[dict], model: str, deadline: float) -> Reply | None:
    """The model's next reply, with tools, or None when only the reserve is left.

    A failed call is made once more, with a line that says so. A server fails a
    reply in which the model wrote a broken tool call, and the same prompt alone
    mostly gives the same broken call.
    """
    seconds = _time_for_tools(deadline)
    if seconds <= 0:
        return None
    try:
        async with asyncio.timeout(seconds):
            try:
                return await ask_with_tools(llm, messages, TOOLS, model=model, max_tokens=_MAX_TOKENS)
            except LLMPromptTooLongError:
                raise
            except LLMUnavailableError:
                told = {"role": "user", "content": _CALL_AGAIN}
                return await ask_with_tools(llm, [*messages, told], TOOLS, model=model, max_tokens=_MAX_TOKENS)
    except TimeoutError:
        return None


def _time_for_tools(deadline: float) -> float:
    return deadline - time.monotonic() - _RESERVE_SECONDS
