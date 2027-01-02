"""A list's page lets a paired phone tick an item with a tap, and keeps every other device as it is.

The page draws a box to tap and an "Add an item" field only for a device that
may change the list. A tap goes to the card door, `POST /card/<card id>/items`.
The door asks the memory to tick the item as the phone's person.

Driven through the tools server's FastAPI app (the Browser DSL) against
memory's test instance: a real curator over a bare repository. The script
`static/list.js` is not run here. These tests send what it sends: the
item's place in the list (`data-index`) and its words.

- a paired phone's page has the tap targets, the script and the line that tells it to tap;
- the kitchen tablet's page is the page as it was: no tap targets, the chat line;
- a tap on a box ticks the item as the phone's person, and a second tap opens it;
- a tap on the second of two items of one name ticks the second;
- an item that is open already is not added twice.

`tests/integration/test_list_taps_in_the_browser.py` runs the script.
"""

from __future__ import annotations

import json

import pytest

from tests.memory.unit.instance import fetch, running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .conftest import tools_server
from .dsl import Browser

PUBLIC_PORT = tools_server("access").PUBLIC_PORT

GROCERIES = "family/lists/groceries.md"
LISTS = {
    GROCERIES: ("---\ntype: list\ncard_id: list-groceries\ntitle: Groceries\nsections:\n  - Dairy\n---\n\n"
                "## Dairy\n\n- [ ] Milk\n- [ ] Cheese\n"),
    "family/lists/twice.md": ("---\ntype: list\ncard_id: list-twice\ntitle: Twice\n---\n\n"
                              "- [ ] Milk\n- [ ] Milk\n"),
}
TAP_LINE = "Tap an item to tick it or change it. Or tell Stacky: 'We need milk.'"
# The Groceries list as every reader but its editors sees it. It is the
# page from before a page could change a list, byte for byte.
AS_IT_WAS = ('<section class="listsec"><h2 class="section-title">Dairy</h2><ul class="tasks">'
             '<li class="item"><span class="box" role="img" aria-label="not ticked"></span>'
             '<span class="item-text">Milk</span></li>'
             '<li class="item"><span class="box" role="img" aria-label="not ticked"></span>'
             '<span class="item-text">Cheese</span></li></ul></section><blockquote class="chatline">')


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("list-taps"), {**VAULT, **LISTS}) as running:
        yield running


@pytest.fixture
def tools(memory, monkeypatch):
    server = tools_server("server")
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("CARDS_WRITE_TOKEN", memory.environ["CARDS_WRITE_TOKEN"])
    monkeypatch.setenv("TIMEZONE", "UTC")
    return server.app


def phone(app, person: str) -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", person=person)


def taps(memory, browser: Browser, card_id: str, change: dict):
    """What the page's script sends: a JSON change on the version the page read."""
    etag = json.load(fetch(f"{memory.curator}/card/{card_id}"))["etag"]
    headers = {"host": browser.host, "origin": f"http://{browser.host}", "if-match": etag,
               "content-type": "application/json", "sec-fetch-site": "same-origin"}
    return browser.client.request("POST", f"/card/{card_id}/items", json=change, headers=headers)


def test_a_paired_phone_gets_the_tap_targets_and_the_script(tools):
    page = phone(tools, "marge").opens("/card/list-groceries")

    assert page.attributes("listedit", "data-by") == ["Marge"]
    assert page.attributes("add-item", "data-section") == ["Dairy"]
    assert page.attributes("item", "data-index") == ["0", "1"]
    assert page.texts("chatline") == [TAP_LINE]
    assert any(src.endswith("/static/list.js") for src in page.scripts())


def test_the_kitchen_tablet_gets_the_page_as_it_was(tools):
    page = phone(tools, "").opens("/card/list-groceries")

    assert page.attributes("listedit", "data-by") == []
    assert AS_IT_WAS in page.body
    assert page.texts("chatline") == ["Add or tick items in the chat: 'Stacky, we need milk.'"]
    assert not any(src.endswith("/static/list.js") for src in page.scripts())


def test_a_tap_on_a_box_ticks_the_item_as_the_person_and_a_second_tap_opens_it(tools, memory):
    marge = phone(tools, "marge")

    first = taps(memory, marge, "list-groceries", {"op": "tick", "index": 0, "text": "Milk"})

    assert first.status_code == 200, first.text
    assert memory.authors()[-1].startswith("marge")
    assert "- [x] Milk" in memory.page(GROCERIES)
    assert marge.opens("/card/list-groceries").texts("by") == ["ticked by Marge"]

    second = taps(memory, marge, "list-groceries", {"op": "untick", "index": 0, "text": "Milk"})

    assert second.status_code == 200, second.text
    assert "- [ ] Milk" in memory.page(GROCERIES)


def test_a_tap_on_the_second_milk_ticks_the_second(tools, memory):
    r = taps(memory, phone(tools, "marge"), "list-twice", {"op": "tick", "index": 1, "text": "Milk"})

    assert r.status_code == 200, r.text
    first, second = memory.page("family/lists/twice.md").splitlines()[-2:]
    assert first == "- [ ] Milk" and second.startswith("- [x] Milk")


def test_an_item_that_is_open_already_is_not_added_twice(tools, memory):
    before = memory.page(GROCERIES)

    r = taps(memory, phone(tools, "marge"), "list-groceries", {"op": "add", "text": "Cheese", "section": "Dairy"})

    assert r.status_code == 409
    assert r.json()["detail"] == "Cheese is already on Groceries."
    assert memory.page(GROCERIES) == before


def test_a_tap_ticks_the_item_on_the_familys_day(tools, memory, monkeypatch):
    """Marge ticks Cheese shortly after midnight. The family's day has
    begun, while UTC is still on the day before.

    The item carries the family's day, as a tick in the chat or on the
    command line does, so it stays on the list's page as ticked today.
    """
    monkeypatch.setenv("STACK_TODAY", "2030-01-02")

    r = taps(memory, phone(tools, "marge"), "list-groceries", {"op": "tick", "index": 1, "text": "Cheese"})

    assert r.status_code == 200, r.text
    cheese = next(line for line in memory.page(GROCERIES).splitlines() if "Cheese" in line)
    assert "2030-01-02" in cheese
