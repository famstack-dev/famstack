"""`stack memory source ask <id> "<question>"`: the pages of a filed document that fit a question.

The command reads a document only for a card that the people in the room may
see. The archivist must have filed that card from that document. The tests run it
as `./stack` does, against memory's test instance. Paperless is a stand-in on
localhost, which records each request: a refusal must come before the first.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from stack.memory import put

from tests.fabricated_pdf import pdf_of
from tests.memory.unit.instance import running_memory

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
def memory(tmp_path, httpserver):
    with running_memory(tmp_path, SEED, paperless=httpserver.url_for("").rstrip("/")) as running:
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


@pytest.mark.parametrize("status, said", [(500, "The document archive does not answer."),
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

    assert homer.answer == {"error": "The document archive does not answer."}


def test_a_stack_without_an_ai_server_shows_the_pages(tmp_path, paperless):
    with running_memory(tmp_path, SEED, model="", paperless=paperless.url_for("").rstrip("/")) as memory:
        _files_the_policy(memory)
        homer = memory.person("homer")
        homer.runs("memory", "source", ["ask", POLICY, QUESTION])

    assert homer.answer["pages"][0]["page"] == 6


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


@pytest.mark.parametrize("profile, model, gated", [
    ("small", "", True), ("medium", "", True), ("large", "", False),
    ("large", "mlx-community/Qwen3.5-9B-MLX-4bit", True)])
def test_the_gate_reads_the_profile_and_the_model(asks, paperless, profile, model, gated):
    """Given `[core] profile`, whatever memory this Mac has.
    Then only a large profile with a large model gets no reason for a missing answer."""
    ai = f'\n[ai]\ndefault = "{model}"\n' if model else ""
    homer = asks("ask", POLICY, QUESTION, profile=profile, core=ai)

    assert bool(homer.answer["why_none"]) is gated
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
