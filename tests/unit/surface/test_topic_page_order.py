"""The entries of a topic page stand newest first, also within one day.

Two notes carry the same day. The first was filed in the morning, the
second in the evening, and the second's title sorts before the first's, so
an order by day and title alone shows the older note on top. The page
orders a day's entries by the time each was filed, as the rail's list of
recent changes does.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)
from __future__ import annotations

import pytest

from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import PEOPLE

from .test_topic_page_stream import _note, _topic, host, marge, tools  # noqa: F401  (fixtures)

TOPIC = "topic-garden"
DAY = "2026-09-04"


@pytest.fixture
def memory(tmp_path):
    files = dict(PEOPLE) | _topic("marge/garden", TOPIC, "Garden plan")
    files |= _note("marge/garden", "morning", "Zucchini rows", DAY, "Sow the zucchini.",
                   ["Sow the zucchini."], ["text"])
    with running_memory(tmp_path, files, seeded_at="2026-09-04T08:00:00", seeded_as="capture: seeded") as running:
        running.edited_in_forgejo(
            _note("marge/garden", "evening", "Apple trees", DAY, "Prune the apple trees.",
                  ["Prune the apple trees."], ["text"]),
            subject="capture: filed Apple trees", at="2026-09-04T18:00:00Z")
        yield running


def test_two_entries_of_one_day_stand_in_the_order_they_were_filed_newest_first(tools):
    """Given two notes of one day filed at 08:00 and 18:00, when the topic page
    opens, then the evening note stands above the morning note."""
    page = marge(tools, TOPIC)

    assert page.attributes("entry", "data-entry") == ["note-evening", "note-morning"]
