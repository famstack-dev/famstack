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

CARDS_PORT = tools_server("access").CARDS_PORT
NOTE_ID = "bookmark-d1d1d1d1d1"
AT = "family/bookmarks/charcoal"


@pytest.fixture(scope="module")
def memory(tmp_path_factory):
    with running_memory(tmp_path_factory.mktemp("sources-named"), VAULT) as running:
        card = (f"---\ntype: bookmark\ncard_id: {NOTE_ID}\ntitle: Charcoal\ndate: \"2026-11-11\"\n---\n\n"
                "# Charcoal\n\nGrill list, tidied.\n\n## Sources\n\n> Buy charcoal.\n")
        sidecar = {"card_id": NOTE_ID, "filed_by": "marge", "made": {"model": ""}, "sources": [
            {"role": "original", "person": "marge", "time": "2026-11-11T08:30:00+00:00",
             "channel": "chat", "kind": "text", "id": "$c"}]}
        running.edited_in_forgejo({f"{AT}.md": card, f"{AT}.json": json.dumps(sidecar)},
                                  by="marge", subject="capture: Notes", committer="archivist-bot")
        yield running


def page(memory, monkeypatch, language: str):
    monkeypatch.setenv("MEMORY_CARDS_URL", memory.curator)
    monkeypatch.setenv("TIMEZONE", "UTC")
    browser = Browser(tools_server("server").app, listener=CARDS_PORT, host="127.0.0.1:42002",
                      language=language)
    found = browser.opens(f"/card/{NOTE_ID}")
    assert found.status == 200, found
    return found


@pytest.mark.parametrize("language, day, label", [("en", "11 November", "Sources"),
                                                  ("de", "11. November", "Quellen")])
def test_a_source_names_the_person_and_the_day(memory, monkeypatch, language, day, label):
    found = page(memory, monkeypatch, language)
    assert found.texts("source-sender") == [f"Marge · {day}"]
    assert "2026-11-11T08:30" not in found.body


@pytest.mark.parametrize("language, label", [("en", "Sources"), ("de", "Quellen")])
def test_the_sources_heading_is_the_small_label_in_the_pages_language(memory, monkeypatch, language, label):
    found = page(memory, monkeypatch, language)
    assert found.body.count(f">{label}</h3>") == 2   # the text's and Details'
    assert "<h2>Sources</h2>" not in found.body and ">Sources</h2>" not in found.body
