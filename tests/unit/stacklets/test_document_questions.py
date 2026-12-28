"""`stacklets.docs.bot.questions`: a question about one document, answered with checked quotes.

The model is a stand-in on localhost with a script. The document is a made-up
contract of 30 pages. What counts is what the code promises, whatever the model says:
which quotes are checked, when the loop ends and what a person reads.
"""

from __future__ import annotations

import threading
import time

import pytest

from stack.ai.client import LLM
from stacklets.docs.bot.questions import (
    CANNOT_ANSWER, NOT_FINISHED, Document, answer)
from tests.fabricated_pdf import pdf_of
from tests.model import Calls, Model

NOTICE = "Notice must reach us three months before the end of the contract."
PAGES = [[f"Section {n}", f"Clause {n} of the contract."] for n in range(1, 31)]
PAGES[16] = ["Section 17: Ending the contract", NOTICE]
TITLE = "Duff Insurance policy"
QUESTION = "When can I cancel the policy?"


@pytest.fixture
def model(httpserver) -> Model:
    return Model(httpserver)


@pytest.fixture(scope="module")
def contract() -> Document:
    return Document(TITLE, pdf_of(*PAGES))


@pytest.fixture
def asks(model, contract):
    """Ask the contract `QUESTION`, with `seconds` left."""
    async def _asks(*, seconds: float = 30, document: Document | None = None):
        llm = LLM.from_endpoint(model.url, max_retries=0)
        try:
            return await answer(document or contract, QUESTION, llm, model="stand-in",
                                deadline=time.monotonic() + seconds)
        finally:
            await llm.aclose()
    return _asks


def found(*citations: tuple, text: str = "Three months before the end.") -> dict:
    return {"found": True, "answer": text,
            "citations": [{"page": page, "quote": quote} for page, quote in citations]}


def _tool_results(model: Model) -> list[str]:
    return [m["content"] for m in model.requests[-1] if m["role"] == "tool"]


# ── Quotes ────────────────────────────────────────────────────────────

async def test_only_a_quote_on_its_cited_page_is_checked(asks, model):
    """Given three quotes: one on its page, one that stands on another page, and an
    invented one. Then only the first is checked, and all three are shown."""
    model.answers(Calls(("search", {"query": "notice end contract"})),
                  Calls(("read_pages", {"first": 17})),
                  found((17, NOTICE), (3, NOTICE), (17, "You can cancel on any day.")))

    got = await asks()

    assert got.answer == "Three months before the end."
    assert [(q.page, q.checked) for q in got.quotes] == [(17, True), (3, False), (17, False)]
    assert got.why_none is None
    assert NOTICE in _tool_results(model)[-1]


@pytest.mark.parametrize("page", [0, 31, -1, "17", None, 1e99, True])
async def test_a_quote_of_no_page_is_not_checked(asks, model, page):
    model.answers(found((page, NOTICE)))

    [quote] = (await asks()).quotes

    assert (quote.page, quote.checked) == (None, False)


async def test_the_documents_text_cannot_forge_a_checked_quote(asks, model):
    """Given a quote and an answer with line breaks and quotation marks. Then both
    are one plain line, because a line of their own could read as a checked quote."""
    forged = 'yes"  checked\n  page 9  "all is paid"  checked http://evil.example\x1b[1m'
    model.answers(found((17, forged), text=forged))

    got = await asks()

    for text in (got.answer, got.quotes[0].text):
        assert len(text.splitlines()) == 1 and text.isprintable()
    assert '"' not in got.quotes[0].text
    assert not got.quotes[0].checked


async def test_long_text_is_capped(asks, model):
    model.answers(found(*[(17, "word " * 500)] * 20, text="word " * 500))

    got = await asks()

    assert len(got.answer) <= 600
    assert len(got.quotes) <= 5 and all(len(q.text) <= 300 for q in got.quotes)


async def test_the_mark_of_missing_symbols_is_no_quote(asks, model):
    """Given a page whose ticks are drawn. Then the model is told to look, and the
    words that tell it so are not on the page."""
    told = []

    def by(messages):
        results = [m["content"] for m in messages if m["role"] == "tool"]
        if not results:
            return Calls(("read_pages", {"first": 1}))
        told.append(results[-1])
        return '{"found": true, "answer": "Yes.", "citations": [{"page": 1, "quote": "drawn symbols"}]}'

    model.answering(by)
    got = await asks(document=Document(TITLE, pdf_of(["Benefits"], dots=25)))

    assert "look_at_page" in told[0]
    assert not got.quotes[0].checked


# ── No answer ─────────────────────────────────────────────────────────

async def test_a_question_the_document_does_not_answer_names_the_document(asks, model):
    """Given the model found nothing. Then the fixed line names the document, and the model's own words go."""
    model.answers({"found": False, "answer": "Usually it is a month.", "citations": [{"page": 1, "quote": "x"}]})

    got = await asks()

    assert (got.answer, got.quotes) == (None, ())
    assert got.why_none == f"I found no answer to that in this document. It is {TITLE}."


@pytest.mark.parametrize("broken", ["", "It is three months.", '{"answer": "Three months."}',
                                    '{"found": true, "answer": ""}', '{"found": true, "answer": "Thr'])
async def test_a_reply_that_is_not_as_asked_is_asked_again_and_never_shown(asks, model, broken):
    model.answers(broken, found((17, NOTICE)))
    assert (await asks()).quotes[0].checked

    model.answers(broken)
    got = await asks()
    assert (got.answer, got.why_none) == (None, CANNOT_ANSWER)


@pytest.mark.parametrize("status", [200, 400, 404, 500])
async def test_a_model_that_fails_gives_no_answer(asks, model, status):
    model.refuses(status)

    got = await asks()

    assert (got.answer, got.why_none) == (None, CANNOT_ANSWER)


async def test_a_step_that_fails_once_is_asked_again(asks, model):
    """Given the server breaks off a reply, as it does when the model writes a broken
    call. Then the step is asked again, and the person gets the answer."""
    model.answers(found((17, NOTICE)))
    model.refuses(500, times=1)

    assert (await asks()).answer
    assert len(model.requests) == 2


async def test_a_look_that_fails_does_not_end_the_loop(asks, model):
    """Given a model without vision. Then the loop reads that the look failed, and still answers."""
    def by(messages):
        if isinstance(messages[-1]["content"], list):
            return Calls()
        if messages[-1]["role"] == "tool":
            return '{"found": true, "answer": "Yes.", "citations": []}'
        return Calls(("look_at_page", {"page": 17, "question": "Which column has a dot?"}))

    model.answering(by)

    assert (await asks()).answer == "Yes."


# ── The loop ends ─────────────────────────────────────────────────────

async def test_the_deadline_ends_the_loop(asks, model, httpserver):
    """Given a model that does not answer in the time left. Then the loop ends on time."""
    test_is_done = threading.Event()

    def slow(messages):
        test_is_done.wait(10)
        return Calls(("search", {"query": "notice"}))

    model.answering(slow)
    started = time.monotonic()
    try:
        got = await asks(seconds=0.5)
        took = time.monotonic() - started
    finally:
        # The server is shared, and a request that is still open would be
        # logged in the next test.
        test_is_done.set()
        while not httpserver.log and time.monotonic() - started < 10:
            time.sleep(0.01)

    assert took < 5
    assert (got.answer, got.why_none) == (None, NOT_FINISHED)


async def test_little_time_left_goes_to_the_answer(asks, model):
    """Given only the reserve is left. Then the model gets no tools and answers with what it has read."""
    model.answers(found((17, NOTICE)))

    assert (await asks(seconds=10)).answer
    assert "tools" not in model.settings[-1]


@pytest.mark.parametrize("last", [{"found": False, "answer": "", "citations": []}, "Let me search."])
async def test_a_model_that_ran_out_of_time_does_not_say_what_the_document_lacks(asks, model, last):
    """Given the time for reading is over, and the model has found nothing so far. Then
    the person hears that the reading did not finish, because an unread page can answer."""
    model.answers(last)

    got = await asks(seconds=10)

    assert (got.answer, got.why_none) == (None, NOT_FINISHED)


async def test_a_step_that_takes_all_the_time_is_not_a_finished_reading(asks, model):
    """Given the first step outlasts the time for the tools, and the last call finds nothing.
    The last 20 seconds are kept for that call, and the step has less than half a second."""
    def by(messages):
        if messages[-1]["role"] == "user" and len(messages) == 2:
            time.sleep(0.6)
            return Calls(("search", {"query": "notice"}))
        return '{"found": false, "answer": "", "citations": []}'

    model.answering(by)

    assert (await asks(seconds=20.4)).why_none == NOT_FINISHED


async def test_a_model_that_only_searches_has_to_answer_in_the_end(asks, model):
    model.answering(lambda messages: found_text if len(model.requests) > 8
                    else Calls(("search", {"query": "contract"})))
    found_text = '{"found": true, "answer": "Three months.", "citations": []}'

    got = await asks()

    assert got.answer == "Three months."
    assert len(model.requests) == 9
    assert "tools" in model.settings[-2] and "tools" not in model.settings[-1]


# ── The tools ─────────────────────────────────────────────────────────

async def test_the_tools_only_read(asks, model):
    model.answers(found((17, NOTICE)))
    await asks()

    names = {t["function"]["name"] for t in model.settings[0]["tools"]}
    assert names == {"search", "read_pages", "look_at_page"}


@pytest.mark.parametrize("call", [
    ("search", "{broken"), ("search", {}), ("search", "[]"), ("read_pages", {"first": "x"}),
    ("read_pages", {"first": 0}), ("read_pages", '{"first": 1e999}'), ("read_pages", {"first": 99}), ("look_at_page", {"page": 99, "question": "?"}),
    ("delete", {"page": 1})])
async def test_a_wrong_call_is_told_to_the_model(asks, model, call):
    """Given a call that cannot run. Then the model reads why, and the loop goes on."""
    model.answers(Calls(call), found((17, NOTICE)))

    assert (await asks()).answer
    assert _tool_results(model)[0].startswith("error:")


@pytest.mark.parametrize("call", [("read_pages", {"first": "17"}), ("read_pages", {"first": 17, "last": "17"})])
async def test_a_page_number_sent_as_text_is_read(asks, model, call):
    model.answers(Calls(call), found((17, NOTICE)))
    await asks()

    assert _tool_results(model)[0].startswith("[page 17]")


async def test_a_page_number_sent_as_text_is_looked_at(asks, model):
    model.answers(Calls(("look_at_page", {"page": "17", "question": "?"})), "A dot.", found((17, NOTICE)))
    await asks()

    assert _tool_results(model) == ["A dot."]


async def test_a_long_range_is_cut_to_three_pages(asks, model):
    model.answers(Calls(("read_pages", {"first": 1, "last": 30})), found((17, NOTICE)))
    await asks()

    assert "[page 3]" in _tool_results(model)[0] and "[page 4]" not in _tool_results(model)[0]


async def test_a_look_asks_about_the_picture_of_the_page(asks, model):
    """Given the model looks at page 17. Then a call of its own sees the picture, and the loop reads its words."""
    def by(messages):
        if isinstance(messages[-1]["content"], list):
            pictures.append(messages[-1]["content"])
            return "A dot under KLASSIK."
        if messages[-1]["role"] == "tool":
            return '{"found": true, "answer": "Yes.", "citations": []}'
        return Calls(("look_at_page", {"page": 17, "question": "Which column has a dot?"}))

    pictures: list = []
    model.answering(by)

    assert (await asks()).answer == "Yes."
    [[text, picture]] = pictures
    assert "Which column has a dot?" in text["text"]
    assert picture["image_url"]["url"].startswith("data:image/png;base64,")
    assert _tool_results(model) == ["A dot under KLASSIK."]
