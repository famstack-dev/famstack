"""A list's page in the browser: a tap ticks an item, changes its words or adds one.

uvicorn serves core's tools server against memory's test instance (a real
curator over a bare repository). Headless Chrome opens it. The page
runs its own script, `static/list.js`. Each test taps as Marge's paired
phone does, then reads what the page shows and what the list file holds.

- a tap on the box ticks "Milk" with "ticked by Marge", and a second tap opens it;
- the words change when the field is left or Enter is pressed, and Escape keeps them;
- an added item shows under its section, and an item on the list already is refused;
- a tap on the second of two items of one name ticks the second.

Needs the `browser` extra and Google Chrome:

    uv run --extra test --extra browser pytest tests/integration/test_list_taps_in_the_browser.py

With `MEMORY_SHOTS=<dir>` it saves the list after each step, at 390 and 1280 px wide.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.integration.test_memory_in_the_browser import phone, serving, through
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT
from tests.unit.surface.conftest import tools_server

playwright = pytest.importorskip("playwright.sync_api")

SHOTS = os.environ.get("MEMORY_SHOTS", "")
PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 900}
PUBLIC_PORT = tools_server("access").PUBLIC_PORT

GROCERIES, TWICE = "family/lists/groceries.md", "family/lists/twice.md"
LISTS = {
    GROCERIES: ("---\ntype: list\ncard_id: list-groceries\ntitle: Groceries\nsections:\n"
                "  - Fruit & Veg\n  - Dairy\n---\n\n"
                "## Fruit & Veg\n\n- [ ] Apples [Marge](../people/marge.md) 📅 2026-12-24\n- [ ] Pears\n\n"
                "## Dairy\n\n- [ ] Milk\n- [ ] Cheese\n"),
    TWICE: ("---\ntype: list\ncard_id: list-twice\ntitle: Twice\nsections:\n  - Fruit & Veg\n  - Dairy\n"
            "---\n\n## Fruit & Veg\n\n- [ ] Milk\n\n## Dairy\n\n- [ ] Milk\n"),
}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("list-taps-browser"), {**VAULT, **LISTS}) as running:
        yield running


@pytest.fixture(scope="module")
def pages(memory):
    """The home address, where Marge's phone opens the lists."""
    with pytest.MonkeyPatch.context() as env:
        env.setenv("MEMORY_CARDS_URL", memory.curator)
        env.setenv("CARDS_WRITE_TOKEN", memory.environ["CARDS_WRITE_TOKEN"])
        env.setenv("TIMEZONE", "UTC")
        with serving(through(tools_server("server").app, PUBLIC_PORT)) as url:
            yield url


def opened(chrome, pages, card_id: str, viewport=PHONE):
    """Marge's phone with the list's page open."""
    context = phone(chrome, pages, "marge", viewport=viewport, locale="en-US")
    page = context.new_page()
    page.goto(f"{pages}/card/{card_id}")
    page.locator(".listedit").wait_for()
    return context, page


def item(page, text: str):
    return page.locator(f'li.item[data-text="{text}"]')


def _shot(page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


def test_a_tap_on_the_box_ticks_milk_and_a_second_tap_opens_it(chrome, pages, memory):
    context, page = opened(chrome, pages, "list-groceries")

    item(page, "Milk").locator(".box").click()
    item(page, "Milk").locator(".by").wait_for()

    assert item(page, "Milk").locator(".by").inner_text() == "ticked by Marge"
    assert "- [x] Milk" in memory.page(GROCERIES)
    _shot(page, "list-01-ticked-phone")

    item(page, "Milk").locator(".box").click()
    page.locator('li.item:not(.done)[data-text="Milk"]').wait_for()
    page.wait_for_load_state("networkidle")

    assert item(page, "Milk").locator(".by").count() == 0

    assert "- [ ] Milk\n" in memory.page(GROCERIES)
    context.close()


def test_leaving_the_field_saves_the_words_and_keeps_the_rest_of_the_item(chrome, pages, memory):
    context, page = opened(chrome, pages, "list-groceries")

    item(page, "Apples").locator(".item-text").click()
    page.locator(".item-edit").fill("Apples, green")
    _shot(page, "list-02-changing-words-phone")
    page.locator(".add-item").first.click()
    item(page, "Apples, green").wait_for()
    page.wait_for_load_state("networkidle")

    assert "## Fruit & Veg\n\n- [ ] Apples, green [Marge](../people/marge.md) 📅 2026-12-24" \
        in memory.page(GROCERIES)
    context.close()


def test_enter_saves_the_words_and_escape_keeps_the_old_ones(chrome, pages, memory):
    context, page = opened(chrome, pages, "list-groceries")

    item(page, "Pears").locator(".item-text").click()
    page.locator(".item-edit").fill("Nashi pears")
    page.locator(".item-edit").press("Escape")

    assert item(page, "Pears").locator(".item-text").inner_text() == "Pears"
    assert "- [ ] Pears\n" in memory.page(GROCERIES)

    item(page, "Pears").locator(".item-text").click()
    page.locator(".item-edit").fill("Nashi pears")
    page.locator(".item-edit").press("Enter")
    item(page, "Nashi pears").wait_for()
    page.wait_for_load_state("networkidle")

    assert "- [ ] Nashi pears\n" in memory.page(GROCERIES)
    context.close()


def test_an_added_item_shows_under_its_section_and_a_second_one_is_refused(chrome, pages, memory):
    context, page = opened(chrome, pages, "list-groceries", viewport=DESKTOP)
    dairy = page.locator(".listsec", has=page.locator(".section-title", has_text="Dairy"))

    dairy.locator(".add-item").fill("Butter")
    dairy.locator(".add-item").press("Enter")
    dairy.locator('li[data-text="Butter"]').wait_for()

    assert "- [ ] Butter" in memory.page(GROCERIES).split("## Dairy")[1]

    dairy.locator(".add-item").fill("Cheese")
    dairy.locator(".add-item").press("Enter")
    page.locator(".list-note", has_text="Cheese is already on Groceries.").wait_for()
    _shot(page, "list-03-added-and-refused-desktop")

    assert dairy.locator('li[data-text="Cheese"]').count() == 1
    assert memory.page(GROCERIES).count("Cheese") == 1
    context.close()


def test_a_tap_on_the_second_milk_ticks_the_second(chrome, pages, memory):
    context, page = opened(chrome, pages, "list-twice")

    item(page, "Milk").nth(1).locator(".box").click()
    item(page, "Milk").nth(1).locator(".by").wait_for()

    fruit, dairy = memory.page(TWICE).split("## Dairy")
    assert "- [ ] Milk" in fruit and "- [x] Milk" in dairy
    assert page.locator("li.item.done").count() == 1
    _shot(page, "list-04-second-milk-phone")
    context.close()
