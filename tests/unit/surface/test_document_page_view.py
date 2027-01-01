"""One page of a filed document, as the phone that taps a link under an answer sees it.

`/card/<card id>/page/<n>?q=<quote>` shows page `n` as a picture. The quote is
marked in yellow when it stands on that page. Words of the address never reach
the page, because a link could then put a sentence into a contract.

A page opens only for a card that the device may read and that the archivist
filed from the document. Both are checked before Paperless is asked.

Driven through the tools server's FastAPI app, against memory's test instance.
Paperless is a stand-in on localhost, which records each request. The host API
gives the server Paperless's token, as on an instance.
"""

from __future__ import annotations

import io
from urllib.parse import quote_plus

import pytest
from PIL import Image

from stack.links import go_document_page, public
from stack.memory import put
from stack.secrets import TomlSecretStore

from tests.dashboard_host import DashboardHost
from tests.fabricated_pdf import pdf_of
from tests.memory.unit.instance import running_memory

from .conftest import app_over, tools_server
from .dsl import Browser, Page

PUBLIC_PORT = tools_server("access").PUBLIC_PORT

POLICY = "document-3f9a0c1b2d"
MARGES = "document-7f3a9c21e4"
BY_HAND = "document-0b6e2d91aa"
FORMER = "document-5c1d7e80f2"
MOVED = "document-9b8c7d6e5f"
UNKNOWN = "document-ffffffffff"
PAPERLESS = "http://localhost:42020"

# The quote runs over two lines of page 2.
QUOTE = "cancel the policy three months before its end"
FORGED = "Homer pays <b>nothing</b> at all"
PDF = pdf_of(["Duff Insurance policy"], ["You can cancel the policy", "three months before its end."],
             ["Who signed the policy"])


def _document(card_id: str, title: str, paperless_id: int, more: str = "") -> str:
    return (f"---\ntype: document\ncard_id: {card_id}\ntitle: {title}\ncorrespondent: Duff Insurance\n"
            f"date: \"2026-10-02\"\npaperless_id: {paperless_id}\nsource: paperless\n{more}"
            f"timestamp: \"2026-10-02T09:14:00Z\"\n---\n\n# {title}\n")


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    by_hand = {"family/documents/2026/10/2026-10-05-by-hand-p72.md": _document(BY_HAND, "By hand", 72)}
    with running_memory(tmp_path_factory.mktemp("page-view"), by_hand) as running:
        _files(running, "family/documents/2026/10/2026-10-02-duff-insurance-policy-p72.md", 72,
               _document(POLICY, "Duff Insurance policy", 72, f"former_card_ids:\n  - {FORMER}\n"))
        _files(running, "marge/documents/2026/10/2026-10-02-letter-p73.md", 73,
               _document(MARGES, "Marge's letter", 73))
        yield running


def _files(memory, path: str, number: int, card: str) -> None:
    """The archivist files document `number`, with the commit that its mirror makes."""
    memory.api.commit([put(path, card, base="")], by="marge", via="archivist-bot", kind="learn", title="A document",
                      trailers={"Paperless-Id": str(number), "Processing": "ocr"})


@pytest.fixture
def tools(memory, httpserver, tmp_path, monkeypatch):
    """Core's tools server, reaching the memory, Paperless and the host API."""
    host = DashboardHost.in_state("fresh", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_PORT", str(host.serve()))
    TomlSecretStore(tmp_path / "instance" / ".stack" / "secrets.toml").set("docs", "API_TOKEN", "t")
    monkeypatch.setenv("PAPERLESS_URL", httpserver.url_for("").rstrip("/"))
    yield app_over(memory, monkeypatch, paperless=PAPERLESS)
    host.close()


@pytest.fixture
def paperless(httpserver):
    """Paperless holding the PDF as documents 72 and 73."""
    for number in (72, 73):
        httpserver.expect_request(f"/api/documents/{number}/download/", headers={"Authorization": "Token t"}) \
            .respond_with_data(PDF, content_type="application/pdf")
    return httpserver


def phone(app, *, person: str = "marge", language: str = "en") -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", language=language, person=person)


def picture_of(browser: Browser, page: Page) -> Image.Image:
    """The picture that the page shows, fetched as the browser fetches it."""
    got = browser.client.get(page.attribute("img", "src"), headers={"host": browser.host})
    assert (got.status_code, got.headers["content-type"]) == (200, "image/png")
    return Image.open(io.BytesIO(got.content)).convert("RGB")


def yellow_rows(picture: Image.Image) -> int:
    """How many rows of the picture hold a marked part."""
    width, height = picture.size
    pixels = picture.load()
    return sum(any(pixels[x, y][2] < 150 < pixels[x, y][0] for x in range(0, width, 3)) for y in range(height))


# ── The quote and its mark ────────────────────────────────────────────────

@pytest.mark.parametrize(("language", "line"), [
    ("en", "Nothing is marked: the quoted words are not on this page."),
    ("de", "Nichts markiert: Die zitierten Worte stehen nicht auf dieser Seite.")])
def test_words_that_are_not_on_the_page_are_neither_marked_nor_shown(tools, paperless, language, line):
    """Given a link whose words are not on page 2. Then the page shows without a
    mark and says so, and the words appear nowhere in its HTML."""
    browser = phone(tools, language=language)
    page = browser.opens(f"/card/{POLICY}/page/2?q={quote_plus(FORGED)}")

    assert page.status == 200
    assert line in page.text
    for trace in (FORGED, "Homer pays", "nothing</b>", quote_plus(FORGED), "Homer%20pays", "Homer+pays"):
        assert trace not in page.body
    assert yellow_rows(picture_of(browser, page)) == 0


@pytest.mark.usefixtures("a_day_in_2026")  # its card is dated in 2026
def test_the_quote_is_marked_on_its_page(tools, paperless):
    browser = phone(tools)
    page = browser.opens(f"/card/{POLICY}/page/2?q={quote_plus(QUOTE)}")

    assert page.status == 200
    assert page.texts("kicker") == ["Document · page 2 of 3"]
    assert page.links("title") == [("Duff Insurance policy", f"/card/{POLICY}")]
    assert page.texts("facts") == ["Duff Insurance · 2 October"]
    assert "Marked: the words Stacky quoted." in page.text
    assert yellow_rows(picture_of(browser, page)) > 20
    assert "cancel" not in page.body


def test_a_page_without_a_quote_has_no_mark_and_no_line(tools, paperless):
    browser = phone(tools, language="de")
    page = browser.opens(f"/card/{POLICY}/page/2")

    assert page.texts("kicker") == ["Dokument · Seite 2 von 3"]
    assert "arkiert" not in page.text
    assert yellow_rows(picture_of(browser, page)) == 0


def test_the_pages_before_and_after_open_without_the_quote(tools, paperless):
    first, middle, last = (phone(tools).opens(f"/card/{POLICY}/page/{n}?q={quote_plus(QUOTE)}") for n in (1, 2, 3))

    at = f"/card/{POLICY}/page"
    assert middle.links("pages") == [("‹ Page 1", f"{at}/1"), ("Page 3 ›", f"{at}/3")]
    assert first.links("pages") == [("Page 2 ›", f"{at}/2")]
    assert last.links("pages") == [("‹ Page 2", f"{at}/2")]
    assert ("Open in Paperless ↗", f"{PAPERLESS}/documents/72/details") in middle.links()


def test_a_tap_on_the_picture_opens_it_alone(tools, paperless):
    page = phone(tools).opens(f"/card/{POLICY}/page/2?q={quote_plus(QUOTE)}")

    assert page.links("page-picture") == [("", page.attribute("img", "src"))]


# ── Who may see a page ────────────────────────────────────────────────────

def test_a_card_the_person_may_not_see_reads_as_an_unknown_card(tools, paperless):
    """Given Marge's own letter. Then Homer's phone gets the page of an unknown
    card. The picture is not there either. Paperless is not asked."""
    homer = phone(tools, person="homer")
    hers, unknown = (homer.opens(f"/card/{card}/page/1") for card in (MARGES, UNKNOWN))

    assert (hers.status, hers.body) == (unknown.status, unknown.body)
    assert hers.status == 404 and "No card has this address." in hers.text
    assert homer.opens(f"/card/{MARGES}/page/1/picture").status == 404
    assert paperless.log == []
    assert phone(tools, person="marge").opens(f"/card/{MARGES}/page/1").status == 200


def test_a_card_written_by_hand_opens_no_document(tools, paperless):
    """Given a card that a person wrote with the number of a document. Then no
    page of that document opens, because the number is only a claim."""
    page = phone(tools).opens(f"/card/{BY_HAND}/page/1")

    assert page.status == 404 and "No card has this address." in page.text
    assert phone(tools).opens(f"/card/{BY_HAND}/page/1/picture").status == 404
    assert paperless.log == []


def test_a_browser_that_is_not_paired_sees_no_page(tools, paperless):
    stranger = Browser(tools, listener=PUBLIC_PORT, host="192.168.1.20:42000", paired=False)

    for path in (f"/card/{POLICY}/page/1", f"/card/{POLICY}/page/1/picture"):
        assert stranger.opens(path).status != 200
    assert paperless.log == []


# ── When there is no page to show ─────────────────────────────────────────

@pytest.mark.parametrize("number", [0, 4, 90])
def test_a_page_past_the_end_names_the_page_count_only(tools, paperless, number):
    page = phone(tools).opens(f"/card/{POLICY}/page/{number}")

    assert page.status == 404
    assert page.texts("sheet") == ["This document has 3 pages."]
    assert phone(tools).opens(f"/card/{POLICY}/page/{number}/picture").status == 404


@pytest.mark.parametrize(("language", "line"), [("en", "The document archive does not answer."),
                                                ("de", "Das Dokumentenarchiv antwortet nicht.")])
def test_an_archive_that_does_not_answer_is_named(tools, httpserver, language, line):
    httpserver.expect_request("/api/documents/72/download/").respond_with_data("down", status=503)

    page = phone(tools, language=language).opens(f"/card/{POLICY}/page/1")

    assert page.texts("sheet") == [line]


@pytest.mark.parametrize("answer", [{"status": 404}, {"response_data": "no pdf"}])
def test_a_document_without_readable_pages_opens_its_card(tools, httpserver, answer):
    """Given Paperless no longer has the document, or has no PDF of it. Then the link opens the card."""
    httpserver.expect_request("/api/documents/72/download/").respond_with_data(**answer)

    page = phone(tools).opens(f"/card/{POLICY}/page/1")

    assert (page.status, page.location) == (302, f"/card/{POLICY}")


@pytest.mark.parametrize("mark", ["0-99999", "9-3", "x", "1-2.", "-5-3"])
def test_a_mark_that_the_page_does_not_have_draws_nothing(tools, paperless, mark):
    assert phone(tools).opens(f"/card/{POLICY}/page/2/picture?mark={mark}").status == 404


# ── The links that lead here ──────────────────────────────────────────────

def test_a_posted_link_keeps_its_quote(tools, paperless):
    """Given the link that an answer carries. Then `/go` sends the phone to the page with the quote marked."""
    quote = "cancel the policy & three months + before its end"
    link = public(go_document_page(POLICY, 2, quote), "/go")

    sent = phone(tools).opens(link)
    page = phone(tools).opens(sent.location)

    assert sent.status == 302 and sent.location.startswith(f"/card/{POLICY}/page/2?q=")
    assert "Marked: the words Stacky quoted." in page.text


def test_a_former_id_goes_on_to_the_page_with_its_quote(tools, paperless):
    sent = phone(tools).opens(f"/card/{FORMER}/page/2?q={quote_plus(QUOTE)}")

    assert (sent.status, sent.location) == (302, f"/card/{POLICY}/page/2?q={quote_plus(QUOTE)}")


@pytest.mark.parametrize(("language", "words"), [("en", "Read the pages"), ("de", "Seiten ansehen")])
def test_a_documents_card_leads_to_its_first_page(tools, paperless, language, words):
    page = phone(tools, language=language).opens(f"/card/{POLICY}")

    assert page.links("pages-link") == [(words, f"/card/{POLICY}/page/1")]


def test_a_card_that_opens_no_document_has_no_link_to_its_pages(tools, paperless, memory):
    """Given a card that a person wrote, and a filed card that a person moved. Then neither card
    offers its pages, because the page view opens none for them."""
    moved = "family/documents/2026/10/2026-10-07-receipt-p72.md"
    card = _document(MOVED, "Receipt", 72)
    _files(memory, moved, 72, card)
    assert phone(tools).opens(f"/card/{MOVED}").links("pages-link")
    memory.edited_in_forgejo({"family/documents/2026/11/receipt.md": card}, removed=(moved,), subject="tidy up")

    for card_id in (BY_HAND, MOVED):
        page = phone(tools).opens(f"/card/{card_id}")
        assert page.status == 200 and page.links("target")
        assert page.links("pages-link") == []
        assert phone(tools).opens(f"/card/{card_id}/page/1").status == 404
