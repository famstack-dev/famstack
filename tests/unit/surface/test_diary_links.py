"""The family diary is one tap away on the memory pages, and a diary card leads back to its month.

    side menu         "Diary" right after "The family", opening /memory/diary
    month page        that menu link is the page shown
    a diary card      "In the diary: November 2026 ›" to /memory/diary/2026/11#<card id>,
                      in place of "Read it in the wiki"

Driven through the tools server's FastAPI app (the Browser DSL), read the way a browser
without JavaScript reads the page, over memory's test instance holding diary cards.
"""

# ruff: noqa: F811  (a fixture imported from the month page tests is used as a parameter)
from __future__ import annotations

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .dsl import Browser
from .test_diary_month_page import NOVEMBER, _month, _people, opens, phone, _app
from .test_diary_month_page import host as month_host  # noqa: F401

TODAY = "2026-11-29"
ENTRY = "diary-n1"
GRILL = "document-3f9a0c1b2d"
UNDATED = "diary-undated1"
# A diary card a person wrote by hand, with no `date`: it has no month to lead to.
UNDATED_CARD = {"family/diary/entries/undated.md": (
    f"---\ntype: diary\ncard_id: {UNDATED}\ntitle: Found in a drawer\n---\n\n# Found in a drawer\n\nWords.\n")}


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    with pytest.MonkeyPatch.context() as clock, \
            running_memory(tmp_path_factory.mktemp("diary-links"), VAULT | _month("2026-11", NOVEMBER) | UNDATED_CARD,
                           seeded_at="2026-11-29T10:00:00") as run:
        clock.setenv("STACK_TODAY", TODAY)
        yield run


@pytest.fixture(scope="module")
def empty(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("diary-links-empty"), _people(),
                        seeded_at="2026-11-29T10:00:00") as run:
        yield run


@pytest.fixture
def diary(filled, month_host, monkeypatch) -> Browser:
    return phone(_app(filled, monkeypatch))


@pytest.fixture
def german(filled, month_host, monkeypatch) -> Browser:
    return phone(_app(filled, monkeypatch), language="de")


@pytest.fixture
def blank(empty, month_host, monkeypatch) -> Browser:
    return phone(_app(empty, monkeypatch))


def menu_links(page) -> list[tuple[str, str]]:
    return page.links("memory-menu")


def test_the_menu_lists_the_diary_right_after_the_family(diary):
    """Given any memory page, then the menu shows "Diary" right after "The family"."""
    links = menu_links(opens(diary, "/memory/family"))
    names = [text for text, _ in links]

    assert names[names.index("The family") + 1].startswith("Diary")
    assert ("Diary", "/memory/diary") in [(t.rstrip("0123456789 "), h) for t, h in links]


def test_the_month_page_marks_the_diary_as_shown(diary):
    """Given the month page, then "Diary" in the menu is the page shown."""
    page = opens(diary, "/memory/diary/2026/11")

    assert page.within("class", "memory-menu").links_marked("aria-current") == ["/memory/diary"]


def test_the_diary_card_links_back_to_its_month(diary):
    """Given a diary card's page, then it reads "In the diary: November 2026 ›" and not the wiki."""
    page = opens(diary, f"/card/{ENTRY}")
    links = page.links("diary-line")

    assert links == [("In the diary: November 2026 ›", f"/memory/diary/2026/11#{ENTRY}")]
    assert "Read it in the wiki" not in page.text


def test_german_reads_tagebuch_and_the_german_month(german):
    page = opens(german, f"/card/{ENTRY}")

    assert ("Tagebuch", "/memory/diary") in [(t.rstrip("0123456789 "), h) for t, h in menu_links(page)]
    assert page.links("diary-line")[0][0] == "Im Tagebuch: November 2026 ›"


def test_an_empty_diary_keeps_its_menu_link(blank):
    page = opens(blank, "/memory/family")

    assert "/memory/diary" in [h for _, h in menu_links(page)]


def test_another_card_is_unchanged_and_the_menu_has_one_way_into_the_diary(diary):
    """Given a card that is no diary card, then its page has no diary line,
    and the menu leads to the diary once: "Diary", the month page. The plain
    list keeps its address but has no menu link."""
    page = opens(diary, f"/card/{GRILL}")

    assert page.links("diary-line") == []
    assert [h for _, h in menu_links(page) if "diary" in h] == ["/memory/diary"]
    assert opens(diary, "/memory/kind/diary").status == 200


def test_a_diary_card_without_a_date_shows_no_diary_line(diary):
    """Given a diary card with no date, when its page opens, then it has no "In the diary" line."""
    page = opens(diary, f"/card/{UNDATED}")

    assert page.links("diary-line") == []
    assert "In the diary" not in page.text
