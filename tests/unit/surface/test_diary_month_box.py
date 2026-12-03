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
      globalThis.window = {matchMedia: () => ({matches: false, addEventListener: () => {}})};
      globalThis.document = {querySelectorAll: q => q === ".view-newer" ? [stamp] : []};
      require(process.argv[2]);
      onClick(); const first = [open.has("open"), blurred];
      onClick(); console.log(JSON.stringify([first, [open.has("open"), blurred]]));
    """)
    shipped = Path(tools_server("memory_home.static_files").STATIC_DIR) / "aibox.js"
    ran = subprocess.run(["node", str(script), str(shipped)], capture_output=True, text=True, timeout=20)

    assert json.loads(ran.stdout) == [[True, 0], [False, 1]], ran


# ── Show all: a long text is capped on a phone ────────────────────────────────

def test_the_box_ships_a_hidden_button_with_its_two_words_and_the_whole_text():
    """Without script the whole text shows: the button is hidden and no clamp class is in the markup."""
    html = drawn(BOX, route="managed")

    assert re.search(r'<button type="button" class="view-more" hidden aria-expanded="false" aria-controls="month-box-text"'
                     r' data-more="Show all" data-less="Show less">Show all</button>', html)
    assert 'id="month-box-text"' in html and "clamped" not in html


def test_the_german_household_reads_alles_zeigen_and_weniger_zeigen():
    html = drawn(BOX, language="de", route="managed")
    assert 'data-more="Alles zeigen" data-less="Weniger zeigen">Alles zeigen</button>' in html


def test_a_box_without_a_text_has_no_button():
    assert drawn(None) .count("view-more") == 0
    assert "view-more" not in aibox.box(text=" ", label="x", stamp="y", more=("a", "b"))
    assert "view-more" not in aibox.box(text="t", label="x", stamp="y")


def test_the_label_and_the_stamp_are_unchanged_by_the_button():
    html = drawn({**BOX, "newer": 2}, route="managed")
    assert "✦ The month in short" in html and "+2 newer entries" in html


def run_show_all(tmp_path, *, phone: bool, overflows: bool, later: str = "") -> dict:
    """Runs the shipped script in node on stand-ins of the box, its text, its button and the window;
    returns what a reader sees at the start, after two taps, and after `later` (JS that changes the
    stand-ins, then calls `resize(width)` or `fontsLoaded()`)."""
    script = tmp_path / "more.js"
    script.write_text("""
      const set = () => { const s = new Set(); return {s, add: c => s.add(c), remove: c => s.delete(c),
                          toggle: (c, force) => (force === undefined ? !s.has(c) : force) ? s.add(c) : s.delete(c), contains: c => s.has(c)}; };
      let [phone, overflows] = JSON.parse(process.argv[3]);
      const text = {classList: set(), get scrollHeight() { return this.classList.s.has("clamped") && overflows ? 200 : 100; },
                    get clientHeight() { return 100; }};
      const attrs = {}; let onClick, onResize, onFonts;
      const button = {hidden: true, textContent: "Show all", dataset: {more: "Show all", less: "Show less"},
                      setAttribute: (k, v) => { attrs[k] = v; }, addEventListener: (_, f) => { onClick = f; }};
      const box = {querySelector: q => q === ".sum" ? text : button};
      const media = {get matches() { return phone; }, addEventListener: () => {}};
      globalThis.window = {innerWidth: 360, matchMedia: () => media, addEventListener: (_, f) => { onResize = f; }};
      globalThis.document = {querySelectorAll: q => q === ".view" ? [box] : [], fonts: {ready: {then: f => { onFonts = f; }}}};
      const resize = width => { window.innerWidth = width; onResize(); };
      const fontsLoaded = () => onFonts();
      require(process.argv[2]);
      const seen = () => ({clamped: text.classList.s.has("clamped"), hidden: button.hidden, label: button.textContent, expanded: attrs["aria-expanded"]});
      const out = {start: seen()};
      if (onClick) { onClick(); out.open = seen(); onClick(); out.closed = seen(); }
      """ + later + """
      console.log(JSON.stringify(out));
    """)
    shipped = Path(tools_server("memory_home.static_files").STATIC_DIR) / "aibox.js"
    ran = subprocess.run(["node", str(script), str(shipped), json.dumps([phone, overflows])], capture_output=True, text=True, timeout=20)
    return json.loads(ran.stdout)


def test_a_long_text_on_a_phone_is_capped_and_a_tap_opens_and_closes_it(tmp_path):
    seen = run_show_all(tmp_path, phone=True, overflows=True)

    assert seen["start"] == {"clamped": True, "hidden": False, "label": "Show all", "expanded": "false"}
    assert seen["open"] == {"clamped": False, "hidden": False, "label": "Show less", "expanded": "true"}
    assert seen["closed"] == seen["start"]


def test_a_text_that_fits_on_a_phone_shows_no_button(tmp_path):
    seen = run_show_all(tmp_path, phone=True, overflows=False)
    assert seen["start"]["hidden"] is True and seen["start"]["clamped"] is False


def test_a_wide_viewport_hides_nothing(tmp_path):
    seen = run_show_all(tmp_path, phone=False, overflows=True)
    assert seen["start"]["hidden"] is True and seen["start"]["clamped"] is False


def test_the_fallback_font_overflowed_but_the_loaded_font_fits_so_the_button_goes(tmp_path):
    """Case A: clamped and "Show all" at the start; when the font loads the text fits in 6 lines."""
    seen = run_show_all(tmp_path, phone=True, overflows=True, later="overflows = false; fontsLoaded(); out.fonts = seen();")

    assert seen["start"]["hidden"] is False
    assert seen["fonts"]["hidden"] is True and seen["fonts"]["clamped"] is False


def test_a_text_that_grows_past_six_lines_after_the_font_loads_gets_its_button(tmp_path):
    """Case B: no button at the start; when the font loads the text is longer than 6 lines."""
    seen = run_show_all(tmp_path, phone=True, overflows=False, later="overflows = true; fontsLoaded(); out.fonts = seen();")

    assert seen["start"]["hidden"] is True
    assert seen["fonts"] == {"clamped": True, "hidden": False, "label": "Show all", "expanded": "false"}


def test_a_resize_measures_again_and_keeps_an_opened_box_open_while_it_is_a_phone(tmp_path):
    seen = run_show_all(tmp_path, phone=True, overflows=True,
                        later="onClick(); overflows = false; resize(360); out.same = seen(); "
                              "overflows = true; resize(414); out.wider = seen(); overflows = false; resize(390); out.fits = seen();")

    assert seen["same"]["label"] == "Show less" and seen["same"]["clamped"] is False  # width unchanged: nothing re-measured
    assert seen["wider"] == {"clamped": False, "hidden": False, "label": "Show less", "expanded": "true"}
    assert seen["fits"]["hidden"] is True and seen["fits"]["clamped"] is False
