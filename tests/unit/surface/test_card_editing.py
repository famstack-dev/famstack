"""A card's page lets a paired phone change the card's title, people and tags behind a pencil.

The page draws the pencil, the chips' "×" and "+" and the script `static/edit.js`
only for a device the card door lets change the card. Every other device gets
the page as it was. The script sends each change to the card door
(`PATCH /card/<card id>`). Each change names the version the page read.

Driven through the tools server's FastAPI app (the Browser DSL) against
memory's test instance: a real curator over a bare repository. The script is
not run here. These tests send what it sends, and read the card's record.

- a paired phone on a family note gets the pencil, the card's version and the script;
- the same phone on its own diary entry gets them too;
- the kitchen tablet, a bookmark and the Mac on another person's own note get the page as it was;
- two tag changes are two changes by the phone's person, made on the page;
- Undo is a third change, which puts back only the last one;
- a change on a version that is no longer the newest writes nothing (412).

`tests/integration/test_card_editing_in_the_browser.py` runs the script.
"""

from __future__ import annotations

import json

import httpx
import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import DIARY_ENTRIES, GRANDMA, VAULT

from .conftest import tools_server
from .dsl import Browser

PUBLIC_PORT = tools_server("access").PUBLIC_PORT

PICNIC, PICNIC_PATH = "note-5a1b2c3d4e", "family/notes/2026/10/picnic.md"
ART = "note-7f3a9c21e4"      # in Marge's own folder
BOOKMARK = "bookmark-5c4d3e2f1a"
CARDS = {**VAULT, **DIARY_ENTRIES, PICNIC_PATH: (
    f"---\ntype: note\ncard_id: {PICNIC}\ntitle: Picnic\npersons:\n  - bart\ntags:\n  - paint\n---\n\n"
    "# Picnic\n\nBlankets.\n"),
    # The note's record, which its changes go into.
    PICNIC_PATH.removesuffix(".md") + ".json": json.dumps({"card_id": PICNIC, "filed_by": "marge", "sources": [
        {"role": "original", "person": "marge", "time": "2026-10-13T21:12:08Z", "channel": "chat",
         "kind": "text", "id": "$picnic"}]}, indent=2) + "\n"}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("card-editing"), CARDS) as running:
        yield running


@pytest.fixture
def tools(memory, monkeypatch):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("CARDS_WRITE_TOKEN", memory.environ["CARDS_WRITE_TOKEN"])
    monkeypatch.setenv("TIMEZONE", "UTC")
    return tools_server("server").app


def phone(app, person: str) -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person=person)


def this_mac(app) -> Browser:
    """The Mac's own browser, which edits as the admin (Homer)."""
    return Browser(app, listener=tools_server("access").CARDS_PORT, host="127.0.0.1:42002")


def etag_of(memory, card_id: str) -> str:
    return httpx.get(f"{memory.curator}/card/{card_id}").json()["etag"]


def saves(browser: Browser, card_id: str, fields: dict, etag: str):
    """What the page's script sends: the changed field on the version the page holds."""
    headers = {"host": browser.host, "origin": f"http://{browser.host}", "if-match": etag,
               "content-type": "application/json", "sec-fetch-site": "same-origin"}
    return browser.client.request("PATCH", f"/card/{card_id}", json={"fields": fields}, headers=headers)


def changes_of(memory, path: str) -> list[dict]:
    """The changes the card's record holds, oldest first."""
    return json.loads(memory.page(path.removesuffix(".md") + ".json")).get("changes", [])


def test_a_paired_phone_on_a_family_note_gets_the_pencil_and_the_script(tools, memory):
    page = phone(tools, "marge").opens(f"/card/{PICNIC}")

    assert page.texts("pencil")
    assert page.attributes("cardedit", "data-etag") == [etag_of(memory, PICNIC)]
    assert page.attributes("editrow", "data-field") == ["persons", "tags"]
    assert page.attributes("editrow", "data-values") == ['["bart"]', '["paint"]']
    assert any(src.endswith("/static/edit.js") for src in page.scripts())


def test_a_phone_on_its_own_diary_entry_gets_the_pencil(tools, memory):
    page = phone(tools, "marge").opens(f"/card/{GRANDMA}")

    assert page.texts("pencil")


@pytest.mark.parametrize("device, card", [("", PICNIC), ("marge", BOOKMARK), ("mac", ART)],
                         ids=["kitchen-tablet", "bookmark", "mac-on-marges-own-note"])
def test_a_device_that_may_not_edit_gets_the_page_as_it_was(tools, device, card):
    browser = this_mac(tools) if device == "mac" else phone(tools, device)

    page = browser.opens(f"/card/{card}")

    assert page.status == 200
    assert not page.texts("pencil")
    assert page.attributes("cardedit", "data-etag") == []
    assert page.attributes("editrow", "data-field") == []
    assert not any(src.endswith("/static/edit.js") for src in page.scripts())


def test_two_tag_changes_are_two_changes_by_marge_and_undo_puts_back_only_the_last(tools, memory):
    marge = phone(tools, "marge")

    removed = saves(marge, PICNIC, {"tags": []}, etag_of(memory, PICNIC))
    added = saves(marge, PICNIC, {"tags": ["watercolour"]}, removed.headers["etag"])

    assert removed.status_code == added.status_code == 200, (removed.text, added.text)
    changes = changes_of(memory, PICNIC_PATH)
    assert [(c["by"], c["via"]) for c in changes] == [("marge", "page"), ("marge", "page")]
    assert [c["ops"] for c in changes] == [[{"op": "remove", "field": "tags", "value": "paint"}],
                                           [{"op": "add", "field": "tags", "value": "watercolour"}]]

    undone = saves(marge, PICNIC, {"tags": []}, added.headers["etag"])

    assert undone.status_code == 200, undone.text
    changes = changes_of(memory, PICNIC_PATH)
    assert len(changes) == 3
    assert changes[-1]["ops"] == [{"op": "remove", "field": "tags", "value": "watercolour"}]
    assert "tags: []" in memory.page(PICNIC_PATH) or "tags:" not in memory.page(PICNIC_PATH)


def test_a_change_on_an_old_version_writes_nothing(tools, memory):
    old = etag_of(memory, PICNIC)
    homer = saves(phone(tools, "homer"), PICNIC, {"title": "Picnic at the lake"}, old)
    before = memory.new_commits()

    r = saves(phone(tools, "marge"), PICNIC, {"tags": ["blanket"]}, old)

    assert homer.status_code == 200, homer.text
    assert r.status_code == 412
    assert memory.new_commits() == before
