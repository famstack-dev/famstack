"""What nanobot's brief derives without the memory: a room's topic id and the time.

nanobot's reads for the room's people are in `test_agent_reads_for_the_room.py`.
familiar's brief is in `tests/agent/unit/test_room_brief.py`.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO_ROOT / "stacklets" / "agent" / "runtime"))

from brief import room_topic, when_sent  # noqa: E402
from stacklets.docs.bot.topic_rooms import parse_topic_name  # noqa: E402

ROOM_NAMES = ["Thema: Einkauf", "Thema: Einkäufe & Besorgungen", "Topic: Itchy & Scratchy Land",
              "thema:Café Müller", "Topic: " + "Ein sehr langer Name für ein Thema " * 3]


@pytest.mark.parametrize("name", ROOM_NAMES)
def test_the_agent_and_the_archivist_derive_the_same_topic(name):
    """The agent cannot import the archivist's rule, so it restates it; this holds them together."""
    slug = parse_topic_name(name).slug
    assert room_topic(name, SimpleNamespace(topics=lambda: {slug}, lists_of=lambda topic: [])) == slug


def test_a_message_says_when_it_was_sent_so_by_friday_becomes_a_date():
    sent = datetime(2026, 10, 12, 18, 55, tzinfo=timezone(timedelta(hours=2), "CEST"))
    assert when_sent(sent) == "Sent Monday, 2026-10-12 18:55 (CEST)."
