"""Reading a shared link keeps a bounded amount of what the site sends.

A link in a room can lead to anything: a film, a scan of a book, a page
that inflates to gigabytes. Both transports refuse what is not HTML by
its headers and keep at most `MAX_HTML_BYTES` of a page.

Driven against pytest-httpserver. To show that a body stays unread, an
answer promises more bytes than it sends. A reader that waits for the
body fails on it, and the link is reported as unreachable.
"""

from __future__ import annotations

import gzip

import pytest
from werkzeug.wrappers import Response as Answer

from stack.web.fetch import (
    BROWSER_HEADERS,
    MAX_HTML_BYTES,
    aiohttp_transport,
    fetch_url,
    urllib_transport,
)

ARTICLE = (
    "<!DOCTYPE html><html><head><title>Zelten für Anfänger</title></head><body><article>"
    "<h1>Zelten für Anfänger</h1>"
    "<p>Ein Zelt für vier Personen braucht einen ebenen Platz, trockenen Boden und genug "
    "Abstand zum Wasser, damit die Nacht auch bei Regen ruhig bleibt.</p>"
    "<p>Am ersten Abend zählt vor allem das Licht: Wer früh ankommt, baut in Ruhe auf, "
    "kocht noch bei Tageslicht und findet die Heringe wieder.</p>"
    "<p>Für Kinder lohnt sich eine zweite Decke, denn der Boden kühlt nachts stark aus.</p>"
    "</article></body></html>"
)


def the_test_site(ip) -> bool:
    """Let the test server on this machine through, and nothing else."""
    return ip.is_loopback


@pytest.fixture(params=[aiohttp_transport, urllib_transport], ids=["aiohttp", "urllib"])
def transport(request):
    return request.param(timeout=10, reachable=the_test_site)


def cut_short(body: bytes, **kwargs) -> Answer:
    """An answer that promises 1000 bytes more than it sends."""
    answer = Answer(body, **kwargs)
    answer.headers["Content-Length"] = str(len(body) + 1000)
    return answer


def long_page(size: int) -> bytes:
    return ARTICLE.encode() + b"<!--" + b"x" * size + b"-->"


# ── What is not HTML ──────────────────────────────────────────────────

async def test_a_pdf_is_refused_without_reading_its_body(httpserver, transport):
    """Given a PDF, then the answer names its type and holds no body."""
    httpserver.expect_request("/scan").respond_with_response(
        cut_short(b"%PDF-1.7", content_type="application/pdf"))

    response = await transport(httpserver.url_for("/scan"), dict(BROWSER_HEADERS))

    assert (response.status, response.content_type, response.html) == (200, "application/pdf", "")


async def test_an_error_that_is_not_html_keeps_its_status(httpserver, transport):
    """Given a 404 with a JSON body, then the body stays unread and the
    verdict is still the 404."""
    httpserver.expect_request("/api").respond_with_response(
        cut_short(b'{"error":', status=404, content_type="application/json"))

    outcome = await fetch_url(httpserver.url_for("/api"), transport=transport)

    assert (outcome.verdict.name, outcome.verdict.status) == ("http_error", 404)


async def test_a_redirects_body_is_not_read(httpserver, transport):
    """Given a redirect that carries a body, then it is followed without
    reading that body."""
    httpserver.expect_request("/old").respond_with_response(
        cut_short(b"moved", status=302, headers={"Location": "/new"}, content_type="text/html"))
    httpserver.expect_request("/new").respond_with_data(ARTICLE, content_type="text/html")

    outcome = await fetch_url(httpserver.url_for("/old"), transport=transport)

    assert outcome.ok
    assert outcome.url == httpserver.url_for("/new")


# ── Pages past the limit ──────────────────────────────────────────────

@pytest.mark.parametrize("status", [200, 403])
async def test_a_long_page_is_cut_at_the_limit(httpserver, transport, status):
    """Given a page longer than the limit, then its first part is kept.
    The page is sent without a length. An error page is cut the same way."""
    page = long_page(MAX_HTML_BYTES)
    pieces = [page[at:at + 1_000_000] for at in range(0, len(page), 1_000_000)]
    httpserver.expect_request("/long").respond_with_handler(
        lambda _: Answer(iter(pieces), status=status, content_type="text/html"))

    response = await transport(httpserver.url_for("/long"), dict(BROWSER_HEADERS))

    assert response.status == status
    assert response.html.startswith(ARTICLE)
    assert len(response.html.encode()) == MAX_HTML_BYTES


async def test_a_long_page_is_still_filed(httpserver, transport):
    """Given an article at the top of a page past the limit, then the
    article is read."""
    httpserver.expect_request("/long").respond_with_data(
        long_page(MAX_HTML_BYTES), content_type="text/html")

    outcome = await fetch_url(httpserver.url_for("/long"), transport=transport)

    assert outcome.ok
    assert "vier Personen" in outcome.content.text


async def test_a_compressed_page_is_cut_by_its_inflated_size(httpserver):
    """Given a small gzip body that inflates to twice the limit, then at
    most the limit is kept. Only aiohttp asks for compressed pages."""
    packed = gzip.compress(long_page(2 * MAX_HTML_BYTES))
    assert len(packed) < 100_000
    httpserver.expect_request("/packed").respond_with_data(
        packed, content_type="text/html", headers={"Content-Encoding": "gzip"})

    response = await aiohttp_transport(reachable=the_test_site)(
        httpserver.url_for("/packed"), dict(BROWSER_HEADERS))

    assert response.html.startswith(ARTICLE)
    assert len(response.html.encode()) == MAX_HTML_BYTES


# ── Normal pages ──────────────────────────────────────────────────────

@pytest.mark.parametrize("content_type", ["text/html", "Text/HTML", "application/xhtml+xml"])
async def test_a_page_without_a_charset_is_utf8(httpserver, transport, content_type):
    """Given a page that names no charset, then it is read as UTF-8. It
    comes in several pieces and arrives whole."""
    page = ARTICLE.encode()
    httpserver.expect_request("/page").respond_with_handler(
        lambda _: Answer(iter([page[:200], page[200:]]), headers={"Content-Type": content_type}))

    response = await transport(httpserver.url_for("/page"), dict(BROWSER_HEADERS))

    assert response.html == ARTICLE


@pytest.mark.parametrize(("declared", "encoding"), [("iso-8859-1", "latin-1"), ("no-such", "utf-8")])
async def test_aiohttp_decodes_the_declared_charset(httpserver, declared, encoding):
    """Given a declared charset, then the page is decoded with it. A
    charset Python does not know is read as UTF-8."""
    httpserver.expect_request("/page").respond_with_data(
        ARTICLE.encode(encoding), content_type=f"text/html; charset={declared}")

    response = await aiohttp_transport(reachable=the_test_site)(
        httpserver.url_for("/page"), dict(BROWSER_HEADERS))

    assert response.html == ARTICLE


async def test_a_page_that_breaks_off_is_unreachable(httpserver, transport):
    """Given a server that closes before the page is complete, then the
    half page is not filed as the page."""
    httpserver.expect_request("/half").respond_with_response(
        cut_short(ARTICLE.encode(), content_type="text/html"))

    outcome = await fetch_url(httpserver.url_for("/half"), transport=transport)

    assert not outcome.ok
    assert outcome.verdict.name == "empty"


async def test_a_redirect_loop_ends_without_a_page(httpserver, transport):
    """Given a page that redirects to itself, then the read ends with a
    verdict."""
    httpserver.expect_request("/loop").respond_with_data(
        "moved", status=302, headers={"Location": "/loop"}, content_type="text/html")

    outcome = await fetch_url(httpserver.url_for("/loop"), transport=transport)

    assert not outcome.ok
    assert outcome.verdict.name == "empty"
