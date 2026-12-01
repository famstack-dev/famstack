"""The diary month's "month in short" box, drawn from the answer's `box`.

    {"box": {"text": "...", "written": "2026-11-26", "newer": 2}}   or None

The page is drawn from a fixture of the memory's answer, because the memory
keeps the text elsewhere: criteria 1 to 6 give `diary.sheet` the answer, as the
month page does, and read the markup the way a browser without JavaScript does.
The resting state (criterion 8) opens the real page of a memory that sends no
`box`. The box's drawing (`memory_ui.aibox`) knows no diary: the last test draws
it for a topic.
"""

from __future__ import annotations

from datetime import date
from html import unescape
import json
import re
import subprocess
from pathlib import Path

import pytest

from .conftest import tools_server
from .conftest import month_app, opens, phone, text_of  # noqa: F401  (the month page's shared world)

diary = tools_server("memory_home.diary")
aibox = tools_server("memory_ui.aibox")
Context = tools_server("memory_home.items").Context
graph_pages = tools_server("memory_home.graph_pages")

BOX = {"text": "November began with a lunch and ended with a recital.", "written": "2026-11-29", "newer": 0}


def answer(box) -> dict:
    return {"month": "2026-11", "entries": [], "months": [{"year": "2026", "count": 9, "months": [{"month": "2026-11", "count": 9}]}],
            **({} if box is ... else {"box": box})}


def drawn(box, *, language: str = "en", route: str = "", looker: str = "marge") -> str:
    context = Context(language=language, today=date(2026, 11, 29), me="", looker=looker, names={"marge": "Marge"})
    sheet = diary.sheet(answer(box), context, chat_server="simpson", media={}, route=route)[1]
    return unescape(sheet)


def test_a_kept_text_shows_with_the_day_and_the_ai_that_wrote_it():
    """Given a text with nothing newer and a managed AI, then the box sits between the months and the days."""
    html = drawn(BOX, route="managed")

    assert "✦ The month in short" in html
    assert "written by famstack's AI on 29 November" in html
    assert BOX["text"] in html
    assert html.index('class="months"') < html.index('class="view"') < html.index('class="days"')


@pytest.mark.parametrize("newer, stamp", [(2, "+2 newer entries"), (1, "+1 newer entry")])
def test_an_older_text_shows_only_the_count_and_a_tip_that_a_tap_opens(newer, stamp):
    """Given newer entries, then the stamp is the count with one line of tip, reachable by focus and tap."""
    html = drawn({**BOX, "written": "2026-11-26", "newer": newer}, route="managed")

    assert re.search(rf'class="view-newer" tabindex="0"[^>]*>{re.escape(stamp)}<span class="tip"', html)
    assert "Written 26 November · updates soon" in html
    assert "written by famstack" not in html



def test_the_familys_own_ai_server_is_named():
    assert "written by your family's AI server on 29 November" in drawn(BOX, route="external")


@pytest.mark.parametrize("box", [None, ...])
def test_no_box_draws_no_frame(box):
    """Given `box` null, or no `box` field at all, then the page has no box and opens with the days."""
    html = drawn(box, route="managed")

    assert 'class="view"' not in html
    assert 'class="days"' in html


def test_bart_reads_what_marge_reads():
    assert drawn(BOX, looker="bart") == drawn(BOX, looker="marge")


def test_the_german_household_reads_the_german_words():
    html = drawn({**BOX, "written": "2026-11-26", "newer": 2}, language="de", route="managed")
    assert "✦ Der Monat in Kürze" in html and "+2 neuere Einträge" in html and "Stand 26. November · Update folgt" in html
    assert "am 29. November von der KI von famstack geschrieben" in drawn(BOX, language="de", route="managed")
    assert "+1 neuerer Eintrag" in drawn({**BOX, "newer": 1}, language="de")


@pytest.fixture
def month_page(filled, host, monkeypatch):  # noqa: F811
    return phone(month_app(filled, monkeypatch))


def test_a_real_month_without_a_box_field_opens_with_its_first_day(month_page):
    """Resting state: the memory sends no `box`, so the page is as before."""
    page = opens(month_page, "/memory/diary")

    assert page.body.count('class="view') == 0
    assert text_of(page, "title") == "November 2026"


def test_the_box_knows_no_diary():
    html = aibox.box(text="Lisa's topic in short.", label="✦ Topic", stamp="written by AI on 3 March")

    assert "Topic" in html and "Lisa&#x27;s topic in short." in html
    assert aibox.box(text="  ", label="x", stamp="y") == ""


@pytest.mark.parametrize("odd", [{"written": "last Tuesday"}, {"written": None}, {"newer": "two"}, {"newer": [2]}])
def test_a_box_with_an_odd_day_or_count_draws_no_box_and_no_error(odd):
    """Given a text with a `written` or `newer` that is none, then the page draws no box."""
    html = drawn({**BOX, "newer": 2, **odd}, route="managed")

    assert 'class="view' not in html
    assert 'class="days"' in html


def test_a_second_tap_closes_the_tip_a_first_tap_opened(tmp_path):
    """Given the older stamp on a phone, when it is tapped twice, then the tip opens, and closes
    and the stamp loses focus. The script runs in node on a stand-in of the stamp."""
    script = tmp_path / "tap.js"
    script.write_text("""
      const open = new Set(); let blurred = 0, onClick;
      const stamp = {classList: {toggle: c => open.has(c) ? open.delete(c) : open.add(c), contains: c => open.has(c)},
                     addEventListener: (_, f) => { onClick = f; }, blur: () => { blurred++; }};
      globalThis.document = {querySelectorAll: () => [stamp]};
      require(process.argv[2]);
      onClick(); const first = [open.has("open"), blurred];
      onClick(); console.log(JSON.stringify([first, [open.has("open"), blurred]]));
    """)
    shipped = Path(tools_server("memory_home.static_files").STATIC_DIR) / "aibox.js"
    ran = subprocess.run(["node", str(script), str(shipped)], capture_output=True, text=True, timeout=20)

    assert json.loads(ran.stdout) == [[True, 0], [False, 1]], ran
