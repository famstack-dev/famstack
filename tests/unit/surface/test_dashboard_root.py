"""The family's address opens the dashboard, which holds a door to the memory.

A browser that asks for `/` has `text/html` in its `Accept` header. It goes
on to `/dashboard`. Any other caller (the bot runner, curl) still gets the
API discovery. The welcome ends in one door to each running service. The
family memory comes first, in the page's language. The tests drive a phone
on the home address, with the host API stood in at its edge.
"""

from __future__ import annotations

import sys

import pytest

from .conftest import LIB, STACKLETS
from .dsl import Browser

TOOLS = STACKLETS / "core" / "tools-server"
for _path in (LIB, TOOLS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from access import PUBLIC_PORT  # noqa: E402
from stack.live import client  # noqa: E402

FAMILY = {"name": "Simpson", "domain": "", "language": "en", "people": [
    {"id": "homer", "name": "Homer Simpson", "relation": "parent", "words": "he",
     "role": "admin", "email": "homer@home.local"}]}


def stacklet(sid: str, url: str) -> dict:
    return {"id": sid, "enabled": True, "online": True, "url": url, "browser_url": url}


@pytest.fixture
def phone(monkeypatch):
    import server

    def at(stacklets: list[dict], language: str = "en") -> Browser:
        def call(request, timeout):
            if request == {"cmd": "family"}:
                return FAMILY
            if request.get("cmd") == "list":
                return {"stacklets": stacklets}
            return {"error": "not stood in"}
        monkeypatch.setattr(client, "call", call)
        return Browser(server.app, listener=PUBLIC_PORT, host="192.168.1.20:42000", language=language)

    return at


def test_a_browser_at_the_root_goes_on_to_the_dashboard(phone):
    page = phone([]).opens("/", accept="text/html,application/xhtml+xml")

    assert (page.status, page.location) == (302, "/dashboard")


def test_an_unknown_browser_on_the_mac_goes_on_to_the_macs_dashboard(monkeypatch):
    """Given a browser on the Mac that the home address does not know, when
    it opens `localhost:42000`, then it goes on to the Mac's address, which
    asks for the admin key. A phone that names the Mac's LAN address still
    gets "This browser does not know you yet"."""
    import server

    monkeypatch.setattr(client, "call", lambda request, timeout: FAMILY
                        if request == {"cmd": "family"} else {"error": "not stood in"})
    html = "text/html,application/xhtml+xml"
    on_the_mac = Browser(server.app, listener=PUBLIC_PORT, host="localhost:42000", paired=False)
    elsewhere = Browser(server.app, listener=PUBLIC_PORT, host="192.168.1.20:42000", paired=False)

    page = on_the_mac.opens("/", accept=html)
    assert (page.status, page.location) == (302, "http://127.0.0.1:42002/dashboard")
    assert elsewhere.opens("/", accept=html).status == 401


def test_a_caller_without_html_gets_the_api_discovery(phone):
    page = phone([]).opens("/", accept="application/json")

    assert page.status == 200 and "commands" in page.body


def test_the_memory_is_the_first_door(phone):
    page = phone([stacklet("docs", "http://x:42020"), stacklet("photos", "http://x:42010"),
                  stacklet("memory", "http://x:42070"), stacklet("messages", "http://x:42030")]).opens("/dashboard")

    assert [href for _, href in page.links("door")][:1] == ["/memory"]
    assert page.texts("door-title") == ["Family memory", "Photos", "Documents"]
    assert "How it works" not in page.text


def test_a_stacklet_that_is_not_set_up_has_no_door(phone):
    page = phone([stacklet("memory", "http://x:42070")]).opens("/dashboard")

    assert page.texts("door-title") == ["Family memory"]


def test_in_german_the_doors_are_german(phone):
    page = phone([stacklet("memory", "http://x:42070")], "de").opens("/dashboard")

    assert page.texts("door-title") == ["Familiengedächtnis"]
    assert "So funktioniert es" not in page.text
