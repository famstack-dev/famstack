"""A card page names each source by person and day, and labels its Sources.

A bookmark filed from the chat keeps its sources in a sidecar: who sent it and
when. The page's Details list says "Marge · 11 November", as History says
a person and a day, not the raw id and timestamp. The `## Sources`
heading in the text follows the page's language and is the small label
Details uses, not a large heading.

Driven through the tools server's FastAPI app over memory's test instance.
"""

from __future__ import annotations

import json

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT

from .conftest import tools_server
from .dsl import Browser

# The cards are dated in 2026 (`conftest.a_day_in_2026`).
pytestmark = pytest.mark.usefixtures("a_day_in_2026")

CARDS_PORT = tools_server("access").CARDS_PORT
NOTE_ID = "bookmark-d1d1d1d1d1"
AT = "family/bookmarks/charcoal"
# Sent at 23:30 UTC: on the Berlin clock it is already the next day.
LATE_ID, LATE_AT, LATE = "bookmark-d2d2d2d2d2", "family/bookmarks/late", "2026-11-11T23:30:00+00:00"


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("sources-named"), VAULT) as running:
        card = (f"---\ntype: bookmark\ncard_id: {NOTE_ID}\ntitle: Charcoal\ndate: \"2026-11-11\"\n---\n\n"
                "# Charcoal\n\nGrill list, tidied.\n\n## Sources\n\n> Buy charcoal.\n")
        sidecar = {"card_id": NOTE_ID, "filed_by": "marge", "made": {"model": ""}, "sources": [
            {"role": "original", "person": "marge", "time": "2026-11-11T08:30:00+00:00",
             "channel": "chat", "kind": "text", "id": "$c"}]}
        late = {"role": "original", "person": "marge", "time": LATE, "channel": "chat", "kind": "text", "id": "$d"}
        running.edited_in_forgejo({f"{AT}.md": card, f"{AT}.json": json.dumps(sidecar),
                                   f"{LATE_AT}.md": card.replace(NOTE_ID, LATE_ID).replace("Charcoal", "Late"),
                                   f"{LATE_AT}.json": json.dumps({**sidecar, "card_id": LATE_ID, "sources": [late]})},
                                  by="marge", subject="capture: Notes", committer="archivist-bot")
        yield running


def page(memory, monkeypatch, language: str, *, zone: str = "UTC", card_id: str = NOTE_ID):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", zone)
    browser = Browser(tools_server("server").app, listener=CARDS_PORT, host="127.0.0.1:42002",
                      language=language)
    found = browser.opens(f"/card/{card_id}")
    assert found.status == 200, found
    return found


@pytest.mark.parametrize("language, day", [("en", "11 November"), ("de", "11. November")])
def test_a_source_names_the_person_and_the_day(memory, monkeypatch, language, day):
    found = page(memory, monkeypatch, language)
    assert found.texts("source-sender") == [f"Marge · {day}"]
    assert "2026-11-11T08:30" not in found.body


@pytest.mark.parametrize("language, label", [("en", "Sources"), ("de", "Quellen")])
def test_the_sources_heading_is_the_small_label_in_the_pages_language(memory, monkeypatch, language, label):
    found = page(memory, monkeypatch, language)
    assert found.body.count(f">{label}</h3>") == 2   # the text's and Details'
    assert "<h2>Sources</h2>" not in found.body and ">Sources</h2>" not in found.body


def test_a_source_sent_late_in_utc_is_named_by_the_pages_zone(memory, monkeypatch):
    """Given a source sent at 23:30 UTC and a page in Berlin, when the page
    opens, then the source names the Berlin day, 12 November, the day
    History gives the same message."""
    found = page(memory, monkeypatch, "en", zone="Europe/Berlin", card_id=LATE_ID)
    assert found.texts("source-sender") == ["Marge · 12 November"]


def test_a_source_with_an_unreadable_time_names_the_person_only():
    from datetime import UTC, datetime

    from memory_ui.source_line import source_html
    line = source_html({"person": "marge", "time": "last Tuesday"}, name="Marge",
                       now=datetime(2026, 11, 12, tzinfo=UTC), language="en")
    assert line == '<p class="source-sender">Marge</p>'
