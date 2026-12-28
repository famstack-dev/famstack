"""What the model may do with the document: search it, read its pages, look at one page.

    tools = Tools(document, llm, model="Qwen3.6-35B")
    await tools.run(call, seconds=40)     # "page 47: § 11 Kündigung / ..."

A call answers with text in every case. A call that cannot run answers with
`error: ...`, because the model can correct it.

`look_at_page` is a model call of its own. It gets the picture of the page and one
question and returns words, because pictures would fill the loop's prompt.
"""

from __future__ import annotations

import asyncio
import json

from stack.ai.client import LLM, LLMError, LLMImage
from stack.ai.tool_calls import ToolCall
from stack.documents.picture import render

from .document import Document

_MAX_PAGES_READ = 3
_MAX_LOOK_TOKENS = 500


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOLS = [
    _tool("search", "Full-text search in the document. Returns the best pages with the matching lines. Use the words "
          "the document would use, not the question's words; try synonyms in a second search.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("read_pages", "Read the full text of one to three pages. A longer range is cut to three.",
          {"first": {"type": "integer"}, "last": {"type": "integer"}}, ["first"]),
    _tool("look_at_page", "Ask one question about the picture of a page. Use it when the text of a page is not enough: "
          "a table with symbols or ticks, a chart, a form, a scan.",
          {"page": {"type": "integer"}, "question": {"type": "string"}}, ["page", "question"]),
]

# Said in front of a page's text. It is not part of the page, and no quote can be found in it.
_MARK = "[This page has {what} that this text does not show. Use look_at_page to see them.]"
_LOOK = ("Answer from this page only. Name the row, the column and what you see there. Explain a symbol with the legend "
         "of the page. Say it when the page does not show it.\nQuestion: ")


class Tools:
    """The tools over one document.

        text = await Tools(document, llm, model="Qwen3.6-35B").run(call, seconds=40)
    """

    def __init__(self, document: Document, llm: LLM, *, model: str):
        self._document, self._llm, self._model = document, llm, model

    async def run(self, call: ToolCall, *, seconds: float) -> str:
        """What `call` gives, as text for the model. A look ends after `seconds`."""
        try:
            args = json.loads(call.arguments)
            # `int`, because a model also writes a page number as text.
            if call.name == "search":
                return self._search(args["query"])
            if call.name == "read_pages":
                return self._read(int(args["first"]), int(args.get("last") or args["first"]))
            if call.name == "look_at_page":
                async with asyncio.timeout(max(seconds, 0)):
                    return await self._look(int(args["page"]), args["question"])
            return f"error: there is no tool {call.name}"
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError) as e:
            return f"error: wrong arguments: {e}"
        except TimeoutError:
            return "error: there is no time left to look at the page"
        except LLMError as e:
            return f"error: the page could not be looked at: {e}"

    def _search(self, query: str) -> str:
        hits = self._document.index.search(query)
        return "\n".join(f"page {number}: {self._mark(number)}{lines}" for number, lines in hits) or "nothing found"

    def _read(self, first: int, last: int) -> str:
        last = min(last, first + _MAX_PAGES_READ - 1)
        read = [f"[page {page.number}]\n{self._mark(page.number)}{page.text}"
                for number in range(first, max(first, last) + 1) if (page := self._document.page(number))]
        return "\n\n".join(read) or self._no_page(first)

    async def _look(self, number: int, question: str) -> str:
        if self._document.page(number) is None:
            return self._no_page(number)
        picture = LLMImage(render(self._document.pdf, number), "image/png")
        return await self._llm.complete("documents", _LOOK + question, images=[picture], temperature=0,
                                        model_override=self._model, max_tokens=_MAX_LOOK_TOKENS)

    def _no_page(self, number: int) -> str:
        return f"error: there is no page {number}, the document has {len(self._document.pages)}"

    def _mark(self, number: int) -> str:
        page = self._document.page(number)
        return _MARK.format(what=" and ".join(page.missing)) + "\n" if page and page.missing else ""
