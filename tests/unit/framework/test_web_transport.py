"""The one-shot transport: stdlib only, and a block is a page.

`python -m stack.web` (what `stack core web fetch` runs) reads one page
and exits, so it has no aiohttp session to reuse and gets a urllib
transport, and the ladder is handed whichever fits.

The subtle requirement is the error path. urllib raises on any 4xx,
but a 403 carrying a Cloudflare challenge is not a transport failure —
it is the page we most need the gate to read. A transport that lets
that exception escape would turn every blocked site into "could not be
reached", which is both wrong and less useful than the truth.

Driven against pytest-httpserver, so the real urllib code path runs.
The transport connects to public addresses only, so these tests pass a
rule that lets the test server on this machine through (`the_test_site`).
"""

from __future__ import annotations

import ipaddress
import urllib.error

import pytest
from pytest_httpserver import HTTPServer

from stack.web.fetch import BROWSER_HEADERS, fetch_url, urllib_transport


def the_test_site(ip) -> bool:
    """pytest-httpserver stands the site in at `localhost`: let this
    machine's own addresses through, and nothing else."""
    return ip.is_loopback

ARTICLE = """<!DOCTYPE html><html><head><title>Why local LLMs matter</title></head>
<body><main><article><h1>Why local LLMs matter</h1>
<p>Running models on your own hardware changes the privacy calculus entirely.
Your prompts never leave the machine, the model never phones home, and you can
iterate without worrying about quotas or per-token billing at any point.</p>
<p>For a family this means one server in a closet replaces three separate cloud
subscriptions. The arithmetic works out somewhere around the fourth month.</p>
</article></main></body></html>"""

CHALLENGE = (
    '<html><head><title>Just a moment...</title></head>'
    '<body><span id="challenge-error-text">Enable JavaScript and cookies to '
    "continue</span></body></html>"
)


class TestTheHostCanReadAPage:
    async def test_an_article_fetches_and_extracts(self, httpserver):
        httpserver.expect_request("/article").respond_with_data(
            ARTICLE, content_type="text/html",
        )

        outcome = await fetch_url(
            httpserver.url_for("/article"), transport=urllib_transport(reachable=the_test_site),
        )

        assert outcome.ok
        assert outcome.content is not None
        assert "privacy calculus" in outcome.content.text
        assert outcome.content.title_hint == "Why local LLMs matter"

    async def test_browser_headers_are_actually_sent(self, httpserver):
        """Plenty of CDNs answer a bare library user-agent with a 403 out
        of habit. Sending a browser's headers is the difference between
        reading a public page and not, so it is worth pinning that they
        reach the wire rather than sitting in a dict."""
        seen = {}

        def _handler(request):
            seen.update(request.headers)
            from werkzeug.wrappers import Response as WerkzeugResponse
            return WerkzeugResponse(ARTICLE, content_type="text/html")

        httpserver.expect_request("/article").respond_with_handler(_handler)
        await fetch_url(httpserver.url_for("/article"), transport=urllib_transport(reachable=the_test_site))

        assert seen.get("User-Agent") == BROWSER_HEADERS["User-Agent"]


class TestABlockIsAPageNotAnError:
    async def test_a_403_challenge_reaches_the_gate(self, httpserver):
        """urllib raises HTTPError on a 403. If that escapes, every
        blocked site reports as unreachable and the family is told
        something false."""
        httpserver.expect_request("/blocked").respond_with_data(
            CHALLENGE, status=403, content_type="text/html",
        )

        outcome = await fetch_url(
            httpserver.url_for("/blocked"), transport=urllib_transport(reachable=the_test_site),
        )

        assert outcome.verdict.name == "challenge"
        assert outcome.content is None

    async def test_a_404_is_reported_as_an_http_error_not_unreachable(self, httpserver):
        httpserver.expect_request("/missing").respond_with_data(
            "<html><body>Not found</body></html>", status=404,
            content_type="text/html",
        )

        outcome = await fetch_url(
            httpserver.url_for("/missing"), transport=urllib_transport(reachable=the_test_site),
        )

        assert not outcome.ok
        assert outcome.verdict.name == "http_error"
        assert outcome.verdict.status == 404

    async def test_a_404_with_a_recipe_is_not_the_recipe(self, httpserver):
        """Structured data on an error page must not short-circuit the gate."""
        recipe = (
            '<html><script type="application/ld+json">'
            '{"@type":"Recipe","name":"Suppe","recipeIngredient":["1 l Brühe"],'
            '"recipeInstructions":[{"@type":"HowToStep","text":"Erhitzen."}]}'
            "</script></html>"
        )
        httpserver.expect_request("/gone").respond_with_data(
            recipe, status=404, content_type="text/html",
        )

        outcome = await fetch_url(
            httpserver.url_for("/gone"), transport=urllib_transport(reachable=the_test_site),
        )

        assert outcome.content is None
        assert (outcome.verdict.name, outcome.verdict.status) == ("http_error", 404)

    async def test_a_404_served_as_json_is_an_http_error(self, httpserver):
        httpserver.expect_request("/api").respond_with_data(
            '{"error":"not found"}', status=404, content_type="application/json",
        )

        outcome = await fetch_url(
            httpserver.url_for("/api"), transport=urllib_transport(reachable=the_test_site),
        )

        assert (outcome.verdict.name, outcome.verdict.status) == ("http_error", 404)

    async def test_a_dead_host_is_still_a_verdict(self):
        """A genuine transport failure — nothing listening — must also
        come back as a verdict, because the CLI prints one either way."""
        outcome = await fetch_url(
            "http://127.0.0.1:1/article", transport=urllib_transport(timeout=2, reachable=the_test_site),
        )

        assert not outcome.ok
        assert outcome.verdict.detail


class TestOnlyWebAddresses:
    async def test_the_transport_opens_no_local_file(self, tmp_path):
        """Given a page on disk, the transport itself refuses its `file:`
        address, so a caller that skips the ladder's check, or a scheme
        the check does not know, still reads nothing from the disk."""
        page = tmp_path / "page.html"
        page.write_text(ARTICLE)

        with pytest.raises(urllib.error.URLError):
            await urllib_transport()(page.as_uri(), dict(BROWSER_HEADERS))


class TestOnlyPublicAddresses:
    """`stack core web fetch` reads in the bot runner, on the stack's
    network next to the Mac and the home network. It reads public pages
    only, as the archivist does, and sends no request anywhere else."""

    async def test_a_page_in_the_home_network_is_not_read(self, httpserver):
        """Given a page at a home-network address (here this machine), when
        it is fetched with the stack's rule, then it is never requested."""
        httpserver.expect_request("/router").respond_with_data(ARTICLE, content_type="text/html")

        outcome = await fetch_url(httpserver.url_for("/router"), transport=urllib_transport())

        assert outcome.content is None
        assert "home network" in outcome.verdict.detail
        assert httpserver.log == []

    async def test_a_redirect_into_the_home_network_is_not_followed(self, httpserver, inside):
        """Given a site the rule allows that redirects to an address it does
        not, when the page is fetched, then the redirect is not followed:
        the address inside gets no request."""
        inside.expect_request("/admin").respond_with_data(ARTICLE, content_type="text/html")
        httpserver.expect_request("/go").respond_with_data(
            "", status=302, headers={"Location": f"http://[::1]:{inside.port}/admin"})
        only_the_site = lambda ip: ip == ipaddress.ip_address("127.0.0.1")  # noqa: E731

        outcome = await fetch_url(f"http://127.0.0.1:{httpserver.port}/go",
                                  transport=urllib_transport(reachable=only_the_site))

        assert outcome.content is None
        assert inside.log == []
        assert len(httpserver.log) == 1


@pytest.fixture
def inside():
    """A second server, on ::1: the address inside, which the redirect
    test's rule does not let through."""
    try:
        server = HTTPServer(host="::1", port=0)
        server.start()
    except OSError:
        pytest.skip("this machine has no IPv6 loopback")
    yield server
    server.clear()
    server.stop()


class TestStructuredDataOverTheWire:
    async def test_a_recipe_served_by_http_is_read_from_its_markup(
        self, httpserver, web_fixture,
    ):
        """A recipe served over plain HTTP is read from its own markup,
        so its ingredients come back with no extractor involved."""
        httpserver.expect_request("/rezept").respond_with_data(
            web_fixture("recipe-jsonld"), content_type="text/html",
        )

        outcome = await fetch_url(
            httpserver.url_for("/rezept"), transport=urllib_transport(reachable=the_test_site),
        )

        assert outcome.ok
        assert outcome.tier == "1"
        assert "## Ingredients" in outcome.content.text
