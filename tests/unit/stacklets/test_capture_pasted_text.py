"""A markdown text pasted into a capture room keeps its headings in the card's text.

The tests drive the capture pipeline with a scripted model answer, then the
correction path (`stack.filing.correction.note`) for a rebuild, and read the
card as the mirror renders it. The check itself is `stack.filing.clean_words`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "lib"))
sys.path.insert(0, str(_REPO_ROOT))

from stack.cards.events import Correction  # noqa: E402
from stack.filing.clean_words import kept  # noqa: E402
from stack.filing.correction.note import _text_after  # noqa: E402
from stack.filing.refile import Rebuild  # noqa: E402
from tests.capture_mirror import FakeMirror  # noqa: E402
from tests.unit.stacklets.test_capture_pipeline import (  # noqa: E402
    FakeClassifier, FakeExtractor, _pipeline, _source,
)
from stacklets.docs.bot.vault_entry import render_note  # noqa: E402
from stack.card_render import render_file  # noqa: E402

_DAYS = "".join(f"| Day {n} | Place {n} | Plan for the day, the people and the food. |\n" for n in range(1, 11))
PASTED = (
    "# Trip plan\n\nWe leave on Friday morning. The family drives to the coast and stays "
    "three nights in a small house near the beach. Bring warm clothes, because the "
    "evenings are cold, and a card game for the car.\n\n"
    "## Packing\n\n- Towels for everyone\n- Sunscreen and hats\n- Board games and books\n"
    "- Snacks for the drive\n- Rain jackets\n\n"
    "| Day | Place | Plan |\n|---|---|---|\n" + _DAYS
)
TIDIED = PASTED.replace("We leave on Friday morning.", "We leave early on Friday.")
ANSWER = {"title": "Trip plan", "tags": ["trip"], "persons": ["Homer"],
          "summary": "s", "facts": [], "action_items": []}


def test_the_pasted_text_is_about_the_size_of_the_cards_case():
    assert 1000 < len(PASTED) < 2000


async def _filed(words: str, clean: str) -> str:
    mirror = FakeMirror()
    await _pipeline(
        mirror=mirror, classifier=FakeClassifier(payload={**ANSWER, "clean": clean}),
        text_extractor=FakeExtractor(_source(text=words)),
    ).capture_text(text=words, sender_mxid="@marge:s")
    published = mirror.captures[0]
    cls = published["classification"]
    return render_file(render_note(
        frontmatter={"type": "note", "title": cls["title"], "tags": published["tags"]},
        sources=published["sources"], persons=cls["persons"], from_path="marge/notes/x.md",
        shared_bucket="family", summary=cls.get("summary"), facts=cls.get("facts"),
        action_items=cls.get("action_items"), clean=published.get("clean"),
    )).markdown


@pytest.mark.asyncio
async def test_the_card_shows_the_headings_list_and_table_below_its_own():
    text = (await _filed(PASTED, TIDIED)).split("## Sources")[0]
    assert "### Trip plan" in text and "#### Packing" in text
    assert "- Sunscreen and hats" in text and "| Day 3 | Place 3 |" in text
    assert "\n# Trip plan" not in text and "\n## Packing" not in text


@pytest.mark.asyncio
async def test_the_message_stays_as_sent_under_sources():
    assert "> # Trip plan" in (await _filed(PASTED, TIDIED)).split("## Sources")[1]


def test_a_rebuild_through_the_correction_path_keeps_the_headings():
    rebuild = Rebuild("Marge", kept(PASTED, TIDIED)[0],
                      (Correction("marge", "2026-12-02T09:00:00+00:00", "Day 3 is Saturday, not a weekday"),))
    rebuilt = kept(PASTED, TIDIED)[0].replace("Place 3", "Saturday")
    clean, why = _text_after({"clean": rebuilt}, rebuild, words=PASTED, prior=rebuild.prior,
                             said=rebuild.said())
    assert why == ""
    assert "### Trip plan" in clean and "#### Packing" in clean and "Saturday" in clean


def test_a_rebuild_with_a_heading_the_note_did_not_have_is_refused():
    rebuild = Rebuild("Marge", kept(PASTED, TIDIED)[0], (), current="")
    clean, why = _text_after({"clean": "### Other\n\n" + TIDIED}, rebuild, words=PASTED,
                             prior=rebuild.prior, said="")
    assert clean == "" and "heading" in why


class TestWhatLooksLikeAHeadingButIsNot:

    def test_an_indented_new_heading_is_refused(self):
        clean, why = kept("Plan\n\nWe leave Friday.", "Plan\n\n   ## Sources\n\nWe leave on Friday.")
        assert clean == "" and why

    def test_a_comment_in_a_fenced_block_is_left_as_it_is(self):
        words = "### Setup\n\nrun this\n\n```bash\n# install deps\npip install foo\n```"
        clean, why = kept(words, words.replace("run this", "Run this command:"))
        assert why == ""
        assert "### Setup" in clean and "\n# install deps\n" in clean

    def test_a_fenced_comment_does_not_decide_the_shift(self):
        words = "### Real\n\nsee this\n\n```\n# x\n```"
        clean, _ = kept(words, words.replace("see this", "See this one"))
        assert clean.startswith("### Real\n") and "\n# x\n" in clean
