"""The card door: a paired device edits its person's cards from a page.

`PATCH /card/<card id>` and `POST /card/<card id>/items` are the only writes
a browser makes to the memory. The tools server decides who the editor is
from the paired device. It reads the card as that device. Only then does it
write with the memory's token. Each test sends a request as a browser does.
Then it looks at what the memory holds: nothing new, or one commit by the
right person.

Driven through the tools server's FastAPI app (the Browser DSL), against
memory's test instance: a real curator over a bare repository.
"""

from __future__ import annotations

import json

import pytest

from tests.memory.unit.instance import fetch, running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .conftest import tools_server
from .dsl import Browser

CARDS_PORT = tools_server("access").CARDS_PORT
PUBLIC_PORT = tools_server("access").PUBLIC_PORT

PICNIC = "note-5a1b2c3d4e"
GRILL = "note-0b6e2d91aa"    # in Homer's own folder
ART = "note-7f3a9c21e4"      # in Marge's own folder
BOOKMARK = "bookmark-5c4d3e2f1a"
CARDS = {**VAULT, "family/notes/2026/10/picnic.md": (
    f"---\ntype: note\ncard_id: {PICNIC}\ntitle: Picnic\ntags:\n  - paint\n---\n\n# Picnic\n\nBlankets.\n")}
TAGS = {"fields": {"tags": ["watercolour"]}}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("card-door"), CARDS) as running:
        yield running


@pytest.fixture
def tools(memory, monkeypatch):
    """Core's tools server, with the memory's address and write token."""
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("CARDS_WRITE_TOKEN", memory.environ["CARDS_WRITE_TOKEN"])
    return tools_server("server").app


def phone(app, person: str) -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person=person)


def this_mac(app) -> Browser:
    return Browser(app, listener=CARDS_PORT, host="127.0.0.1:42002")


def etag_of(memory, card_id: str) -> str:
    return json.load(fetch(f"{memory.curator}/card/{card_id}"))["etag"]


def edits(memory, browser: Browser, ref: str, change: dict, *, site: str | None = "same-origin",
          extra: dict | None = None):
    """What a page's script sends: a JSON patch on the version it read."""
    headers = {"host": browser.host, "origin": f"http://{browser.host}", "if-match": etag_of(memory, ref),
               "content-type": "application/json", **({"sec-fetch-site": site} if site else {}), **(extra or {})}
    return browser.client.request("PATCH", f"/card/{ref}", json=change, headers=headers)


# ── Who may edit ──────────────────────────────────────────────────────────

def test_a_household_device_cannot_edit(tools, memory):
    """The kitchen tablet's edit of a family note is refused.

    Nothing is written.
    """
    before = memory.new_commits()

    r = edits(memory, phone(tools, ""), PICNIC, TAGS)

    assert r.status_code == 403
    assert memory.new_commits() == before


def test_a_household_device_learns_nothing_of_bodies_or_cards(tools, memory):
    """The kitchen tablet sends a bad body for a card that does not exist.

    It is refused as a device that cannot edit, before the body is checked
    and before the card is read.
    """
    tablet = phone(tools, "")
    headers = {"host": tablet.host, "if-match": "x", "content-type": "application/json",
               "sec-fetch-site": "same-origin"}

    r = tablet.client.request("PATCH", "/card/note-0000000000", json={"fields": {"colour": "red"}},
                              headers=headers)

    assert r.status_code == 403


def test_a_phone_edits_a_family_card_as_its_person(tools, memory):
    before = memory.new_commits()

    r = edits(memory, phone(tools, "marge"), PICNIC, TAGS)

    assert r.status_code == 200, r.text
    assert r.headers["etag"]
    assert len(memory.new_commits()) == len(before) + 1
    assert memory.authors()[-1].startswith("marge")


def test_the_person_is_the_devices_not_the_browsers(tools, memory):
    """A browser that names Homer from Marge's phone is still Marge."""
    r = edits(memory, phone(tools, "marge"), PICNIC, {"fields": {"tags": ["paint", "picnic"]}},
              extra={"famstack-actor": "homer"})

    assert r.status_code == 200, r.text
    assert memory.authors()[-1].startswith("marge")


def test_a_phone_editing_another_persons_own_card_finds_no_card(tools, memory):
    """Marge's phone gets the answer for a missing card when it edits Homer's own note.

    Nothing is written.
    """
    before = memory.new_commits()
    phone_of_marge = phone(tools, "marge")

    foreign = edits(memory, phone_of_marge, GRILL, TAGS)
    missing = phone_of_marge.client.request("PATCH", "/card/note-ffffffffff", json=TAGS, headers={
        "host": phone_of_marge.host, "if-match": "x", "sec-fetch-site": "same-origin"})

    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content
    assert memory.new_commits() == before


def test_the_mac_edits_a_family_card_as_the_admin(tools, memory, host):
    r = edits(memory, this_mac(tools), PICNIC, {"fields": {"tags": ["paint", "mac"]}})

    assert r.status_code == 200, r.text
    assert memory.authors()[-1].startswith("homer")


def test_the_mac_cannot_edit_a_card_in_another_persons_own_folder(tools, memory, host):
    before = memory.new_commits()

    r = edits(memory, this_mac(tools), ART, TAGS)

    assert r.status_code == 403
    assert memory.new_commits() == before


# ── What may be sent ──────────────────────────────────────────────────────

@pytest.mark.parametrize("site", ["cross-site", "same-site", "none"])
def test_a_request_from_another_site_is_refused(tools, memory, site):
    before = memory.new_commits()

    r = edits(memory, phone(tools, "marge"), PICNIC, TAGS, site=site)

    assert r.status_code == 403
    assert memory.new_commits() == before


def test_a_page_on_plain_http_edits_by_its_origin(tools, memory):
    """Marge's phone opens the home address over plain HTTP on the home network.

    Her browser sends no `Sec-Fetch-Site` there, because the page is not a
    secure context. It sends the page's `Origin`, which names this server.
    The change is written.
    """
    before = memory.new_commits()

    r = edits(memory, phone(tools, "marge"), PICNIC, TAGS, site=None)

    assert r.status_code == 200, r.text
    assert len(memory.new_commits()) == len(before) + 1


@pytest.mark.parametrize("origin", [None, "http://evil.example:42000", "null"])
def test_a_request_with_neither_header_from_this_server_is_refused(tools, memory, origin):
    """A request without `Sec-Fetch-Site` must name this server as its
    `Origin`. Without one, with `null` or with another site, nothing is
    written."""
    before = memory.new_commits()
    browser = phone(tools, "marge")
    headers = {"host": browser.host, "if-match": etag_of(memory, PICNIC), "content-type": "application/json",
               **({"origin": origin} if origin else {})}

    r = browser.client.request("PATCH", f"/card/{PICNIC}", json=TAGS, headers=headers)

    assert r.status_code == 403
    assert memory.new_commits() == before


@pytest.mark.parametrize("change", [{"fields": {"date": "2026-01-01"}}, {"fields": {"type": "document"}},
                                   {"fields": {"tags": "paint"}}, {"tags": ["x"]}, {"fields": {}}])
def test_only_title_people_and_tags_may_change(tools, memory, change):
    before = memory.new_commits()

    r = edits(memory, phone(tools, "marge"), PICNIC, change)

    assert r.status_code == 422
    assert r.json()["error"]
    assert memory.new_commits() == before


def test_a_bookmark_is_not_edited_here(tools, memory):
    before = memory.new_commits()

    r = edits(memory, phone(tools, "marge"), BOOKMARK, TAGS)

    assert r.status_code == 409
    assert "cannot be edited yet" in r.json()["error"]
    assert memory.new_commits() == before


def test_a_change_names_the_version_it_was_made_on(tools, memory):
    browser = phone(tools, "marge")
    before = memory.new_commits()

    r = browser.client.request("PATCH", f"/card/{PICNIC}", json=TAGS,
                             headers={"host": browser.host, "sec-fetch-site": "same-origin"})

    assert r.status_code == 428
    assert memory.new_commits() == before


def test_a_stale_version_is_refused(tools, memory):
    """Homer changed the card after Marge's page loaded: nothing is written."""
    browser = phone(tools, "marge")
    before = memory.new_commits()

    r = browser.client.request("PATCH", f"/card/{PICNIC}", json=TAGS, headers={
        "host": browser.host, "sec-fetch-site": "same-origin", "if-match": "0" * 40})

    assert r.status_code == 412
    assert memory.new_commits() == before


# ── The list door ─────────────────────────────────────────────────────────

ITEM = {"op": "tick", "index": 0, "text": "Milk"}


def sends_item(browser: Browser, ref: str, *, site: str | None = "same-origin"):
    headers = {"host": browser.host, "if-match": "x", **({"sec-fetch-site": site} if site else {})}
    return browser.client.post(f"/card/{ref}/items", json=ITEM, headers=headers)


def test_a_household_device_cannot_change_an_item(tools, memory):
    before = memory.new_commits()

    assert sends_item(phone(tools, ""), "list-einkaufsliste").status_code == 403
    assert memory.new_commits() == before


def test_an_item_change_from_another_site_is_refused(tools, memory):
    assert sends_item(phone(tools, "marge"), "list-einkaufsliste", site="cross-site").status_code == 403


def test_a_phone_changing_an_item_of_a_card_it_cannot_read_finds_no_card(tools, memory):
    assert sends_item(phone(tools, "marge"), GRILL).status_code == 404


def test_the_pages_edit_scripts_are_served(tools):
    browser = phone(tools, "marge")
    for name in ("edit.js", "list.js"):
        assert browser.client.get(f"/card/static/{name}", headers={"host": browser.host}).status_code == 200
