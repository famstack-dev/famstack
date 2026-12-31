"""A card's page in the browser: the pencil makes the title, people and tags editable in place.

uvicorn serves core's tools server against memory's test instance (a real
curator over a bare repository). Headless Chrome opens it. The page runs its
own script, `static/edit.js`. Each test edits as Marge's paired phone does,
then reads what the page shows and what the card and its record hold.

- removing `#paint` and adding `#watercolour` shows "Saved · Undo" after each;
- the record then holds two changes by Marge, made on the page;
- Undo puts back only the last change, as a new change;
- a change after Homer changed the card writes nothing and shows the conflict with "Reload";
- the title saves when Enter is pressed;
- a card with an older `Person:` tag never shows it as a chip. The memory
  refuses a tag list that holds it, and the card stays as it was.

Needs the `browser` extra and Google Chrome:

    uv run --extra test --extra browser pytest tests/integration/test_card_editing_in_the_browser.py

With `MEMORY_SHOTS=<dir>` it saves the card after each step, at 390 px wide.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from tests.integration.test_memory_in_the_browser import phone, serving, through
from tests.memory.unit.instance import fetch, running_memory
from tests.memory.unit.simpsons_cards import VAULT
from tests.unit.surface.conftest import tools_server

playwright = pytest.importorskip("playwright.sync_api")

SHOTS = os.environ.get("MEMORY_SHOTS", "")
PHONE = {"width": 390, "height": 844}
PUBLIC_PORT = tools_server("access").PUBLIC_PORT

PAINT, PAINT_PATH = "note-6b2c3d4e5f", "family/notes/2026/10/painting.md"
LAKE, LAKE_PATH = "note-7c3d4e5f60", "family/notes/2026/10/lake.md"
SHED, SHED_PATH = "note-8d4e5f6071", "family/notes/2026/10/shed.md"


def _note(card_id: str, title: str, tags: tuple[str, ...] = ("paint",)) -> str:
    listed = "".join(f"  - {t}\n" for t in tags)
    return (f"---\ntype: note\ncard_id: {card_id}\ntitle: {title}\ntags:\n{listed}---\n\n"
            f"# {title}\n\nThe brushes are in the shed.\n")


def _record(card_id: str) -> str:
    return json.dumps({"card_id": card_id, "filed_by": "marge", "sources": [
        {"role": "original", "person": "marge", "time": "2026-10-13T21:12:08Z", "channel": "chat",
         "kind": "text", "id": f"${card_id}"}]}, indent=2) + "\n"


CARDS = {PAINT_PATH: _note(PAINT, "Painting the fence"), PAINT_PATH[:-3] + ".json": _record(PAINT),
         LAKE_PATH: _note(LAKE, "A day at the lake"), LAKE_PATH[:-3] + ".json": _record(LAKE),
         SHED_PATH: _note(SHED, "The shed", ("paint", "Person:Bart")), SHED_PATH[:-3] + ".json": _record(SHED)}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("card-editing-browser"), {**VAULT, **CARDS}) as running:
        yield running


@pytest.fixture(scope="module")
def pages(memory):
    """The home address, where Marge's phone opens the card."""
    with pytest.MonkeyPatch.context() as env:
        env.setenv("MEMORY_CARDS_URL", memory.curator)
        env.setenv("CARDS_WRITE_TOKEN", memory.environ["CARDS_WRITE_TOKEN"])
        env.setenv("TIMEZONE", "UTC")
        with serving(through(tools_server("server").app, PUBLIC_PORT)) as url:
            yield url


def editing(chrome, pages, card_id: str):
    """Marge's phone with the card's page open and the pencil tapped."""
    context = phone(chrome, pages, "marge", viewport=PHONE, locale="en-US")
    page = context.new_page()
    page.goto(f"{pages}/card/{card_id}")
    page.locator(".pencil").click()
    page.locator(".cardedit.editing").wait_for()
    return context, page


def tags(page):
    return page.locator('.editrow[data-field="tags"]')


def changes_of(memory, path: str) -> list[dict]:
    return json.loads(memory.page(path[:-3] + ".json")).get("changes", [])


def saved(page):
    """Wait for "Saved · Undo" and every request to end."""
    page.locator(".edit-note", has_text="Saved").wait_for()
    page.wait_for_load_state("networkidle")


def _shot(page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


def test_two_tag_changes_save_each_and_undo_puts_back_only_the_last(chrome, pages, memory):
    context, page = editing(chrome, pages, PAINT)

    tags(page).locator('.editchip[data-value="paint"] .x').click()
    saved(page)

    assert page.locator(".edit-note").inner_text() == "Saved · Undo"
    assert tags(page).locator(".editchip").count() == 0

    tags(page).locator(".plus").click()
    page.locator(".addinput").fill("#watercolour")
    page.locator(".addinput").press("Enter")
    tags(page).locator('.editchip[data-value="watercolour"]').wait_for()
    saved(page)
    _shot(page, "card-01-tags-saved-phone")

    changes = changes_of(memory, PAINT_PATH)
    assert [(c["by"], c["via"]) for c in changes] == [("marge", "page"), ("marge", "page")]
    assert [c["ops"][0]["op"] for c in changes] == ["remove", "add"]

    with page.expect_response(lambda r: r.request.method == "PATCH") as undone:
        page.locator(".edit-note button", has_text="Undo").click()

    assert undone.value.status == 200
    assert tags(page).locator(".editchip").count() == 0

    changes = changes_of(memory, PAINT_PATH)
    assert len(changes) == 3
    assert changes[-1]["ops"] == [{"op": "remove", "field": "tags", "value": "watercolour"}]
    assert "watercolour" not in memory.page(PAINT_PATH) and "paint" not in memory.page(PAINT_PATH).split("---")[1]
    context.close()


def test_a_change_after_someone_else_changed_the_card_shows_the_conflict(chrome, pages, memory):
    context, page = editing(chrome, pages, LAKE)
    homer_changes_the_title(memory, LAKE, "The lake in October")
    before = memory.page(LAKE_PATH)

    tags(page).locator('.editchip[data-value="paint"] .x').click()
    page.locator(".edit-note", has_text="Someone changed this card meanwhile.").wait_for()
    _shot(page, "card-02-conflict-phone")

    assert page.locator(".edit-note button").inner_text() == "Reload"
    assert tags(page).locator('.editchip[data-value="paint"]').count() == 1
    assert memory.page(LAKE_PATH) == before

    with page.expect_navigation():
        page.locator(".edit-note button").click()
    assert page.locator(".title").inner_text() == "The lake in October"
    context.close()


def test_the_title_saves_on_enter(chrome, pages, memory):
    context, page = editing(chrome, pages, LAKE)

    page.locator(".title").click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type("Swimming at the lake")
    page.keyboard.press("Enter")
    saved(page)
    _shot(page, "card-03-title-saved-phone")

    assert "title: Swimming at the lake" in memory.page(LAKE_PATH)
    assert changes_of(memory, LAKE_PATH)[-1]["ops"] == [
        {"op": "set", "field": "title", "value": "Swimming at the lake"}]
    context.close()


def test_a_hidden_person_tag_never_shows_as_a_chip(chrome, pages, memory):
    context, page = editing(chrome, pages, SHED)
    before = memory.page(SHED_PATH)

    tags(page).locator('.editchip[data-value="paint"] .x').click()
    page.locator(".edit-note", has_text="not one of the values").wait_for()

    assert [c.get_attribute("data-value") for c in tags(page).locator(".editchip").all()] == ["paint"]
    assert memory.page(SHED_PATH) == before
    context.close()


def homer_changes_the_title(memory, card_id: str, title: str) -> None:
    """Homer changes the card from his own device, after Marge's page loaded."""
    etag = json.load(fetch(f"{memory.curator}/card/{card_id}"))["etag"]
    r = httpx.request("PATCH", f"{memory.curator}/cards/{card_id}", content=json.dumps({"fields": {"title": title}}),
                    headers={"authorization": f"Bearer {memory.environ['CARDS_WRITE_TOKEN']}",
                             "famstack-actor": "homer", "famstack-via": "page", "if-match": etag,
                             "content-type": "application/merge-patch+json"})
    assert r.status_code == 200, r.text
