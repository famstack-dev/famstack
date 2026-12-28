"""`stack memory source ask <id> "<question>"`: a question about a filed document.

Above the answer gate, the command prints an answer with its quotes. Without an
answer it prints the pages that fit and says why. Below the gate that is always so.

It reads a document only for a card that the people in the room may see. The
archivist must have filed that card from that document. It refuses a second
question while one runs.

The tests run it as `./stack` does, against memory's test instance. Paperless and
the model are stand-ins on localhost. The server records each request, because a
refusal must come before the first one. What the loop does with the model's
replies is in `tests/unit/stacklets/test_document_questions.py`.
"""

from __future__ import annotations

import fcntl
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import pytest

from stack.memory import put

from tests.fabricated_pdf import pdf_of
from tests.memory.unit.instance import running_memory
from tests.model import Calls, Model

POLICY = "document-3f9a0c1b2d"
MARGES_LETTER = "document-7f3a9c21e4"
BY_HAND = "document-0b6e2d91aa"
WRONG_NUMBER = "document-5c1d7e80f2"
DOWNLOAD = "/api/documents/72/download/"
NEEDS_32_GB = "Answers about documents need a Mac with 32 GB."

IN_THE_FAMILY_ROOM = ("--audience", "homer,marge")
QUESTION = "When can I cancel the policy?"


def _document(card_id: str, title: str, paperless_id: int | str) -> str:
    return (f"---\ntype: document\ncard_id: {card_id}\ntitle: {title}\n"
            f"date: \"2026-10-02\"\npaperless_id: {paperless_id}\nsource: paperless\n"
            f"timestamp: \"2026-10-02T09:14:00Z\"\n---\n\n# {title}\n")


POLICY_PATH = "family/documents/2026/10/2026-10-02-duff-insurance-policy-p72.md"
# Cards that people wrote by hand.
SEED = {
    "marge/documents/2026/10/2026-10-02-letter-p72.md": _document(MARGES_LETTER, "Letter", 72),
    "family/notes/2026/10/by-hand.md": _document(BY_HAND, "By hand", 72),
    "family/documents/2026/10/2026-10-05-receipt-p9.md": _document(WRONG_NUMBER, "Receipt", 72),
}

# Seven pages, six of which name the policy. Only page 6 says how to cancel it.
PAGES = [["Duff Insurance policy", "Table of contents"], ["What the policy covers"],
         ["What the policy leaves out"], ["The price of the policy"], ["Damage to a bowling ball"],
         ["You can cancel the policy", "three months before its end."], ["Who signed the policy"]]


@dataclass(frozen=True)
class Asked:
    """What one run of the command returned, its exit code and what it printed."""

    answer: dict
    exit: int
    told: str


@pytest.fixture
def model(httpserver) -> Model:
    return Model(httpserver)


@pytest.fixture
def memory(tmp_path, httpserver, model):
    with running_memory(tmp_path, SEED, model=model.url, paperless=httpserver.url_for("").rstrip("/")) as running:
        _files_the_policy(running)
        yield running


def _files_the_policy(memory) -> None:
    """The archivist files document 72, with the commit that its mirror makes."""
    memory.api.commit([put(POLICY_PATH, _document(POLICY, "Duff Insurance policy", 72), base="")],
                      by="homer", via="archivist-bot", kind="learn", title="Duff Insurance policy",
                      trailers={"Paperless-Id": "72", "Processing": "ocr"})


@pytest.fixture
def asks(memory, capsys):
    """`stack memory source <args>` on a Mac with the profile `profile`."""
    def _asks(*args: str, profile: str = "small", core: str = "") -> Asked:
        stack = memory.stack_with(core=f'profile = "{profile}"\n{core}')
        try:
            answer = stack.run_cli_command("memory", "source", list(args)) or {}
            exit_code = 1 if "error" in answer else 0
        except SystemExit as stopped:
            answer, exit_code = {}, stopped.code
        return Asked(answer, exit_code, capsys.readouterr().out)
    return _asks


@pytest.fixture
def paperless(httpserver):
    """Paperless holding the policy as document 72."""
    httpserver.expect_request(DOWNLOAD, method="GET", headers={"Authorization": "Token t"}) \
        .respond_with_data(pdf_of(*PAGES), content_type="application/pdf")
    return httpserver


def test_the_five_best_pages_come_with_links(asks, paperless):
    """Given a document card that Homer and Marge may see, on a Mac below the answer gate.
    When one of them asks, then the five best pages come with a link each.
    The title and the page count come too, and the reason there is no answer."""
    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    pages = homer.answer["pages"]
    assert homer.exit == 0
    assert (homer.answer["title"], homer.answer["page_count"]) == ("Duff Insurance policy", 7)
    assert [p["page"] for p in pages][0] == 6
    assert len(pages) == 5 and 5 not in [p["page"] for p in pages]
    assert all(p["link"] == paperless.url_for("/documents/72/details") for p in pages)
    assert (homer.answer["answer"], homer.answer["quotes"]) == (None, [])
    assert homer.answer["why_none"] == NEEDS_32_GB


LARGE = {"profile": "large", "core": '\n[ai]\ndefault = "a-large-model"\n'}
CLAUSE = "three months before its end."


def test_an_answer_comes_first_with_its_quotes(asks, paperless, model):
    """Given a Mac above the answer gate. Then the first line is the answer.
    Each quote says whether it is checked, and the quoted pages come first."""
    model.answers(Calls(("search", {"query": "cancel"})), {
        "found": True, "answer": "Three months before its end.",
        "citations": [{"page": 6, "quote": CLAUSE}, {"page": 5, "quote": "at any time"}]})

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION, **LARGE)

    assert homer.answer["answer"] == homer.told.splitlines()[0] == "Three months before its end."
    assert homer.answer["quotes"] == [{"page": 6, "text": CLAUSE, "checked": True},
                                      {"page": 5, "text": "at any time", "checked": False}]
    pages = [p["page"] for p in homer.answer["pages"]]
    assert pages[:2] == [6, 5] and len(pages) == len(set(pages)) == 5
    checked = [line for line in homer.told.splitlines() if line.endswith("checked")]
    assert len(checked) == 1 and CLAUSE in checked[0]
    assert homer.answer["why_none"] is None
    assert {s["model"] for s in model.settings} == {"a-large-model"}


HOME = "http://192.168.1.20:42000/go"
PAGE_VIEW = f"{HOME}/card/{POLICY}/page"


def test_each_page_links_its_page_view_with_its_quote(asks, paperless, model, memory):
    """Given core has a home address. Then a quoted page's link asks to mark its
    quote, the checked one when there are two. A page that only fits has no quote to mark."""
    memory.bot_runner_reads(LINK_BASE_URL=HOME)
    model.answers({"found": True, "answer": "Three months.", "citations": [
        {"page": 6, "quote": "at any time"}, {"page": 6, "quote": CLAUSE}]})

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION, **LARGE)

    links = {p["page"]: p["link"] for p in homer.answer["pages"]}
    assert links.pop(6) == f"{PAGE_VIEW}/6?q=three+months+before+its+end."
    assert links and links == {page: f"{PAGE_VIEW}/{page}" for page in links}
    assert f"{PAGE_VIEW}/6?q=three+months+before+its+end." in homer.told


def test_a_long_quote_is_linked_in_whole_words(asks, httpserver, model, memory):
    """Given a quote that is too long to print whole. Then its link has only words of the page."""
    clause = " ".join(f"clause{n} applies" for n in range(40))
    httpserver.expect_request(DOWNLOAD).respond_with_data(pdf_of([clause[i:i + 60] for i in range(0, len(clause), 60)]))
    memory.bot_runner_reads(LINK_BASE_URL=HOME)
    model.answers({"found": True, "answer": "Yes.", "citations": [{"page": 1, "quote": clause}]})

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, "Which clause applies?", **LARGE)

    asked = parse_qs(urlsplit(homer.answer["pages"][0]["link"]).query)["q"][0]
    assert homer.answer["quotes"][0]["checked"] and homer.answer["quotes"][0]["text"].endswith("…")
    assert len(asked) > 250 and clause.startswith(asked) and clause[len(asked)] == " "


def test_without_a_home_address_a_page_links_the_document_in_paperless(asks, paperless):
    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    assert {p["link"] for p in homer.answer["pages"]} == {paperless.url_for("/documents/72/details")}


def test_a_question_without_an_answer_names_the_document(asks, paperless, model):
    model.answers({"found": False, "answer": "", "citations": []})

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION, **LARGE)

    assert homer.answer["why_none"] == homer.told.splitlines()[0]
    assert "Duff Insurance policy" in homer.answer["why_none"]
    assert homer.answer["answer"] is None and len(homer.answer["pages"]) == 5


def test_a_model_that_fails_leaves_the_pages(asks, paperless, model):
    model.refuses(500)

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION, **LARGE)

    assert (homer.exit, homer.answer["why_none"]) == (0, "I cannot answer now.")
    assert len(homer.answer["pages"]) == 5


def test_a_question_in_other_words_still_reaches_the_model(asks, paperless, model):
    """Given no page has the question's words. Then the model searches with its own."""
    model.answers({"found": True, "answer": "Three months.", "citations": [{"page": 6, "quote": CLAUSE}]})

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, "Kündigungsfrist?", **LARGE)

    assert homer.answer["answer"] == "Three months."
    assert [p["page"] for p in homer.answer["pages"]] == [6]


def test_a_second_question_is_refused_at_once(asks, paperless, model, memory):
    """Given another process of the bot runner reads a document. Then the second
    question asks neither Paperless nor the model, and below the gate nobody waits."""
    with (memory.root / "bot-runner" / "home" / "document-question.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        second = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION, **LARGE)
        assert paperless.log == []
        below_the_gate = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    assert second.answer == {"error": "I am reading another document. Ask again in a minute."}
    assert len(below_the_gate.answer["pages"]) == 5


def test_below_the_gate_no_model_is_asked(asks, paperless, model):
    asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    assert model.requests == []


def test_a_document_without_text_asks_no_model(asks, httpserver, model):
    httpserver.expect_request(DOWNLOAD).respond_with_data(pdf_of([]))

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION, **LARGE)

    assert homer.answer["why_none"] == "This document has no text."
    assert model.requests == []


def test_the_agents_line_names_the_audience_before_ask(asks, paperless):
    """Given the host API puts the audience right after `memory source`.
    Then the command still finds its verb and prints what the answer holds."""
    homer = asks(*IN_THE_FAMILY_ROOM, "ask", POLICY, *QUESTION.split())

    for said in (NEEDS_32_GB, "Duff Insurance policy", "7 pages", "page 6",
                 paperless.url_for("/documents/72/details")):
        assert said in homer.told


@pytest.mark.parametrize("audience", [IN_THE_FAMILY_ROOM, ("--audience", "")])
def test_a_card_the_room_may_not_see_is_no_such_card(asks, paperless, memory, audience, capsys):
    """Given Marge's own card, and a room with others in it or nobody named.
    Then the answer is the one `memory card` gives, and Paperless is not asked."""
    homer = asks("ask", *audience, MARGES_LETTER, QUESTION)
    with pytest.raises(SystemExit):
        memory.stack.run_cli_command("memory", "card", [*audience, MARGES_LETTER])

    assert homer.exit == 1
    assert MARGES_LETTER in homer.told
    assert homer.told == capsys.readouterr().out
    assert paperless.log == []


@pytest.mark.parametrize("card, audience", [(BY_HAND, IN_THE_FAMILY_ROOM),
                                            (WRONG_NUMBER, IN_THE_FAMILY_ROOM),
                                            (MARGES_LETTER, ("--audience", "marge"))])
def test_a_card_the_archivist_did_not_file_opens_no_document(asks, paperless, card, audience):
    """Given a card that a person wrote and that names document 72. Then it has no document.
    Paperless is not asked, because anyone can write a number."""
    homer = asks("ask", *audience, card, QUESTION)

    assert homer.exit == 1
    assert homer.answer["error"] == "This card has no document."
    assert paperless.log == []


def test_a_document_card_written_with_memory_write_opens_no_document(asks, paperless, memory):
    """Given Bart writes a card like the archivist's, in its folder and with its file name.
    Then it opens nothing, also when it takes the place of a card that was removed."""
    memory.edited_in_forgejo({}, removed=(POLICY_PATH,), subject="tidy up")
    for path, card_id, number in (("family/documents/2026/10/x-p99.md", "document-1a2b3c4d5e", 99),
                                  (POLICY_PATH, "document-6f7e8d9c0b", 72)):
        bart = memory.person("bart")
        page = memory.root / "page.md"
        page.write_text(_document(card_id, "Salary", number), encoding="utf-8")
        bart.runs("memory", "write", [path, "--by", "bart", "--from", str(page)])
        assert bart.answer["committed"], bart.told

        asked = asks("--audience", "bart", "ask", path, "salary")

        assert asked.answer == {"error": "This card has no document."}
    assert paperless.log == []


def test_a_filed_card_with_its_number_changed_opens_no_document(asks, paperless, memory):
    """Given a person changes the number in the archivist's card. Then it opens
    neither document, because the archivist filed the card from another one."""
    memory.edited_in_forgejo({POLICY_PATH: _document(POLICY, "Duff Insurance policy", 99)})

    assert asks("ask", POLICY, QUESTION).answer == {"error": "This card has no document."}
    assert paperless.log == []


def test_a_filed_card_that_a_person_edited_still_opens_its_document(asks, paperless, memory):
    memory.edited_in_forgejo({POLICY_PATH: _document(POLICY, "The car policy", 72)})

    assert asks("ask", POLICY, QUESTION).answer["title"] == "The car policy"


@pytest.mark.parametrize("status, said", [(500, "I cannot reach the document archive."),
                                          (404, "The document archive no longer has this document.")])
def test_an_archive_that_fails_is_an_error(asks, httpserver, status, said):
    httpserver.expect_request(DOWNLOAD).respond_with_data("<html>", status=status)

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    assert (homer.exit, homer.answer) == (1, {"error": said})


def test_an_archive_that_is_down_is_an_error(tmp_path):
    with running_memory(tmp_path, SEED) as memory:
        _files_the_policy(memory)
        homer = memory.person("homer")
        homer.runs("memory", "source", ["ask", POLICY, QUESTION])

    assert homer.answer == {"error": "I cannot reach the document archive."}


@pytest.mark.parametrize("core, why_none", [('profile = "small"\n', NEEDS_32_GB),
                                            ('profile = "large"\n', "I cannot answer now.")])
def test_a_stack_without_an_ai_server_shows_the_pages(tmp_path, paperless, core, why_none):
    with running_memory(tmp_path, SEED, model="", paperless=paperless.url_for("").rstrip("/")) as memory:
        _files_the_policy(memory)
        answer = memory.stack_with(core).run_cli_command("memory", "source", ["ask", POLICY, QUESTION])

    assert answer["pages"][0]["page"] == 6
    assert answer["why_none"] == why_none


def test_a_file_that_is_no_pdf_is_an_error(asks, httpserver):
    """Given Paperless keeps the original because it made no PDF of it, then the
    command says so and shows no traceback."""
    httpserver.expect_request(DOWNLOAD).respond_with_data("Dear Homer", content_type="text/plain")

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    assert (homer.exit, homer.answer) == (1, {"error": "This document is not a PDF that I can read."})


@pytest.mark.parametrize("pages, question, said", [
    ([[]], QUESTION, "This document has no text."),
    (PAGES, "what is the", "No page of this document has the words of the question."),
])
def test_a_document_without_a_fitting_page_says_why(asks, httpserver, pages, question, said):
    httpserver.expect_request(DOWNLOAD).respond_with_data(pdf_of(*pages))

    homer = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, question)

    assert homer.exit == 0
    assert (homer.answer["pages"], homer.answer["why_none"]) == ([], said)


@pytest.mark.parametrize("profile, default, gated", [
    ("small", "a-large-model", True), ("medium", "a-large-model", True), ("large", "a-large-model", False),
    ("large", "mlx-community/Qwen3.5-9B-MLX-4bit", True)])
def test_the_gate_reads_the_profile_and_the_model(asks, paperless, model, profile, default, gated):
    """Given `[core] profile`, whatever memory this Mac has.
    Then only a large profile with a large model asks the model."""
    homer = asks("ask", POLICY, QUESTION, profile=profile, core=f'\n[ai]\ndefault = "{default}"\n')

    assert (model.requests == []) is gated
    assert len(homer.answer["pages"]) == 5


def test_a_removed_card_is_gone_for_those_who_could_read_it(asks, paperless, memory):
    memory.edited_in_forgejo({}, removed=(POLICY_PATH, *SEED), subject="tidy up")

    family = asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)
    private = asks("ask", *IN_THE_FAMILY_ROOM, MARGES_LETTER, QUESTION)

    assert family.exit == private.exit == 1
    assert "tidy up" in family.told and "tidy up" not in private.told
    assert paperless.log == []


@pytest.mark.parametrize("args", [(), ("ask",), ("ask", POLICY), ("show", POLICY, QUESTION)])
def test_an_incomplete_line_is_a_usage_error(asks, args):
    assert asks(*args).exit == 2


def test_nothing_is_stored(asks, paperless, memory):
    before = memory.forgejo.head()

    asks("ask", *IN_THE_FAMILY_ROOM, POLICY, QUESTION)

    assert memory.forgejo.head() == before
    assert {r.method for r, _ in paperless.log} == {"GET"}
