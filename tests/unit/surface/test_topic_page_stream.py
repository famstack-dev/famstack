"""A topic's page is one stream of clean entries, newest first.

Marge's phone opens `/memory/topic/<id>` of fabricated topics: her own
topic "Quilt stream" (a group note with a photo, a file and a link, the
bookmark that group made, a bookmark sent alone, a note written by the AI
whose summary came with its words), a topic shared with the family, and a
topic with no card. The memory is memory's test instance with its media
store, core's tools server answers over HTTP, and the page is read the way
a browser without scripts reads it.

An entry holds what the card page holds: the card renderer's body, with no
box around a summary. The page draws the frame (who, when, title, the
people it is about, the fold, the card link), then the photos at the
column's width, then the link and file panels.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.dashboard_host import DashboardHost
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import ENTRY_MEDIA, PEOPLE, PLAY_PROGRAMME, VISIT_PHOTOS

from .conftest import A_DAY_IN_2026, tools_server
from .test_memory_graph_pages import opens, phone, sections

# The cards are dated in 2026 (`conftest.a_module_in_2026`).
pytestmark = pytest.mark.usefixtures("a_module_in_2026")

OWN, SHARED, EMPTY = "topic-stream", "topic-shared", "topic-hollow"
REPEATS, TIMER = "topic-repeats", "https://kites.example/timer"
CAPTION = "Sail cut out on the kitchen table."
BINDING, SOLO = "https://quilts.example/binding", "https://quilts.example/solo"
FILED = "2026-09-04T10:00:00Z"
AI = {"at": "2026-09-04T10:30:00Z", "model": "qwen3", "prompt_template": "abc123"}


def _source(n: int, kind: str) -> dict:
    return {"role": "original", "person": "marge", "time": FILED, "channel": "chat", "kind": kind,
            "id": f"$g{n}"}


def _note(folder: str, slug: str, title: str, day: str, text: str, quotes: list[str],
          kinds: list[str], persons: tuple[str, ...] = ("marge",)) -> dict[str, str]:
    """A note and its sidecar. `quotes` are the messages' quotes, `kinds` their kinds, in order."""
    shown = "\n\n".join(f"> {q}" for q in quotes)
    people = "".join(f"  - {p}\n" for p in persons)
    card = (f"---\ntype: note\ncard_id: note-{slug}\ntitle: {title}\ndate: \"{day}\"\n"
            f"persons:\n{people}filed_by: marge\n---\n\n# {title}\n\n{text}\n\n## Sources\n\n{shown}\n")
    side = {"card_id": f"note-{slug}", "filed_by": "marge", "made": AI,
            "sources": [_source(n, kind) for n, kind in enumerate(kinds)]}
    return {f"{folder}/notes/{slug}.md": card, f"{folder}/notes/{slug}.json": json.dumps(side)}


def _bookmark(folder: str, slug: str, title: str, day: str, url: str, capture_id: str,
              why: str = "") -> dict[str, str]:
    return {f"{folder}/bookmarks/{slug}.md": (
        f"---\ntype: bookmark\ncard_id: bookmark-{slug}\ntitle: {title}\ndate: \"{day}\"\n"
        f"persons:\n  - marge\nresource: \"{url}\"\ncapture_id: \"{capture_id}\"\n---\n\n"
        f"# {title}\n\n{why}\n")}


def _topic(folder: str, card_id: str, title: str) -> dict[str, str]:
    return {f"{folder}/topic.md": f"---\ntype: topic\ncard_id: {card_id}\ntitle: {title}\n---\n\n# {title}\n"}


def _files() -> dict[str, str]:
    today = A_DAY_IN_2026.isoformat()
    files = dict(PEOPLE)
    files |= _topic("marge/stream", OWN, "Quilt stream")
    # A group: words, a link in them, a photo and a file. The bookmark the link made
    # carries the id of the message it came from.
    files |= _note("marge/stream", "outing", "Binding corners", "2026-09-04",
                   "Binding corners, watch this.\n\n## To read\n\n- <" + BINDING + ">",
                   [f"Binding corners, watch this {BINDING}", f"![[/media/{VISIT_PHOTOS[0]}]]",
                    f"[programme.pdf](/media/{PLAY_PROGRAMME})"],
                   ["text", "image", "file"], persons=("marge", "lisa"))
    files |= _bookmark("marge/stream", "binding", "Binding corners guide", "2026-09-04", BINDING, "$g0")
    # A bookmark sent alone: its capture id is no note's message.
    files |= _bookmark("marge/stream", "solo", "Solo page", "2026-09-06", SOLO, "$alone1",
                       why="> [!summary]\n> Corners are finished with a binding clip.\n\nKept for the border.")
    files |= _note("marge/stream", "later", "Quilting plan", "2026-09-05",
                   "> [!summary]\n> Stitch in the ditch first.\n\nThe long words about the plan.",
                   ["The long words about the plan."], ["text"], persons=())
    files |= _note("marge/stream", "today", "Done today", today, "Pressed the seams.",
                   ["Pressed the seams."], ["text"])
    files |= _topic("family/shared", SHARED, "Camper van")
    files |= _note("family/shared", "awning", "Awning", "2026-09-04", "The awning needs a new strap.",
                   ["The awning needs a new strap."], ["text"])
    files |= _topic("marge/hollow", EMPTY, "Nothing yet")
    # A group whose tidied text repeats its photo's caption and holds the address of its link panel.
    files |= _topic("marge/repeats", REPEATS, "Kite building")
    files |= _note("marge/repeats", "sail", "Sail", "2026-09-04",
                   f"{CAPTION} Then the long seam.\n\nDrip line with a timer like this: {TIMER}\n\n"
                   f"Seen at https://kites.example/other too. The sail is {CAPTION[:-1]} today. "
                   f"The spare timer is {TIMER}-2.",
                   [f"![[/media/{VISIT_PHOTOS[0]}]]\n> {CAPTION}", f"Drip line with a timer like this: {TIMER}"],
                   ["image", "text"])
    files |= _bookmark("marge/repeats", "timer", "Timer guide", "2026-09-04", TIMER, "$g1")
    return files


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("topic-stream"), _files(), seeded_at="2026-09-01T10:00:00",
                        seeded_as="capture: seeded") as running:
        for path, (data, record) in ENTRY_MEDIA.items():
            running.keeps_file(path, data, **record)
        yield running


@pytest.fixture
def host(tmp_path, monkeypatch):
    stand_in = DashboardHost.in_state("services", root=tmp_path / "instance")
    monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
    monkeypatch.setenv("STACK_API_PORT", str(stand_in.serve()))
    yield stand_in
    stand_in.close()


@pytest.fixture
def tools(memory, host, monkeypatch):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    return tools_server("server").app


def marge(tools, topic, language="en"):
    return opens(phone(tools, person="marge", language=language), f"/memory/topic/{topic}")


def entry(page, card_id):
    return page.within("data-entry", card_id)


def inside(page, card_id: str) -> str:
    """The HTML of one entry above its fold: from its opening tag to the fold, or to the next entry."""
    html = page.body
    start = html.index(f'data-entry="{card_id}"')
    end = [i for i in (html.find('<details class="entry-messages"', start),
                       html.find('data-entry="', start + 1)) if i != -1]
    return html[start:min(end) if end else len(html)]


# ── One stream ────────────────────────────────────────────────────────────

def test_the_page_is_one_stream_of_notes_and_lone_bookmarks_newest_first(tools):
    """AC2: given a group note, the bookmark its link made, a bookmark sent
    alone and two more notes, then the entries are the notes and the lone
    bookmark, newest first."""
    page = marge(tools, OWN)

    assert page.attributes("entry", "data-entry") == [
        "note-today", "bookmark-solo", "note-later", "note-outing"]


def test_a_bookmark_sent_in_a_group_shows_in_the_entry_of_the_group_and_nowhere_else(tools):
    """AC2: given the bookmark the group's link made, then the page draws no
    entry or row for it and no link to its card, its chip counts only the
    bookmark sent alone, and the group's entry shows its link."""
    page = marge(tools, OWN)

    assert "bookmark-binding" not in page.attributes("entry", "data-entry")
    assert "/card/bookmark-binding" not in {href for _, href in page.links()}
    assert page.texts("topic-chip") == ["1 bookmark"]
    assert BINDING in inside(page, "note-outing")


def test_the_entries_are_the_cards_renderer_body_with_no_summary_box(tools):
    """AC3: given a note whose card has a summary callout, then its entry
    shows the summary and the words as plain text, in no framed box, and
    nothing of its Sources or its title heading again."""
    later = inside(marge(tools, OWN), "note-later")

    assert "Stitch in the ditch first." in later and "The long words about the plan." in later
    assert "callout" not in later
    assert "Sources" not in later and "<h1" not in later


def test_a_bookmark_sent_alone_reads_as_on_its_card_page(tools):
    """AC3: given a bookmark sent alone whose card has a summary callout, then
    its entry shows the summary and the words as plain text, in no framed
    box, as the bookmark's card page does."""
    solo = inside(marge(tools, OWN), "bookmark-solo")

    assert "Corners are finished with a binding clip." in solo and "Kept for the border." in solo
    assert "callout" not in solo and "[!summary]" not in solo


def test_an_entry_names_the_people_it_is_about_in_one_quiet_line(tools):
    """AC3: given a note about Marge and Lisa, then its frame has an "About"
    line naming both; a note about nobody has none."""
    page = marge(tools, OWN)

    about = entry(page, "note-outing").texts("entry-about")
    assert len(about) == 1 and "Marge" in about[0] and "Lisa" in about[0]
    assert entry(page, "note-later").texts("entry-about") == []


def test_the_about_line_is_german_in_german(tools):
    page = marge(tools, OWN, language="de")

    assert entry(page, "note-outing").texts("entry-about")[0].startswith("Über")


# ── Photos, then panels ───────────────────────────────────────────────────

def test_photos_come_after_the_text_and_before_the_link_and_file_panels(tools):
    """AC4: given the group's photo, link and file, then its entry shows the
    text, then the photo, then the link panel, then the file panel."""
    html = inside(marge(tools, OWN), "note-outing")

    text, photos = html.index("Binding corners, watch this."), html.index('class="entry-photos"')
    link, doc = html.index(BINDING, photos), html.index("doc-target")
    assert text < photos < link < doc
    assert "To read" not in html[:photos], "the link list is drawn as panels, not as a heading above the photo"


def test_the_photos_of_an_entry_take_the_whole_column(tools):
    """AC4: given an entry with photos, then the page loads the sheet whose rule
    lifts the mosaic's width cap for the photos of an entry, and the arrow
    stays inside the column."""
    browser = phone(tools, person="marge")
    page = opens(browser, f"/memory/topic/{OWN}")
    assert "/memory/static/entry.css" in page.body
    css = re.sub(r"/\*.*?\*/", "", browser.client.get("/memory/static/entry.css",
                                                       headers={"host": browser.host}).text, flags=re.S)
    rules = {sel.strip(): body for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)}

    assert "max-width: none" in rules[".entry-photos .mosaic-wrap"]
    assert re.search(r"right:\s*[0-9.]+rem", rules[".entry-photos .mosaic-wrap > .nav.next"])


def test_an_entry_without_photos_draws_no_photo_block(tools):
    """Edge, none: a note with no photo has no photo block."""
    assert "entry-photos" not in inside(marge(tools, OWN), "note-later")


# ── Panels ────────────────────────────────────────────────────────────────

def test_a_link_panel_shows_the_bookmarks_title_with_the_address_below_it(tools):
    """AC5: given the group's link, then its panel shows the title of the
    bookmark it made, then the address; a bookmark sent alone is a panel too."""
    page = marge(tools, OWN)

    assert entry(page, "note-outing").texts("bt-title") == ["Binding corners guide"]
    assert entry(page, "note-outing").texts("bt-address")[0].startswith("quilts.example/binding")
    assert entry(page, "bookmark-solo").texts("bt-title") == ["Solo page"]
    assert "Kept for the border." in entry(page, "bookmark-solo").texts("entry-text")[0]
    html = inside(page, "note-outing")
    assert html.index("bt-title") < html.index("bt-address")


def test_a_file_is_a_panel_with_the_document_icon_its_name_kind_and_size(tools):
    """AC6: given the group's PDF, then a panel reads "Open the document",
    the file's name without its ending, then its kind and size, and links the file."""
    page = marge(tools, OWN)
    doc = entry(page, "note-outing")

    assert doc.texts("bt-label")[-1] == "Open the document"
    assert doc.texts("doc-target") != [] and doc.texts("bt-icon") != []
    assert doc.texts("bt-site") == ["programme"]
    kind, size = doc.texts("bt-address")[-1].split(" · ")
    assert kind == "PDF" and size.endswith("KB")
    assert any(href.endswith("PlayProgrammeEvent.pdf") for _, href in doc.links("doc-target"))
    assert doc.texts("filerow") == [] and doc.texts("inlinebtn") == []


def test_the_file_panel_is_german_in_german(tools):
    page = marge(tools, OWN, language="de")

    assert entry(page, "note-outing").texts("bt-label")[-1] == "Dokument öffnen"


# ── The head ──────────────────────────────────────────────────────────────

def test_in_an_own_topic_the_head_writes_the_date_out_then_the_ai_mark(tools):
    """AC7: given an own topic, then each head shows the date as the diary's
    day headings do, "Today" for today, and the ✦ after it, with no avatar
    and no name."""
    page = marge(tools, OWN)
    first = inside(page, "note-outing")

    said = entry(page, "note-outing").texts("entry-date")[0]
    assert "Friday" in said and "4" in said and "September" in said and "Today" not in said
    assert first.index("entry-date") < first.index("ai-mark")
    assert "Today" in entry(page, "note-today").texts("entry-date")[0]
    assert entry(page, "note-outing").texts("entry-who") == []
    assert entry(page, "note-outing").attributes("avatar", "data-tone") == []


def test_in_a_shared_topic_the_head_keeps_avatar_name_and_short_date(tools):
    """AC7: given a topic of the family's, then the head is as before."""
    page = marge(tools, SHARED)
    awning = entry(page, "note-awning")

    assert awning.texts("entry-who") == ["Marge"]
    assert awning.texts("entry-date") == ["4 September"]
    assert awning.attributes("avatar", "data-tone") != []


def test_the_own_topic_date_is_german_in_german(tools):
    said = entry(marge(tools, OWN, language="de"), "note-outing").texts("entry-date")[0]

    assert "Freitag" in said and "September" in said
    assert "Heute" in entry(marge(tools, OWN, language="de"), "note-today").texts("entry-date")[0]


def test_the_own_topic_date_names_the_weekday_of_the_day(tools):
    """Edge: the weekday matches the date, not the day it is today."""
    today = A_DAY_IN_2026.strftime("%A")
    said = entry(marge(tools, OWN), "note-today").texts("entry-date")[0]

    assert said.startswith("Today") and today in said


# ── Sections with nothing to show ─────────────────────────────────────────

def test_a_topic_draws_no_section_for_what_it_does_not_have(tools):
    """AC8: given a topic with nothing dated ahead, no open list and nothing
    changed lately, then the page has no "Up next", "Lists" or "Recent"
    section and no empty rail."""
    page = marge(tools, OWN)

    assert {"up_next", "lists", "recent"}.isdisjoint(sections(page))
    assert page.texts("topic-rail") == [] and "topic-rail" not in page.body


# ── The key line and the mark's words ────────────────────────────────────

def test_the_key_line_is_gone_from_the_head(tools):
    """AC9: given a topic with an entry the AI wrote, then its head has no key line."""
    page = marge(tools, OWN)

    assert page.texts("key") == [] and "AI summarised" not in page.text


# ── Resting state ─────────────────────────────────────────────────────────

def test_a_topic_with_no_card_shows_the_empty_state(tools):
    """Given a topic with no card, then the page shows its empty state: no
    entry, no stream, no section."""
    page = marge(tools, EMPTY)

    assert page.attributes("entry", "data-entry") == []
    assert "entries" not in sections(page)
    assert page.texts("title") == ["Nothing yet"]


# ── Repeats ───────────────────────────────────────────────────────────────

def test_a_caption_and_a_link_show_once_in_an_entry(tools):
    """Given a tidied text that holds the photo's caption and the address of
    a link panel, then the caption shows once, under the photo, and the
    address shows once, in the panel; the words around them stay."""
    html = inside(marge(tools, REPEATS), "note-sail")

    assert html.count(CAPTION) == 1 and html.index(CAPTION) > html.index('class="entry-photos"')
    assert html.count(TIMER) - html.count(f"{TIMER}-2") == 1
    assert html.index(f'{TIMER}"') > html.index('class="entry-photos"')
    assert "Drip line with a timer like this" in html and "Then the long seam." in html


def test_an_address_without_a_panel_and_part_of_a_sentence_stay_in_the_text(tools):
    """Edge: an address with no panel stays in the text, and so does a caption
    that is only part of a longer sentence."""
    html = inside(marge(tools, REPEATS), "note-sail")

    assert "https://kites.example/other" in html
    assert "The sail is Sail cut out on the kitchen table today." in html


def test_an_address_that_starts_with_a_panel_address_stays_whole(tools):
    """Edge: a panel's address that is the start of a longer address in the
    text takes nothing from the longer one."""
    html = inside(marge(tools, REPEATS), "note-sail")

    assert f"The spare timer is {TIMER}-2." in html
