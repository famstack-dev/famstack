"""An old bookmark of the family wiki opens the memory pages.

The wiki had an address of its own: port 42070 in port mode, and
`wiki.<domain>` in domain mode. famstack has no wiki any more. In port mode
core answers there with a redirect to the home address. In domain mode the
proxy redirects. The home address checks the device, because the redirect
itself shows nothing of the family.

Driven through the tools server's FastAPI app as browsers open it. The
Simpsons' stack is behind the shared stand-in of the host API, and their
memory is served by its test instance. The proxy's part is the snippet Caddy
reads.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
import yaml

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .conftest import tools_server
from .dsl import Browser
from .setup_stand_in import on_this_mac, stack_in_state

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")

REPO = Path(__file__).resolve().parents[3]
HOME = "simpson.local:42000"
OLD_WIKI = "simpson.local:42070"

devices = tools_server("devices")
access = tools_server("access")


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("old-wiki-address"), VAULT) as running:
        yield running


@pytest.fixture
def the_stack(tmp_path, monkeypatch, httpserver, memory):
    """The Simpsons' stack, with the Mac's `.local` name as its home address."""
    monkeypatch.setenv("LINK_BASE_URL", f"http://{HOME}/go")
    devices.CODES.forget()
    stack_in_state(tmp_path, monkeypatch, httpserver)("chat")
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    yield
    devices.CODES.forget()


def browser(host: str, listener: int) -> Browser:
    """A browser that opens `host`, not paired yet."""
    import server
    return Browser(server.app, listener=listener, host=host, by_name=True, paired=False)


def homers_phone() -> Browser:
    """A phone that opened the QR code of "Add a phone" on Homer."""
    page = on_this_mac().opens("/setup/add-a-phone?person=homer")
    found = re.search(r'aria-label="QR code: http://' + re.escape(HOME) + r'([^"]+)"', page.body)
    assert found, page
    phone = browser(HOME, access.PUBLIC_PORT)
    assert phone.opens(found[1].replace("&amp;", "&")).status == 200
    return phone


@pytest.mark.parametrize("bookmark", [
    "/", "/family/camping/about", "/homer/about?from=chat", "/static/contentIndex.json",
    "/dashboard", "/memory",
])
def test_a_paired_phone_lands_on_the_memory_pages(the_stack, bookmark):
    """Given Homer's paired phone with a bookmark of the wiki. When it opens
    the bookmark, then it is sent to `/memory` on the home address. The
    redirect is for now only (302), and that page opens. The paths that core
    has itself go there too, because the old address shows nothing."""
    phone = homers_phone()
    old = browser(OLD_WIKI, access.WIKI_PORT)
    old.client.cookies = phone.client.cookies
    sent = old.opens(bookmark)
    assert (sent.status, sent.location) == (302, f"http://{HOME}/memory")
    assert phone.opens("/memory").status == 200


def test_an_unknown_browser_is_checked_by_the_home_address(the_stack):
    """Given a browser that is not paired. When it opens an old wiki page, then
    it gets the same redirect. The home address does not let it in."""
    sent = browser(OLD_WIKI, access.WIKI_PORT).opens("/homer/about")
    assert (sent.status, sent.location) == (302, f"http://{HOME}/memory")
    assert browser(HOME, access.PUBLIC_PORT).opens("/memory").status == 401


def test_the_old_address_never_redirects_to_itself(the_stack, monkeypatch):
    """Given core without a home address yet. When a browser opens the old
    address, then it gets an error and no redirect. A redirect to a bare
    `/memory` would lead back to the old address without an end."""
    monkeypatch.setenv("LINK_BASE_URL", "")
    page = browser(OLD_WIKI, access.WIKI_PORT).opens("/homer/about")
    assert page.status == 503 and not page.location


def test_core_keeps_the_old_port_and_no_container_serves_a_wiki():
    """Given the compose files. Then core publishes port 42070, the port of
    the memory's own link. Memory runs its curator only."""
    core = yaml.safe_load((REPO / "stacklets/core/docker-compose.yml").read_text())
    published = core["services"]["stack-core-tools"]["ports"]
    assert any(p.endswith(f":42070:{access.WIKI_PORT}") for p in published)
    manifest = tomllib.loads((REPO / "stacklets/memory/stacklet.toml").read_text())
    assert manifest["port"] == 42070
    memory = yaml.safe_load((REPO / "stacklets/memory/docker-compose.yml").read_text())
    assert list(memory["services"]) == ["stack-memory-curator"]


def test_the_proxy_sends_both_old_names_to_the_memory_pages():
    """Given domain mode, then Caddy redirects every path of `wiki.<domain>`
    and `memory.<domain>` to `/memory` on the family's domain. It sends
    nothing on to a container."""
    lines = [line.split("#", 1)[0].strip()
             for line in (REPO / "stacklets/memory/caddy.snippet").read_text().splitlines()]
    names = next(line for line in lines if line.endswith("{") and "wiki." in line)
    assert {n.strip(" ,") for n in names.removesuffix(" {").split(",")} == {
        "wiki.{$STACK_DOMAIN}", "memory.{$STACK_DOMAIN}"}
    assert [line for line in lines if line.startswith(("redir", "reverse_proxy"))] == [
        "redir {scheme}://{$STACK_DOMAIN}/memory"]
