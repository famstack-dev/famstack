"""A tag opens a page with every card that has it.

A card's page shows its tags as chips. A tag that names a topic card opens
the topic's page. Any other tag opens its own page:

    #jazz      -> /memory/tag/jazz        every card tagged `jazz`, newest first
    #Medical   -> /memory/tag/medical     also a card tagged `Gesundheit`

The page reads tags as a writer does (`stack.tags.tag_for`). A tag which that
rule cannot read (`2026`) is compared as it is written. The title is the
tag's label in the household's language.

A tag that no card of the device has gives the "not found" page of an
unknown tag. The page thus tells nothing about another person's own folder.

Driven through the tools server's FastAPI app (the Browser DSL), which reads
the page as a browser without JavaScript does. The memory is memory's test
instance: a real curator over a bare repository, which core reaches over
HTTP on localhost. The host API is the dashboard's stand-in.
"""

from __future__ import annotations

import pytest

from tests.dashboard_host import DashboardHost
from tests.memory.unit.instance import TOKEN, curator_serving, running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .conftest import tools_server
from .dsl import Browser, Page

PUBLIC_PORT = tools_server("access").PUBLIC_PORT

LESSON, CONCERT, RECORDS = "note-1b2c3d4e5f", "note-2c3d4e5f6a", "bookmark-3d4e5f6a7b"
CLUB = "note-4e5f6a7b8c"              # says "jazz" in its text only
CHECKUP, VACCINE = "note-5f6a7b8c9d", "note-6a7b8c9d0e"
SURPRISE = "note-7b8c9d0e1f"          # in Homer's own folder
PLAN = "note-8c9d0e1f2a"
MANY = 41


def card(card_id: str, title: str, day: str, *tags: str, text: str = "") -> str:
    """A family card as its writer files it. Its type is the first word of its id."""
    listed = "".join(f'  - "{t}"\n' for t in tags)
    return (f"---\ntype: {card_id.partition('-')[0]}\ncard_id: {card_id}\ntitle: {title}\n"
            f"date: \"{day}\"\npersons:\n  - marge\n" + (f"tags:\n{listed}" if tags else "")
            + f"---\n\n# {title}\n\n{text}\n")


CARDS = {
    **PEOPLE,
    "family/notes/lesson.md": card(LESSON, "Saxophone lesson", "2026-11-01", "jazz"),
    "family/bookmarks/records.md": card(RECORDS, "Bleeding Gums Murphy", "2026-11-02", "jazz"),
    "family/notes/concert.md": card(CONCERT, "Concert in the park", "2026-11-03", "jazz"),
    "family/notes/club.md": card(CLUB, "An evening out", "2026-11-04", text="We heard jazz at the club."),
    "family/notes/checkup.md": card(CHECKUP, "Checkup with the doctor", "2026-10-01", "medical"),
    "family/notes/vaccine.md": card(VACCINE, "Flu vaccine", "2026-10-02", "Gesundheit"),
    "family/notes/plan.md": card(PLAN, "Plans", "2026-10-03", "2026", "trips/lake", "Person: Marge", "50% off?"),
    "homer/notes/surprise.md": card(SURPRISE, "Surprise party", "2026-10-04", "surprise", "jazz"),
    **{f"family/notes/garden-{n:02d}.md": card(f"note-garden{n:02d}", f"Bed {n}", f"2026-0{8 + n // 30}-{1 + n % 30:02d}",
                                               "garden")
       for n in range(MANY)},
}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("tag-page"), CARDS) as running:
        yield running


@pytest.fixture
def tools(memory, tmp_path, monkeypatch):
    """Core's tools server, reaching the memory's curator, in UTC."""
    host = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(host.serve()))
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    yield tools_server("server").app
    host.close()


def phone(app, person: str = "marge", language: str = "en") -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", language=language, person=person)


def opens(browser: Browser, path: str) -> Page:
    page = browser.opens(path)
    assert page.status == 200, page
    return page


def listed(page: Page) -> list[str]:
    """The ids of the cards the page lists, in page order."""
    return [href.removeprefix("/card/") for _, href in page.within("data-section", "cards").links()
            if href.startswith("/card/")]


def follows(browser: Browser, card_id: str, tag: str) -> Page:
    """The page the chip `tag` of the card `card_id` opens."""
    return opens(browser, dict(opens(browser, f"/card/{card_id}").links("chip"))[tag])


# ── The cards of a tag ────────────────────────────────────────────────────

def test_a_tag_opens_every_card_that_has_it_newest_first(tools):
    """Given three cards tagged "jazz", when Marge taps `#jazz` then the page
    lists all three with the newest first. A note that says "jazz" only in
    its text is not there."""
    page = follows(phone(tools), LESSON, "#jazz")

    assert page.texts("title") == ["jazz"]
    assert page.texts("count-line") == ["3 cards"]
    assert listed(page) == [CONCERT, RECORDS, LESSON]
    assert "/memory/person/marge" in {href for _, href in page.within("data-section", "links").links()}


@pytest.mark.parametrize("address", ["medical", "Gesundheit", "Medical"])
def test_a_topics_id_and_its_labels_are_one_tag(tools, address):
    """Given one card tagged `medical` and one tagged `Gesundheit`, then the
    page of either lists both cards."""
    page = opens(phone(tools), f"/memory/tag/{address}")

    assert listed(page) == [VACCINE, CHECKUP]
    assert page.texts("title") == ["Medical"]


@pytest.mark.parametrize("tag", ["2026", "trips/lake", "50% off?"])
def test_a_tag_the_rule_cannot_read_opens_its_cards(tools, tag):
    """Given a tag that `tag_for` cannot read, then its chip opens the card
    that has it. A slash, a "%" and a "?" in a tag do not break its address."""
    page = follows(phone(tools), PLAN, f"#{tag}")

    assert page.texts("title") == [tag]
    assert listed(page) == [PLAN]


def test_a_long_list_offers_the_older_cards(tools):
    """Given 41 cards with one tag, then the page counts 41 and lists 40.
    "Older" opens the page of the last one."""
    marge = phone(tools)
    first = opens(marge, "/memory/tag/garden")
    [(_, older)] = first.links("pager-older")

    assert first.texts("count-line") == [f"{MANY} cards"]
    assert len(listed(first)) == 40
    assert older == "/memory/tag/garden?part=2"
    assert listed(opens(marge, older)) == ["note-garden00"]


# ── Not found ─────────────────────────────────────────────────────────────

def test_a_tag_only_on_homers_own_card_is_an_unknown_tag_for_marge(tools):
    """Given a tag that only Homer's own card has, then his phone lists the
    card. Marge's phone gets the page of an unknown tag, byte for byte."""
    marge = phone(tools, "marge")
    hidden, unknown = marge.opens("/memory/tag/surprise"), marge.opens("/memory/tag/no-such-tag")

    assert listed(opens(phone(tools, "homer"), "/memory/tag/surprise")) == [SURPRISE]
    assert (hidden.status, hidden.body) == (404, unknown.body)


def test_a_tags_count_has_only_cards_the_device_may_read(tools):
    """Given Homer's own card tagged "jazz" beside the family's three, then
    his page counts four and Marge's three."""
    assert opens(phone(tools, "homer"), "/memory/tag/jazz").texts("count-line") == ["4 cards"]
    marge = opens(phone(tools, "marge"), "/memory/tag/jazz")

    assert marge.texts("count-line") == ["3 cards"]
    assert SURPRISE not in marge.body


@pytest.mark.parametrize("path", ["Person:%20Marge", "person:marge", "", "jazz?part=2"])
def test_an_address_that_names_no_tag_is_not_found(tools, path):
    """Given a card with an older `Person:` tag, then the address of that tag
    is the page of an unknown tag. An empty tag and a part past the list
    are the same page."""
    marge = phone(tools)
    page, unknown = marge.opens(f"/memory/tag/{path}"), marge.opens("/memory/tag/no-such-tag")

    assert (page.status, page.body) == (404, unknown.body)


# ── German ────────────────────────────────────────────────────────────────

def test_the_title_is_the_label_in_the_households_language(memory, tools, monkeypatch):
    """Given a German household, then the page of `medical` has the title
    "Gesundheit". The chip on the card says the same, also on an English phone."""
    with curator_serving(memory.store, TOKEN, language="de") as german:
        monkeypatch.setenv("MEMORY_CARDS_URL", german)
        page = follows(phone(tools), CHECKUP, "#Gesundheit")

    assert page.texts("title") == ["Gesundheit"]
    assert listed(page) == [VACCINE, CHECKUP]


def test_on_a_german_phone_the_page_is_german(tools):
    english, german = (opens(phone(tools, language=code), "/memory/tag/jazz") for code in ("en", "de"))

    assert english.texts("count-line") != german.texts("count-line")
    assert english.texts("kicker") != german.texts("kicker")
