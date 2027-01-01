"""A card's page, as a phone on the home network reads it.

`/card/<card id>` shows one card in the memory pages' look, with one layout
for every type. It has the type's label, the title and the facts line. The
outside link, the text, people and tags follow. "History" and "Details" are
closed. It shows no links between cards and nothing to edit.

A device reads only the cards its person may read. A card in a person's own folder opens on that
person's phone and on the Mac's address. Every other device gets a 403 page that says whose card it
is and shows nothing of the card. This is ADR-023's trust table: a paired device is trusted as much
as its person, a shared device as much as the household.

Driven through the tools server's FastAPI app (the Browser DSL), read the
way a browser without JavaScript reads the page. The memory is memory's
test instance: a real curator over a bare repository holding the
Simpsons' cards, which core reaches over HTTP on localhost.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.memory.unit.instance import TOKEN, running_memory
from tests.memory.unit.simpsons_cards import BENCH_PNG, FILE_NOTES, VAULT

from .conftest import app_over, tools_server
from .dsl import Browser, Page

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
CARDS_PORT = tools_server("access").CARDS_PORT
INTERNAL_PORT = tools_server("access").INTERNAL_PORT

POLICY = "document-3f9a0c1b2d"
MENU = "bookmark-5c4d3e2f1a"
GRILL = "note-0b6e2d91aa"
NOBODYS = "note-ffffffffff"
SQUIRREL = "bookmark-7d6e5f4a3b"
# A photo on Homer's own grill note, kept by the media store.
GRILL_PNG = "2026/11/grill.png"
# A person only Homer keeps a card for, in his own folder, and a shared
# note about him: the note's people chip names him by his card's title
# only for a reader who may read that card.
GRAMPA_VISIT = "note-a1b2c3d4e5"
# A person whose display name is not her slug: the owner notice must read
# the name from the person card, not capitalise the folder's name.
GRANDMA_NOTE = "note-9a8b7c6d5e"
CARDS = {**VAULT, **FILE_NOTES,
    "family/bookmarks/squirrel.md": ("---\ntype: bookmark\ncard_id: " + SQUIRREL + "\ntitle: Chipmunk\n"
        "resource: \"https://de.wikipedia.org/wiki/Streifenh%C3%B6rnchen\"\n---\n\n# Chipmunk\n"),
    "family/people/mona.md": ("---\ntype: person\ncard_id: person-mona\ntitle: Grandma Simpson\n"
                             "---\n\n# Grandma Simpson\n"),
    "mona/notes/recipe.md": (f"---\ntype: note\ncard_id: {GRANDMA_NOTE}\ntitle: Recipe\n---\n"
                             "# Recipe\nSecret.\n"),
    "homer/notes/grill.md": (
    f"---\ntype: note\ncard_id: {GRILL}\ntitle: Grill\ntags:\n  - bbq\n---\n"
    f"# Grill\nBuy **charcoal** <script>alert(1)</script>\n\n![[/media/{GRILL_PNG}]]\n"),
    "homer/people/grampa.md": ("---\ntype: person\ncard_id: person-grampa\ntitle: Abe Simpson\n"
                               "---\n\n# Abe Simpson\n"),
    "family/notes/2026/11/grampa-visit.md": (
        f"---\ntype: note\ncard_id: {GRAMPA_VISIT}\ntitle: Grampa's visit\n"
        "persons:\n  - grampa\n---\n\n# Grampa's visit\nHe brought his old photos.\n")}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("card-page"), CARDS) as running:
        running.keeps_file(GRILL_PNG, b"\x89PNG not really", filename="grill.png",
                           mime="image/png", size=16)
        running.keeps_file(BENCH_PNG, b"\x89PNG not really", filename="bench.png",
                           mime="image/png", size=16)
        yield running


@pytest.fixture
def tools(memory, monkeypatch):
    """Core's tools server, reaching the memory's curator, in UTC."""
    return app_over(memory, monkeypatch, paperless="http://localhost:42020")


@pytest.fixture
def in_the_cards_year(tools):
    """Sets the clock to the year of the cards, because a page names any other year."""
    tools.state.clock = lambda: datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
    yield
    del tools.state.clock


def phone(app, language: str = "en", *, person: str = "") -> Browser:
    """A phone on the home network, paired for the household, or as `person`."""
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", language=language,
                   person=person)


def this_mac(app) -> Browser:
    """A browser on the Mac's own address, with the admin key."""
    return Browser(app, listener=CARDS_PORT, host="127.0.0.1:42002")


def opens(app, path: str, language: str = "en") -> Page:
    page = phone(app, language).opens(path)
    assert page.status == 200, page
    return page


# ── A card's page ─────────────────────────────────────────────────────────

def test_a_document_shows_what_it_is_its_facts_and_where_it_lives_outside(tools, in_the_cards_year):
    """Given a document card, when a phone opens its page, then the page
    says it is a document, gives its facts line, and links Paperless."""
    page = opens(tools, f"/card/{POLICY}")

    assert page.texts("kicker") == ["Document"]
    assert page.texts("title") == ["Duff Insurance policy"]
    assert page.texts("facts") == ["Duff Insurance · 2 October · Policy"]
    assert page.texts("extra") == ["Insurance"]
    assert ("Open in PaperlessPaperless…/documents/72/details ↗",
            "http://localhost:42020/documents/72/details") in page.links("target")


def test_the_sender_opens_its_page_in_the_memory(tools):
    assert opens(tools, f"/card/{POLICY}").links("facts") == [
        ("Duff Insurance", "/memory/sender/correspondent-duff-insurance")]


def test_history_is_closed_and_carries_no_versions(tools):
    """History loads only when it is opened: the page itself names where
    to ask, and holds nothing but the loading line."""
    page = opens(tools, f"/card/{POLICY}")

    assert page.texts("history") == ["HistoryLoading the history…"]
    assert f'data-src="/card/{POLICY}/history"' in page.body
    assert '<details class="more history" data-src' in page.body
    assert "timeline" not in page.body


def test_a_card_page_shows_no_links_between_cards_and_nothing_to_edit(tools):
    page = opens(tools, f"/card/{POLICY}")

    for gone in ("Linked from", "Links to", "Around this card", "graph"):
        assert gone not in page.text
    for control in ("contenteditable", "<textarea", 'type="text"', "Edit"):
        assert control not in page.body


def test_people_and_tags_show_as_chips(tools):
    page = opens(tools, f"/card/{POLICY}")

    # The avatar's initial leads a person's chip.
    assert page.texts("chip") == ["HHomer", "#Medical", "#car-insurance"]
    # A person's chip opens their page. A tag that names no topic card opens
    # the tag's page (test_memory_links has the cases).
    assert page.links("chip") == [("HHomer", "/memory/person/homer"),
                                  ("#Medical", "/memory/tag/medical"),
                                  ("#car-insurance", "/memory/tag/car-insurance")]


def test_a_card_draws_its_people_and_topics_as_the_chips_of_home(tools):
    page = opens(tools, f"/card/{POLICY}")

    # A person is an avatar (its tone: test_person_tone_everywhere); each
    # topic keeps the topic icon.
    assert page.body.count('class="avatar"') == 1
    assert page.body.count('class="chip" href="/memory/tag/') == 2
    assert page.body.count('<span class="ti" data-type="topic">') == 2


def test_the_creation_date_says_the_day_and_the_time_on_hover(tools):
    page = opens(tools, f"/card/{POLICY}")

    assert page.attribute("time", "title") == "Created 2 October 2026, 09:14"
    assert page.attribute("time", "aria-label") == "Created 2 October 2026, 09:14"


def test_a_bookmark_opens_its_page(tools, in_the_cards_year):
    page = opens(tools, f"/card/{MENU}")

    assert page.texts("kicker") == ["Bookmark"]
    assert page.texts("facts") == ["krusty.example · saved by Bart · 11 October"]
    assert page.links("target")[0][1] == "https://krusty.example/menu"
    assert page.texts("bt-label") == ["Open the page"]


def test_a_bookmarks_address_shows_encoded_letters_as_letters(tools):
    page = opens(tools, f"/card/{SQUIRREL}")

    assert page.texts("bt-address")[0].startswith("de.wikipedia.org/wiki/Streifenhörnchen")
    assert page.links("target")[0][1] == "https://de.wikipedia.org/wiki/Streifenh%C3%B6rnchen"


def test_a_cards_text_is_shown_and_nothing_in_it_runs(tools):
    page = phone(tools, person="homer").opens(f"/card/{GRILL}")

    assert "Buy charcoal" in " ".join(page.texts("body"))
    assert "<strong>charcoal</strong>" in page.body
    assert "<script>alert" not in page.body


def test_the_page_in_german(tools):
    page = opens(tools, f"/card/{POLICY}", language="de")

    assert page.texts("kicker") == ["Dokument"]
    assert page.texts("bt-label") == ["In Paperless öffnen"]
    assert page.texts("history") == ["VerlaufVerlauf wird geladen…"]
    assert page.attribute("time", "title") == "Erstellt am 2. Oktober 2026, 09:14"


def test_an_address_no_card_has_says_so(tools):
    page = phone(tools).opens("/card/note-ffffffffff")

    assert page.status == 404
    assert page.texts("notice") == ["No card has this address."]


def test_the_page_says_when_the_memory_does_not_answer(monkeypatch):
    server = tools_server("server")

    monkeypatch.setenv("MEMORY_CARDS_URL", "http://127.0.0.1:9")
    page = phone(server.app).opens(f"/card/{POLICY}")

    assert page.status == 200
    assert "does not answer" in page.texts("notice")[0]
    # The frame's header stays, so the person can search or go back.
    assert page.attribute("form", "role") == "search"


# ── The memory's frame ────────────────────────────────────────────────────
# A card is one step in the memory's graph: its page keeps the memory's
# header (the mark, the one search, who looks) and the menu of the
# device's `/memory`, so the walk goes on from the card.

def menu(page: Page) -> list[tuple[str, str]]:
    """The links of the memory's menu on `page`, in order."""
    return page.within("id", "memory-menu").links()


@pytest.mark.parametrize("person", ["marge", ""])
def test_a_card_page_has_the_menu_its_devices_memory_shows(tools, person):
    """Given a phone paired as Marge, or the household's browser, when it
    opens a card, then the side holds the same menu its `/memory` shows:
    the way back to the dashboard, the person's and the family's pages,
    the topics and every kind of card."""
    browser = phone(tools, person=person)

    page = opens_with(browser, f"/card/{POLICY}")

    assert menu(page) == menu(opens_with(browser, "/memory"))
    hrefs = [href for _, href in menu(page)]
    assert "/dashboard" in hrefs and "/memory/family" in hrefs
    assert page.within("data-group", "everything").links()
    assert page.links_marked("aria-current") == []


def test_the_macs_card_page_has_the_menu_of_the_macs_memory(tools):
    mac = this_mac(tools)

    assert menu(opens_with(mac, f"/card/{GRILL}")) == menu(opens_with(mac, "/memory"))


def test_a_card_page_has_the_memorys_header_with_the_one_search(tools):
    """Given Marge's phone on a card, then the header names her, holds the
    search that opens the search layer, and the card is still the card."""
    page = opens_with(phone(tools, person="marge"), f"/card/{POLICY}")

    assert page.attribute("form", "role") == "search"
    assert page.attribute("form", "action") == "/memory/search"
    assert "/memory/static/search_layer.js" in page.scripts()
    assert page.texts("me")[0].startswith("M")
    assert page.texts("title") == ["Duff Insurance policy"]
    assert "<title>Duff Insurance policy · famstack</title>" in page.body


def test_the_owner_notice_has_the_frame_with_the_readers_menu(tools):
    """Given Homer's own note, when Marge's phone opens it, then the notice
    is in the memory's frame with her menu, and names nothing of the card."""
    marge = phone(tools, person="marge")

    page = marge.opens(f"/card/{GRILL}")

    assert page.status == 403
    assert page.attribute("form", "role") == "search"
    assert menu(page) == menu(opens_with(marge, "/memory"))
    assert "Grill" not in page.text


def test_a_link_no_card_answers_has_the_frame(tools):
    """Given `/card` alone, then its page of a missing card has the frame."""
    page = phone(tools, person="marge").opens("/card")

    assert page.status == 404
    assert page.attribute("form", "role") == "search"


def opens_with(browser: Browser, path: str) -> Page:
    page = browser.opens(path)
    assert page.status == 200, page
    return page


# ── A card's history ───────────────────────────────────────────────────────

def test_history_when_opened_says_who_did_what_and_when(tools):
    """The fragment the page asks for when History opens: the seed commit
    by Homer, as a person's change."""
    page = opens(tools, f"/card/{POLICY}/history")

    events = page.texts("person")
    assert len(events) == 1
    assert events[0].startswith("Homer changed it")
    assert events[0].endswith("today")


# ── Who may read a card ───────────────────────────────────────────────────
# Homer's grill note lies in his own folder (`homer/notes/grill.md`). The
# memory reads a person's folder only for that person; a device reads as
# its person, the household's device as the household, the Mac as the admin.

def missing(browser: Browser, path: str) -> Page:
    """What `browser` gets for `path` with GRILL replaced by an id no card has."""
    return browser.opens(path.replace(GRILL, NOBODYS))


def test_another_persons_phone_is_told_whose_card_it_is(tools):
    """Given Homer's own note, when Marge's phone opens its address, then
    the page says the card is Homer's and shows nothing of it."""
    page = phone(tools, person="marge").opens(f"/card/{GRILL}")

    assert page.status == 403
    assert "This card belongs to Homer." in page.text
    assert "Grill" not in page.text and "charcoal" not in page.text


def test_the_owner_notice_speaks_german(tools):
    page = phone(tools, "de", person="marge").opens(f"/card/{GRILL}")

    assert page.status == 403
    assert "Diese Karte gehört Homer." in page.text


def test_the_owner_notice_uses_the_name_of_the_persons_card(tools):
    page = phone(tools, person="marge").opens(f"/card/{GRANDMA_NOTE}")

    assert page.status == 403
    assert "This card belongs to Grandma." in page.text
    assert "Recipe" not in page.text and "Secret" not in page.text


def test_an_id_no_card_has_still_says_so_for_a_person(tools):
    page = phone(tools, person="marge").opens(f"/card/{NOBODYS}")

    assert page.status == 404
    assert "No card has this address." in page.text


def test_the_owners_phone_opens_their_own_card(tools):
    """Given Homer's own note, when Homer's phone opens it, then he reads it."""
    page = phone(tools, person="homer").opens(f"/card/{GRILL}")

    assert page.status == 200
    assert page.texts("title") == ["Grill"]


def test_the_households_device_reads_only_the_shared_folder(tools):
    """Given a browser paired for the household, then the family's cards
    open and a person's own card says whose it is."""
    browser = phone(tools)

    assert browser.opens(f"/card/{POLICY}").status == 200
    page = browser.opens(f"/card/{GRILL}")
    assert page.status == 403 and "This card belongs to Homer." in page.text


def test_a_person_card_in_anothers_folder_lends_its_name_to_nobody_else(tools):
    """Given a person card in Homer's own folder (Abe Simpson) and a shared
    note about that person, when Marge's phone opens the note, then the
    people chip does not carry the card's name: the name is the card's
    text, which only Homer's phone and the Mac's address read."""
    path = f"/card/{GRAMPA_VISIT}"

    assert phone(tools, person="marge").opens(path).texts("chip") == ["GGrampa"]
    assert phone(tools, person="homer").opens(path).texts("chip") == ["AAbe"]


def test_the_macs_address_opens_every_card(tools):
    """Given the Mac's own address with the admin key, then a person's own
    card opens, as the admin's view always did."""
    page = this_mac(tools).opens(f"/card/{GRILL}")

    assert page.status == 200
    assert page.texts("title") == ["Grill"]


@pytest.mark.parametrize("path", [f"/card/{GRILL}/history", f"/card/{GRILL}/text",
                                  "/card/homer/notes/grill.md"])
def test_another_persons_phone_gets_no_history_text_or_path_of_the_card(tools, path):
    """Given Homer's own note, when Marge's phone asks its history, its full
    text or its file's path, then each answers as for a card that does not
    exist."""
    marge = phone(tools, person="marge")

    page = marge.opens(path)

    assert page.status == 404
    expected = marge.opens(f"/card/{NOBODYS}") if path.endswith(".md") else missing(marge, path)
    assert page.body == expected.body


def test_the_owner_still_reads_their_cards_history(tools):
    page = phone(tools, person="homer").opens(f"/card/{GRILL}/history")

    assert page.status == 200
    assert page.texts("person")


def test_a_link_to_another_persons_card_lands_on_the_owner_notice(tools):
    """Given Homer's own note, when Marge's phone follows `/go/card/<id>`,
    then it lands on the page that says whose card it is."""
    marge = phone(tools, person="marge")

    link = marge.opens(f"/go/card/{GRILL}")
    landed = marge.opens(link.location)

    assert landed.status == 403
    assert "This card belongs to Homer." in landed.text


@pytest.mark.parametrize("query", ["", "?audience=homer"])
def test_another_persons_phone_gets_no_photo_of_the_card(tools, query):
    """Given a photo only Homer's own note shows, when Marge's phone asks
    for it, also naming Homer as the audience, then it answers as a file
    the media store does not have: the device decides who reads, never the
    address."""
    assert status_of(phone(tools, person="marge"), f"/card/api/media/{GRILL_PNG}{query}") == 404
    assert status_of(phone(tools), f"/card/api/media/{GRILL_PNG}{query}") == 404
    assert status_of(phone(tools, person="homer"), f"/card/api/media/{GRILL_PNG}") == 200
    assert status_of(this_mac(tools), f"/card/api/media/{GRILL_PNG}") == 200


@pytest.mark.parametrize("sent", [{"famstack-audience": "homer"}, {"authorization": f"Bearer {TOKEN}"},
                                  {"authorization": "Bearer guessed", "famstack-audience": ""}])
def test_a_browsers_own_headers_change_nothing_about_a_photo(tools, sent):
    """Core asks with its own token and the device's person, whatever the browser sends."""
    photo = f"/card/api/media/{GRILL_PNG}"

    assert status_of(phone(tools, person="marge"), photo, **sent) == 404
    assert status_of(phone(tools, person="homer"), photo, **sent) == 200


def test_core_lends_a_container_no_token_for_a_photo(tools):
    """A request for a photo that comes from no paired device gets no token of core's.

    A container reaches the internal listener, and the Mac's card door without the admin key.
    """
    inside = Browser(tools, listener=INTERNAL_PORT, host="stack-core-tools:8000")
    no_key = Browser(tools, listener=CARDS_PORT, host="127.0.0.1:42002", admin_key=False)

    for photo in (GRILL_PNG, BENCH_PNG):
        assert status_of(inside, f"/card/api/media/{photo}", **{"famstack-audience": "homer"}) == 401
        assert status_of(no_key, f"/card/api/media/{photo}") == 401
        assert status_of(no_key, f"/cards/api/media/{photo}") == 401
        assert status_of(this_mac(tools), f"/cards/api/media/{photo}") == 401
    assert status_of(phone(tools), f"/card/api/media/{BENCH_PNG}") == 200


@pytest.mark.parametrize("path", ["media/../report", "media/%2e%2e/report", "media/%252e%252e/report", "media//../find",
                                  "media/x%0a", "media/x%3faudience=homer", "media/./../people", "media"])
def test_no_spelling_of_a_photos_address_reads_anything_else(tools, path):
    assert status_of(phone(tools, person="marge"), f"/card/api/{path}") == 404


def status_of(browser: Browser, path: str, **headers: str) -> int:
    """The status a page's own read of `path` answers with, as the browser gets it."""
    return browser.client.get(path, headers={"host": browser.host, **headers}).status_code


def test_a_request_from_nobody_reads_the_shared_folder_at_most(tools):
    """A container on the internal listener that asks for Homer's own card gets the
    owner notice. Only the Mac's address reads as the admin."""
    container = Browser(tools, listener=INTERNAL_PORT, host="stack-core-tools:8000")

    assert container.opens(f"/card/{POLICY}").status == 200
    assert container.opens(f"/card/{GRILL}").status == 403
