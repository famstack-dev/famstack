"""The family diary opens on the memory pages as one page per month.

    /memory/diary             the newest month with an entry
    /memory/diary/2026/11     November 2026: the head, the months, the days with their entries as rows

Driven through the tools server's FastAPI app (the Browser DSL), read the way a
browser without JavaScript reads the page. The memory is memory's test instance
(a real curator over a bare repository) holding diary cards written the way the
compile writes them; the host API is the dashboard's stand-in.

The months and the days are drawn by a module that knows no diary
(`memory_ui.timeline`). The last test gives it note cards and the cards lists'
row, to show that.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime

import pytest

from stacklets.memory.bot.diary.card import Card, files
from stacklets.memory.bot.diary.entries import Entry
from stacklets.memory.bot.diary.sources import sources_of_parts
from tests.dashboard_host import DashboardHost
from tests.memory.unit.diary_cards import with_parts
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .conftest import tools_server
from .dsl import Browser, Page

PUBLIC_PORT = tools_server("access").PUBLIC_PORT
TODAY = "2026-11-29"


def _diary(entry_id: str, *, sender: str, sent: str, on: str, title: str, body: str = "Words.") -> dict[str, str]:
    """The two files of the diary card `entry_id`, sent by `sender` at the ISO
    time `sent`, about the day `on`."""
    at = round(datetime.fromisoformat(sent).timestamp() * 1000)
    entry = with_parts(Entry(on=date.fromisoformat(on), confidence="sent", basis="", kind="text",
                             sender=sender, body=body, at=at, event_ids=[f"${entry_id}"]))
    card = Card(entry_id=entry_id, on=entry.on, kind="text", title=title, card_id=f"diary-{entry_id}",
                sources=sources_of_parts(entry.parts, media={}), confidence="sent")
    return files(card, bucket="family")


def _month(month: str, rows: list[tuple[str, str, str, str]]) -> dict[str, str]:
    """Diary cards in `month` (`2026-11`): (entry id, sender, day of the month, title)."""
    out: dict[str, str] = {}
    for entry_id, sender, day, title in rows:
        on = f"{month}-{day}"
        out |= _diary(entry_id, sender=sender, sent=f"{on}T09:00:00+01:00", on=on, title=title)
    return out


NOVEMBER = [("n1", "homer", "03", "Lunch"), ("n2", "homer", "03", "Hat"), ("n3", "bart", "09", "Skate"),
            ("n4", "marge", "12", "Pie night"), ("n5", "homer", "15", "Donuts"),
            ("n6", "marge", "20", "Tooth"), ("n7", "bart", "22", "Detention"),
            ("n8", "lisa", "25", "Chess"), ("n9", "lisa", "28", "First recital")]


def _people() -> dict[str, str]:
    return dict(PEOPLE)


def _filled() -> dict[str, str]:
    return (_people() | _month("2026-11", NOVEMBER) | _month("2026-09", [("s1", "marge", "20", "Picnic")])
            | _month("2019-06", [("y1", "marge", "04", "Old memory")]))


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    with pytest.MonkeyPatch.context() as clock, \
            running_memory(tmp_path_factory.mktemp("diary-page"), _filled(), seeded_at="2026-11-29T10:00:00") as run:
        clock.setenv("STACK_TODAY", TODAY)
        yield run


@pytest.fixture(scope="module")
def empty(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("diary-page-empty"), _people(),
                        seeded_at="2026-11-29T10:00:00") as run:
        yield run


@pytest.fixture
def host(tmp_path, monkeypatch):
    stand_in = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(stand_in.serve()))
    yield stand_in
    stand_in.close()


def _app(memory, monkeypatch):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    return tools_server("server").app


def phone(app, *, language: str = "en") -> Browser:
    return Browser(app, listener=PUBLIC_PORT, host="192.168.1.20:42000", language=language, person="marge")


def opens(browser: Browser, path: str) -> Page:
    page = browser.opens(path)
    assert page.status == 200, page
    return page


@pytest.fixture
def diary(filled, host, monkeypatch) -> Iterator[Browser]:
    yield phone(_app(filled, monkeypatch))


@pytest.fixture
def german(filled, host, monkeypatch) -> Iterator[Browser]:
    yield phone(_app(filled, monkeypatch), language="de")


@pytest.fixture
def nothing(empty, host, monkeypatch) -> Iterator[Browser]:
    yield phone(_app(empty, monkeypatch))


def text_of(page: Page, part: str) -> str:
    return " ".join(page.texts(part))


# ── 1. The head ───────────────────────────────────────────────────────────

def test_the_diary_opens_on_the_newest_month_with_its_head(diary):
    """Given November 2026 with 9 entries, when /memory/diary opens, then it shows November: the
    kicker, the title, and the entries so far with who recorded."""
    page = opens(diary, "/memory/diary")

    assert text_of(page, "kicker") == "Family diary"
    assert text_of(page, "title") == "November 2026"
    assert text_of(page, "facts") == "9 entries so far · recorded by Homer, Bart, Marge and Lisa"


def test_a_month_that_is_over_has_no_so_far(diary):
    """Given September 2026 (not the current month), then its facts leave out "so far"."""
    page = opens(diary, "/memory/diary/2026/09")

    assert text_of(page, "title") == "September 2026"
    assert text_of(page, "facts") == "1 entry · recorded by Marge"


# ── 2. The steps ──────────────────────────────────────────────────────────

def test_stepping_back_skips_the_months_without_an_entry(diary):
    """Given entries in September and November but not October, then "‹ September" steps back and
    the newest month reads "No later month"."""
    page = opens(diary, "/memory/diary/2026/11")

    steps = page.within("class", "steps")
    assert steps.links() == [("‹ September", "/memory/diary/2026/09")]
    assert "No later month ›" in steps.text


def test_the_oldest_month_has_no_earlier_month_and_steps_forward(diary):
    """Given 2019 as the oldest month, when it opens, then it reads No earlier month and steps forward to September 2026."""
    page = opens(diary, "/memory/diary/2019/06")

    steps = page.within("class", "steps")
    assert "No earlier month" in steps.text
    assert steps.links() == [("September 2026 ›", "/memory/diary/2026/09")]


# ── 3. The strip and the years ────────────────────────────────────────────

def test_the_strip_shows_the_years_twelve_months_with_the_empty_ones_dashed(diary):
    """Given entries in September and November, then the strip links those two months, marks the shown one and dashes the other ten."""
    page = opens(diary, "/memory/diary/2026/11")

    strip = page.within("class", "strip")
    assert [text for text, _ in strip.links()] == ["Sep1", "Nov9"]
    assert strip.links_marked("aria-current") == ["/memory/diary/2026/11"]
    assert strip.text.count("–") == 10


def test_the_years_line_opens_the_newest_month_of_each_year(diary):
    """Given entries in 2026 and 2019, then each year's count opens that year's newest month."""
    page = opens(diary, "/memory/diary/2026/11")

    years = page.within("class", "years")
    assert years.links() == [("2026 · 10 entries", "/memory/diary/2026/11"),
                             ("2019 · 1 entry", "/memory/diary/2019/06")]


# ── 4. The days ───────────────────────────────────────────────────────────

def test_the_days_run_oldest_first_each_entry_a_row_with_who_and_its_title(diary):
    """Given November's entries, then the days are headed by weekday and date, oldest first, each entry with its title and its sender."""
    page = opens(diary, "/memory/diary/2026/11")

    assert page.texts("day")[:3] == ["Tuesday, 3 November", "Monday, 9 November", "Thursday, 12 November"]
    assert page.texts("day")[-1] == "Saturday, 28 November"
    titles = page.links("entry-title")
    assert [text for text, _ in titles][:3] == ["Lunch", "Hat", "Skate"]
    assert ("First recital", "/card/diary-n9") in titles
    assert "Lisa" in page.texts("entry-head")[-1]


# ── 5. The empty diary ────────────────────────────────────────────────────

def test_an_empty_diary_says_how_to_start_one(nothing):
    """Given an empty diary and a chat server named simpson, when /memory/diary opens, then it says
    how to start one and the button opens the Memories room."""
    page = opens(nothing, "/memory/diary")

    assert "Memories" in page.text
    assert "There is no wrong way to use it. Press record." in page.text
    assert ("Open the Memories room", "https://matrix.to/#/%23memories:simpson") in page.links()
    assert page.texts("day") == []


def test_an_empty_diary_without_a_server_name_has_no_button(empty, monkeypatch):
    """Given an empty diary and a host that answers no server name, then the text shows and the
    button does not."""
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", "9")
    page = opens(phone(_app(empty, monkeypatch)), "/memory/diary")

    assert "There is no wrong way to use it. Press record." in page.text
    assert not any("Memories room" in text for text, _ in page.links())


# ── 6. German ─────────────────────────────────────────────────────────────

def test_the_labels_are_german_in_a_german_household(german):
    """Given the household language German, then every label of the page is German."""
    page = opens(german, "/memory/diary/2026/11")

    assert text_of(page, "kicker") == "Familientagebuch"
    assert text_of(page, "title") == "November 2026"
    assert text_of(page, "facts") == "9 Einträge bisher · aufgenommen von Homer, Bart, Marge und Lisa"
    assert page.texts("day")[0] == "Dienstag, 3. November"
    steps = page.within("class", "steps")
    assert steps.links() == [("‹ September", "/memory/diary/2026/09")]
    assert "Kein späterer Monat" in steps.text


# ── 8. The resting states ─────────────────────────────────────────────────

def test_a_month_without_an_entry_shows_the_head_and_the_months(diary):
    """Given March 2026 without an entry, then the head says so and the months still show, to step to the nearest ones."""
    page = opens(diary, "/memory/diary/2026/03")

    assert text_of(page, "title") == "March 2026"
    assert text_of(page, "facts") == "No entries"
    assert page.texts("day") == []
    assert page.within("class", "steps").links() == [("‹ June 2019", "/memory/diary/2019/06"),
                                                     ("September ›", "/memory/diary/2026/09")]
    assert page.within("class", "strip").links()


def test_a_name_that_is_no_month_is_not_found(diary):
    """Given an address that names no month, then the page is not found."""
    assert diary.opens("/memory/diary/2026/13").status == 404
    assert diary.opens("/memory/diary/twenty/26").status == 404


def test_the_memory_not_answering_shows_the_memory_pages_own_line(monkeypatch):
    """Given the memory does not answer (the suite's default is a closed port), then the page shows
    the memory pages' own line and no days."""
    monkeypatch.setenv("TIMEZONE", "UTC")
    page = phone(tools_server("server").app).opens("/memory/diary")

    assert "memory" in page.text.lower() and page.texts("day") == []


# ── 7. The timeline knows no diary ────────────────────────────────────────

def test_the_timeline_draws_note_cards_with_the_cards_lists_row():
    """Given a month of plain note cards and the cards lists' row as the entry drawing, then the
    timeline draws the days and the months, and no word of a diary is in them."""
    timeline = tools_server("memory_ui.timeline")
    items = tools_server("memory_home.items")
    context = items.Context(language="en", today=date(2026, 11, 29))
    answer = {"month": "2026-11",
              "entries": [{"id": "note-1", "type": "note", "title": "Tent", "day": "2026-11-03"},
                          {"id": "note-2", "type": "note", "title": "Tarp", "day": "2026-11-03"},
                          {"id": "note-3", "type": "note", "title": "Stove", "day": "2026-11-09"}],
              "months": [{"year": 2026, "count": 3, "months": [{"month": "2026-11", "count": 3}]}]}
    labels = timeline.Labels(nav="Months", no_earlier="No earlier month", no_later="No later month",
                             years="Years", months=("January", "February", "March", "April", "May", "June",
                                                    "July", "August", "September", "October", "November",
                                                    "December"),
                             entries=("1 entry", "{n} entries"))

    days = timeline.days(answer["entries"], heading=lambda day: f"{day:%A}, {day.day} {day:%B}",
                         draw=lambda entry: items.row(entry, context, when=""))
    nav = timeline.months_nav(answer, address=lambda month: f"/notes/{month}", labels=labels)

    assert days.count('<li class="row">') == 3
    assert "Tuesday, 3 November" in days and 'href="/card/note-3"' in days
    assert 'href="/notes/2026-11"' in nav and "diary" not in (days + nav).lower()
