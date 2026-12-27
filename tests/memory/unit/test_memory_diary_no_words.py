# ruff: noqa: F811
"""A photo sent without words is shown as just the photo.

An upload without a caption has no words. A sentence that says this reads
like a placeholder, and a title made from "(no words)" does too. These tests
drive the compile as the admin runs it (`stack memory diary`) against the
compile test's stand-in room and model. The page itself is tested with
core's (`tests/unit/surface/test_diary_month_entries.py`).
"""
from __future__ import annotations

import re

from stacklets.memory.bot.diary.card import parse as parse_card
# The room, the model and the fixtures the compile tests share.
from tests.memory.unit.test_memory_diary_compile import (  # noqa: F401
    ENTRIES, Model, Room, bot_command, bot_runner, diary, memory, room)
import pytest



class NoModelModel(Model):
    """Fails the test when it is asked to read an entry for a card."""

    def __init__(self):
        super().__init__()
        self.reads_allowed = False

    async def complete(self, role, prompt: str, **kw) -> str:
        assert self.reads_allowed or not prompt.startswith("You are filing one entry"), (
            "an entry without words must not be read by the model")
        return await super().complete(role, prompt, **kw)


@pytest.fixture
def model() -> NoModelModel:
    return NoModelModel()


def a_photo(room: Room, who: str = "marge", caption: str = "") -> str:
    return room._post(who, {"msgtype": "m.image", "body": caption or "IMG_0001.png",
                            "filename": "IMG_0001.png"})


def test_a_photo_without_words_gets_its_kind_and_day_as_title_and_no_model_call(
        memory, room, diary):
    a_photo(room)
    diary.runs()

    texts = [t for _, t in sorted(memory.pages(ENTRIES).items())]
    assert len(texts) == 1
    assert re.search(r"^title: .*(Photo|Foto), ", texts[0], re.M)
    assert parse_card(texts[0]).summary == ""


def test_a_second_compile_reports_no_card_made_under_older_prompts(
        memory, room, diary):
    a_photo(room)
    diary.runs()

    diary.runs()

    assert "older prompts" not in diary.progress + diary.printed


def test_a_reply_to_a_photo_without_words_makes_the_next_compile_read_it(
        memory, room, diary, model):
    """The reply is words: the entry is read once, by the compile after it."""
    model_reads = model.entries_read
    photo = a_photo(room)
    diary.runs()
    assert model_reads == []
    model.reads_allowed = True
    room.answers("marge", photo, "So cute!")

    diary.runs()
    diary.runs()

    assert len(model_reads) == 1
