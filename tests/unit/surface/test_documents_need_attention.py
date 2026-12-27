"""The documents page shows first the documents that ask the family to act.

The section "Needs attention" is above the newest documents. It holds the
payment reminders and the letters that an open to-do on a list came from:

    Overdue        Sign Bart's trip form      Field trip form · Letter
    5 January      Pay Dr. Wolfe              Check-up · Invoice
    Friday         Springfield Water          Payment Reminder

Only documents of the last 56 days are there. A ticked to-do takes its
letter out, because the to-do was what it asked for. A payment reminder
stays, because it asks by its kind. With nothing to do, the section is not
there. A document in another person's own folder is
neither shown nor counted.

Driven through the tools server's FastAPI app (the Browser DSL), read the
way a browser without JavaScript reads the page. The memory is memory's
test instance: a real curator over a bare repository, which core reaches
over HTTP on localhost. The host API is the dashboard's stand-in.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.dashboard_host import DashboardHost
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .conftest import tools_server
from .dsl import Browser, Page

PUBLIC_PORT = tools_server("access").PUBLIC_PORT


def day(offset: int) -> str:
    """The ISO day `offset` days from today, in UTC as the test instance counts."""
    return (datetime.now(UTC).date() + timedelta(days=offset)).isoformat()


def as_a_date(offset: int) -> str:
    """The day `offset` days from today as the page writes a date: "5 January",
    with the year when it is not this year."""
    today = datetime.now(UTC).date()
    then = today + timedelta(days=offset)
    return f"{then.day} {then:%B}" + (f" {then.year}" if then.year != today.year else "")


def document(name: str, title: str, kind: str, dated: int | None, *, bucket: str = "family") -> dict[str, str]:
    """A document card `document-<name>`, dated `dated` days from today, or without a date."""
    date = f'date: "{day(dated)}"\n' if dated is not None else ""
    return {f"{bucket}/documents/{name}.md": (
        f"---\ntype: document\ncard_id: document-{name}\ntitle: {title}\n{date}"
        f"correspondent: Springfield\ndocument_type: {kind}\npersons:\n  - homer\n---\n\n# {title}\n")}


def todo(text: str, name: str, due: int | None = None, *, done: bool = False) -> str:
    """A line of the family's list: a to-do that came from the document `name`."""
    return (f"- [{'x' if done else ' '}] {text} [Letter](../documents/{name}.md)"
            + (f" 📅 {day(due)}" if due is not None else "") + "\n")


def the_list(*lines: str) -> dict[str, str]:
    return {"family/lists/todo.md": "---\ntype: list\ncard_id: list-todo\ntitle: To do\n---\n\n" + "".join(lines)}


UNDATED = document("undated", "Undated reminder", "Payment Reminder", None)
CARDS = {
    **PEOPLE,
    **document("water", "Springfield Water", "Payment Reminder", -7),
    **document("power", "Springfield Power", "Mahnung", -30),
    **document("trip", "Field trip form", "Letter", -3),
    **document("dentist", "Check-up", "Invoice", -10),
    **document("choir", "Choir", "Letter", -2),
    **document("edge", "Eight weeks ago", "Letter", -56),
    **document("old", "Too long ago", "Letter", -57),
    **document("settled", "Settled bill", "Invoice", -4),
    **document("receipt", "Groceries", "Receipt", -1),
    **document("bowling", "Bowling debts", "Payment Reminder", -5, bucket="homer"),
    **UNDATED,
    **the_list(todo("Buy a packed lunch", "trip", 9), todo("Sign Bart's trip form", "trip", -1),
               todo("Pay Dr. Wolfe", "dentist", 12), todo("Pick a song", "choir"),
               todo("Return the form", "edge"), todo("Answer the letter", "old", 3),
               todo("Pay the bill", "settled", 2, done=True), "- [ ] Milk\n"),
}


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    """The Simpsons' memory, filed long ago. The undated reminder was edited today."""
    with running_memory(tmp_path_factory.mktemp("attention"), CARDS, seeded_at=f"{day(-90)}T10:00:00") as running:
        running.edited_in_forgejo({path: text + "\nEdited.\n" for path, text in UNDATED.items()})
        yield running


@pytest.fixture
def documents_page(tmp_path, monkeypatch):
    """Opens a page over a memory, as a paired phone: `documents_page(memory, person="homer")`."""
    host = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(host.serve()))
    monkeypatch.setenv("TIMEZONE", "UTC")

    def opens(memory, path: str = "/memory/documents", *, person: str = "marge", language: str = "en") -> Page:
        monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
        page = Browser(tools_server("server").app, listener=PUBLIC_PORT, host="192.168.1.20:42000",
                       person=person, language=language).opens(path)
        assert page.status == 200, page
        return page

    yield opens
    host.close()


def attention(page: Page) -> Page:
    return page.within("data-section", "attention")


def rows(page: Page) -> list[tuple[str, str, str]]:
    """The section's rows: (the text, the card it opens, the quiet line)."""
    part = attention(page)
    return [(text, href.removeprefix("/card/document-"), quiet)
            for (text, href), quiet in zip(part.links("change-line"), part.texts("fl-meta"), strict=True)]


# ── What is in the section ────────────────────────────────────────────────

def test_the_page_starts_with_what_asks_the_family_to_act(memory, documents_page):
    """Given reminders in two languages and letters with open to-dos, then
    each is there once. They are above the newest documents. The soonest due day
    is first. Those without one follow, newest first. A to-do shows its text
    and opens its letter.

    A letter of 57 days ago is not there, nor is a letter whose to-do is
    ticked. An undated reminder filed 90 days ago is not there either,
    although someone edited it today."""
    page = documents_page(memory)

    assert rows(page) == [
        ("Sign Bart's trip form", "trip", "Field trip form · Letter"),
        ("Pay Dr. Wolfe", "dentist", "Check-up · Invoice"),
        ("Pick a song", "choir", "Choir · Letter"),
        ("Springfield Water", "water", "Payment Reminder"),
        ("Springfield Power", "power", "Mahnung"),
        ("Return the form", "edge", "Eight weeks ago · Letter"),
    ]
    assert attention(page).texts("fl-count") == ["6"]
    assert page.attributes("section", "data-section")[:2] == ["attention", "documents"]


def test_a_reminder_in_homers_own_folder_is_his_alone(memory, documents_page):
    """Given a reminder in Homer's own folder, then his page shows and
    counts it. Marge's page does neither."""
    homers, marges = (documents_page(memory, person=who) for who in ("homer", "marge"))

    assert "bowling" in [name for _, name, _ in rows(homers)]
    assert "bowling" not in [name for _, name, _ in rows(marges)]
    assert (attention(homers).texts("fl-count"), attention(marges).texts("fl-count")) == (["7"], ["6"])


def test_an_undated_reminder_counts_from_the_day_it_was_filed(memory, documents_page, tmp_path):
    """Given an undated reminder filed today, then it is there. Its day is today."""
    with running_memory(tmp_path / "memory", {**PEOPLE, **UNDATED}) as fresh:
        page = documents_page(fresh)

    assert [name for _, name, _ in rows(page)] == ["undated"]
    assert attention(page).texts("fl-date") == ["today"]


def test_the_date_column_shows_the_due_day_else_the_documents_own(memory, documents_page):
    """Given a to-do due in 12 days from an invoice of 10 days ago, then its
    row shows the due day. A reminder without a to-do shows its own day, and
    so does a letter whose to-do has no due day."""
    part = attention(documents_page(memory))
    shown = dict(zip([text for text, _ in part.links("change-line")], part.texts("fl-date"), strict=True))

    assert shown["Pay Dr. Wolfe"] == as_a_date(12)
    assert shown["Springfield Water"] == as_a_date(-7)
    assert shown["Return the form"] == as_a_date(-56)


@pytest.mark.parametrize("language, title, late", [("en", "Needs attention", "Overdue"),
                                                   ("de", "Zu erledigen", "Überfällig")])
def test_a_passed_due_day_reads_overdue(memory, documents_page, language, title, late):
    """Given a to-do due yesterday, then its row says so in the household's
    language and is marked. Every other row shows a day without the mark."""
    part = attention(documents_page(memory, language=language))

    assert part.texts("section-title") == [title]
    assert part.texts("overdue") == [late]
    assert part.texts("fl-date")[0] == late
    assert all(part.texts("fl-date"))


# ── When it is not there ──────────────────────────────────────────────────

def test_ticking_the_to_do_takes_the_letter_out(documents_page, tmp_path):
    """Given one letter with one open to-do, when the family ticks it.
    Then the section is gone. The letter stays among the newest documents."""
    letter = document("trip", "Field trip form", "Letter", -3)
    with running_memory(tmp_path / "memory", {**PEOPLE, **letter, **the_list(todo("Sign", "trip", 2))}) as memory:
        before = documents_page(memory)
        memory.edited_in_forgejo(the_list(todo("Sign", "trip", 2, done=True)))
        after = documents_page(memory)

    assert [name for _, name, _ in rows(before)] == ["trip"]
    assert "attention" not in after.attributes("section", "data-section")
    assert after.within("data-section", "documents").links("change-line") == [("Field trip form", "/card/document-trip")]


def test_a_reminder_stays_when_its_to_do_is_ticked(documents_page, tmp_path):
    """Given a payment reminder with one to-do, when the family ticks it.
    Then the reminder is still there, because it asks by its kind. It shows
    its own title and day."""
    reminder = document("water", "Springfield Water", "Payment Reminder", -7)
    with running_memory(tmp_path / "memory",
                        {**PEOPLE, **reminder, **the_list(todo("Pay the water", "water", 2))}) as memory:
        before = documents_page(memory)
        memory.edited_in_forgejo(the_list(todo("Pay the water", "water", 2, done=True)))
        after = documents_page(memory)

    assert rows(before) == [("Pay the water", "water", "Springfield Water · Payment Reminder")]
    assert rows(after) == [("Springfield Water", "water", "Payment Reminder")]
    assert attention(after).texts("fl-date") == [as_a_date(-7)]


def test_the_page_of_one_kind_has_no_such_section(memory, documents_page):
    """Given letters with open to-dos, then the page of the letters has no such section."""
    page = documents_page(memory, "/memory/documents/Letter")

    assert "attention" not in page.attributes("section", "data-section")


# ── More than fit ─────────────────────────────────────────────────────────

def test_more_than_twenty_show_the_first_and_say_how_many(documents_page, tmp_path):
    """Given 21 reminders, then the newest 20 are rows and the heading counts
    21. A line under the rows says how many are shown."""
    many = {k: v for n in range(21) for k, v in document(f"r{n:02}", f"Reminder {n}", "Mahnung", -n).items()}
    with running_memory(tmp_path / "memory", {**PEOPLE, **many}) as memory:
        english, german = (attention(documents_page(memory, language=code)) for code in ("en", "de"))

    assert [href for _, href in english.links("change-line")] == [f"/card/document-r{n:02}" for n in range(20)]
    assert english.texts("fl-count") == ["21"]
    assert (english.texts("empty-text"), german.texts("empty-text")) == (["20 of 21"], ["20 von 21"])
