"""The memory's pages in the browser: a card's history and a note's full
text load only when they are opened.

Opens core's tools server, served by uvicorn, in headless Chrome against
memory's test instance (a real curator over a bare repository holding the
Simpsons' cards). A card's page asks the memory for its versions only
when "History" is opened; then the timeline shows the latest three
events, and "Show all" unfolds the rest. A note made from a PDF asks for
its full text only when "Full text" is opened. A diary entry's photos
open one by one from their mosaic, with "3 of 7", and "All photos" leads
back.

Each page opens as a reader of its card would: a card of the shared
folder on a phone paired for the household, a card in a person's own
folder on that person's phone, and the screenshots of every type on the
Mac's address, as the admin. Two uvicorn servers on free ports serve the
app as the home address and as the Mac's address serve it; the tools
server tells them apart by the listener a request came through.

Needs the `browser` extra and Google Chrome:

    uv run --extra test --extra browser pytest tests/integration/test_memory_in_the_browser.py

With `MEMORY_SHOTS=<dir>` it saves a page of each card type,
in English and German, at 390 and 1280 px wide.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.memory.unit.instance import running_memory
from tests.unit.surface.conftest import tools_server
from tests.unit.surface.dsl import paired_device, the_admin_key
from tests.memory.unit.simpsons_cards import (DIARY_ENTRIES, ENTRY_MEDIA, FILE_NOTES, GARDEN_BENCH,
                                              GRANDMA, GRANDMA_PHOTOS, LAKE, MEDIA, PLAY, SAX,
                                              UNO_FULL_TEXT, UNO_RULES, VAULT)

playwright = pytest.importorskip("playwright.sync_api")
uvicorn = pytest.importorskip("uvicorn")

SHOTS = os.environ.get("MEMORY_SHOTS", "")
WIDTHS = {"390": {"width": 390, "height": 844}, "1280": {"width": 1280, "height": 900}}

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
CARDS_PORT = tools_server("access").CARDS_PORT

POLICY = "document-3f9a0c1b2d"
DIARY = "diary-5b0c1b2d3e"
CARDS = {
    **VAULT,
    **FILE_NOTES,
    **DIARY_ENTRIES,
    # A voice message as the diary writes it: the recording and its words
    # quoted under `## Sources`, where they came from in the sidecar.
    "homer/diary/entries/2026/11/2026-11-03-5b0c1b2d3e.md": (
        f"---\ntype: diary\ncard_id: {DIARY}\ntitle: Abe's birthday lunch\ndate: \"2026-11-03\"\n"
        "persons:\n  - homer\nkind: voice\n---\n\n# Abe's birthday lunch\n\n## Sources\n\n"
        "> ![[/media/2026/11/Ev1AbCdEf.m4a]]\n"
        "> We took Grampa to lunch. He told the onion story again.\n"),
    "homer/diary/entries/2026/11/2026-11-03-5b0c1b2d3e.json": json.dumps({
        "card_id": DIARY, "filed_by": "homer",
        "sources": [{"role": "original", "person": "homer", "time": "2026-11-03T12:00:00Z",
                     "channel": "chat", "kind": "voice", "id": "$Ev1AbCdEf",
                     "duration_ms": 41000, "mode": "monologue", "date_basis": "spoken"}],
        "made": {"model": "qwen3"}}, indent=2) + "\n",
}
# A page of each type, for the screenshots.
PAGES = {"document": POLICY, "bookmark": "bookmark-5c4d3e2f1a", "note": "note-7f3a9c21e4",
         "email": "email-9e8d7c6b5a", "diary": DIARY, "list": "list-packliste",
         "person": "person-bart", "correspondent": "correspondent-duff-insurance",
         "topic": "topic-itchy-scratchy-land", "pdfnote": UNO_RULES, "imagenote": GARDEN_BENCH,
         "entry-grandma": GRANDMA, "entry-sax": SAX, "entry-lake": LAKE, "entry-play": PLAY}
# Four changes after the seed, so the timeline has more than three events.
EDITS = [("marge", ["medical"]), ("homer", ["medical", "car-insurance"]), ("bart", ["car-insurance"]),
         ("marge", ["medical"])]


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("memory-browser"), CARDS) as running:
        for path, (data, record) in {**MEDIA, **ENTRY_MEDIA}.items():
            running.keeps_file(path, data, **record)
        for who, tags in EDITS:
            _, version = running.api.card(POLICY)
            running.api.edit(POLICY, {"tags": tags}, version=version, by=who)
        yield running


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def through(app, listener: int):
    """`app` as one of core's listeners serves it: every request came
    through `listener` (the tools server reads the scope's port to know
    who asks). uvicorn listens on a free port, never on 42000 or 42002,
    which the test rig's own core holds."""
    async def served(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "server": ("127.0.0.1", listener)}
        await app(scope, receive, send)
    return served


@contextmanager
def serving(app):
    """`app` on a loopback port while the block runs; its address."""
    port = _free_port()
    running = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    for _ in range(100):
        if running.started:
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        running.should_exit = True
        thread.join(timeout=5)


@pytest.fixture(scope="module")
def tools(memory):
    """Core's tools server, reading the memory."""
    with pytest.MonkeyPatch.context() as env:
        env.setenv("MEMORY_CARDS_URL", memory.curator)
        env.setenv("CARDS_WRITE_TOKEN", memory.environ["CARDS_WRITE_TOKEN"])
        env.setenv("TIMEZONE", "UTC")
        yield tools_server("server").app


@pytest.fixture(scope="module")
def pages(tools):
    """The home address, where paired phones read the cards. It replaces
    the integration lane's shared `pages`, because these tests read each
    card as the device of the person who may read it."""
    with serving(through(tools, PUBLIC_PORT)) as url:
        yield url


@pytest.fixture(scope="module")
def mac(tools):
    """The Mac's address, where the admin key reads every card."""
    with serving(through(tools, CARDS_PORT)) as url:
        yield url


def phone(chrome, url: str, person: str = "", **options):
    """A browser on the home address at `url`, paired for the household,
    or as `person` (`"marge"`: Marge's phone)."""
    context = chrome.new_context(**options)
    context.add_cookies([{"name": "stack-device", "value": paired_device(person), "url": url}])
    return context


def this_mac(chrome, url: str, **options):
    """A browser on the Mac's address at `url`, with the admin key."""
    from stack.devices import admin_key

    context = chrome.new_context(**options)
    context.add_cookies([{"name": admin_key.COOKIE, "value": the_admin_key(), "url": url}])
    return context


def _shot(page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


def test_history_is_read_only_when_it_is_opened(chrome, pages):
    """Given a card's page, when it opens, then the memory is not asked for
    the card's history; when History is opened, then it is, the latest
    three events show, and "Show all" unfolds the fifth."""
    context = phone(chrome, pages, viewport=WIDTHS["1280"], locale="en-US")
    page = context.new_page()
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))

    page.goto(f"{pages}/card/{POLICY}")
    page.wait_for_load_state("networkidle")
    assert not [u for u in asked if u.endswith("/history")]
    assert page.locator("details.history").get_attribute("open") is None

    page.locator("details.history > summary").click()
    page.locator(".timeline li").first.wait_for()

    assert [u for u in asked if u.endswith(f"/card/{POLICY}/history")]
    assert page.locator(".timeline li:visible").count() == 3
    assert page.locator(".timeline li").first.inner_text().startswith("Marge changed it")
    _shot(page, "1280-en-history")

    page.get_by_role("button", name="Show all").click()
    assert page.locator(".timeline li:visible").count() == 5
    context.close()


def test_the_full_text_is_read_only_when_it_is_opened(chrome, pages):
    """Given a note made from a PDF, when its page opens, then its full text
    is neither on the page nor asked for; when "Full text" is opened, then
    it is asked for and shows."""
    context = phone(chrome, pages, viewport=WIDTHS["390"], locale="en-US")
    page = context.new_page()
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))

    page.goto(f"{pages}/card/{UNO_RULES}")
    page.wait_for_load_state("networkidle")
    assert not [u for u in asked if u.endswith("/text")]
    assert UNO_FULL_TEXT not in page.content()

    page.locator("details.fulltext > summary").click()
    page.locator(".fulltext-body").wait_for()

    assert [u for u in asked if u.endswith(f"/card/{UNO_RULES}/text")]
    assert UNO_FULL_TEXT in page.locator(".fulltext-body").inner_text()
    _shot(page, "390-en-fulltext")
    context.close()


def test_a_diary_entrys_photos_open_one_by_one_and_lead_back_to_the_mosaic(chrome, pages):
    """Given Marge's entry with seven photos, on Marge's phone, when the
    third tile is tapped, then it shows full size with "3 of 7"; the arrow
    steps to "4 of 7", the arrow key back to "3 of 7", and "All photos"
    shows the mosaic again. The photos load from the media store for her:
    each tile's image arrived."""
    context = phone(chrome, pages, "marge", viewport=WIDTHS["390"], locale="en-US")
    page = context.new_page()
    page.goto(f"{pages}/card/{GRANDMA}")
    viewer, mosaic = page.locator(".viewer"), page.locator(".mosaic")
    assert mosaic.is_visible() and not viewer.is_visible()
    page.wait_for_load_state("networkidle")
    assert page.locator(".mosaic img").evaluate_all(
        "imgs => imgs.map(i => i.complete && i.naturalWidth > 0)") == [True] * len(GRANDMA_PHOTOS)

    page.locator(".mosaic .tile").nth(2).click()
    assert viewer.locator(".count").inner_text() == "3 of 7"
    assert viewer.locator("img.shown").get_attribute("src").endswith(GRANDMA_PHOTOS[2])
    assert not mosaic.is_visible()
    _shot(page, "390-en-entry-photo")

    viewer.locator(".nav.next").click()
    assert viewer.locator(".count").inner_text() == "4 of 7"
    page.keyboard.press("ArrowLeft")
    assert viewer.locator(".count").inner_text() == "3 of 7"

    page.locator(".allphotos").click()
    assert mosaic.is_visible() and not viewer.is_visible()
    context.close()


def test_on_a_phone_a_card_pages_menu_folds_behind_the_menu_button(chrome, pages):
    """Given a phone 360 px wide on a card's page, then the memory's menu
    is folded behind the header's menu button, as on the memory's pages,
    and the page does not scroll sideways; the button opens it."""
    context = phone(chrome, pages, viewport={"width": 360, "height": 780}, locale="en-US")
    page = context.new_page()
    page.goto(f"{pages}/card/{POLICY}")
    button, menu = page.locator(".menu-button"), page.locator(".memory-menu")

    assert button.is_visible() and menu.is_hidden()
    assert page.locator(".kicker").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    _shot(page, "card-phone-menu-closed")
    button.click()
    assert menu.is_visible() and button.get_attribute("aria-expanded") == "true"
    _shot(page, "card-phone-menu-open")
    context.close()


@pytest.mark.skipif(not SHOTS, reason="screenshots only with MEMORY_SHOTS=<dir>")
@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("width", list(WIDTHS))
def test_the_pages_as_people_see_them(chrome, mac, width, language):
    """A page of each type, on the Mac's address: the types lie in the
    shared folder and in several people's own, which the admin reads."""
    context = this_mac(chrome, mac, viewport=WIDTHS[width],
                       locale="de-DE" if language == "de" else "en-US",
                       extra_http_headers={"accept-language": language})
    page = context.new_page()
    for kind, card in PAGES.items():
        page.goto(f"{mac}/card/{card}")
        assert page.locator(".kicker").count() == 1, kind
        _shot(page, f"{width}-{language}-{kind}")
    context.close()


@pytest.mark.parametrize("path", ["/memory", f"/card/{POLICY}"])
def test_the_search_shows_that_it_works_until_its_answer_comes(chrome, pages, path):
    """Given a search whose answer is slow, when Marge types her words in
    the header's search, then the loading mark turns while the answer is
    held back, and stops once it comes; a second search, cleared before its
    answer comes, stops it too. A mark that never shows looks like a search
    that does nothing."""
    context = phone(chrome, pages, "marge", viewport=WIDTHS["1280"], locale="en-US")
    page = context.new_page()
    held: list = []
    page.route("**/memory/search/results*", lambda route: held.append(route))
    page.goto(f"{pages}{path}")
    mark = page.locator("form.search .search-busy")

    page.locator("input[name=q]").fill("duff")
    page.wait_for_function("() => document.querySelector('form.search').classList.contains('busy')")
    assert mark.evaluate("m => getComputedStyle(m).animationName") == "search-spin"
    assert mark.bounding_box()["width"] > 0

    held.pop().continue_()
    page.wait_for_function("() => !document.querySelector('form.search').classList.contains('busy')")
    assert mark.evaluate("m => getComputedStyle(m).animationName") == "none"

    page.locator("input[name=q]").fill("tent")
    page.wait_for_function("() => document.querySelector('form.search').classList.contains('busy')")
    page.locator(".search-clear").click()
    assert not page.locator("form.search.busy").count()
    assert mark.evaluate("m => getComputedStyle(m).animationName") == "none"
    context.close()
