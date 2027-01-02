"""The reminders the model reads carry their time in words made by code.

A model that puts a bare 18:15 into words itself can leave out whether it is
morning or evening. Each line of the list therefore has the words for the
model to copy: "morgen, Freitag, 18:15 Uhr, abends". They are in the
household's language.

Each test talks to Stacky in a home (`home`) on Thursday, 2026-12-31. The
model reads the reminders in the context of the question, and in the result of
the `remind` tool.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

import pytest

from .home import Home, direct_room, running_home
from .home_reminders import reminders_in, set_reminder
from .home_seed import person_page

HOMER = direct_room("homer")
FILES = {"family/people/homer.md": person_page("homer"), "family/people/bart.md": person_page("bart")}
LIST = ("remind", {"action": "list"})
QUESTION = "welche Erinnerungen hab ich gerade?"


@contextlib.asynccontextmanager
async def _home(tmp_path, monkeypatch, model_server, language: str) -> AsyncIterator[Home]:
    """Homer's home on Thursday at six in the morning, in a household that speaks `language`."""
    monkeypatch.setenv("STACK_NOW", "2026-12-31T06:00:00+00:00")
    async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
        config = home.memory.stack.instance_dir / "stack.toml"
        text = config.read_text(encoding="utf-8")
        assert 'language = "en"' in text
        config.write_text(text.replace('language = "en"', f'language = "{language}"'), encoding="utf-8")
        yield home


def _line_with(model_server, text: str, *, role: str = "user") -> str:
    """The line about `text` in the last message of `role` that the model read:
    "user" for the question with its context, "tool" for a tool's result."""
    read = [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == role][-1]
    return next(line for line in str(read).splitlines() if text in line)


@pytest.mark.parametrize("language, when, words", [
    ("de", "at 2027-01-01 18:15", "morgen, Freitag, 18:15 Uhr, abends"),
    ("de", "at 2026-12-31 07:30", "heute, Donnerstag, 07:30 Uhr, morgens"),
    ("de", "weekly sun 15:00", "Sonntag, 15:00 Uhr, nachmittags"),
    ("de", "daily 18:15", "heute, Donnerstag, 18:15 Uhr, abends"),
    ("de", "at 2027-01-22 23:00", "Freitag, 22. Januar, 23:00 Uhr, nachts"),
    ("en", "at 2027-01-01 18:15", "tomorrow, Friday, 18:15, in the evening"),
    ("en", "at 2027-01-22 23:00", "Friday, 22 January, 23:00, at night"),
])
async def test_a_reminder_is_read_with_its_time_in_words(tmp_path, monkeypatch, model_server, language, when, words):
    model_server.answers("Tabletten.")

    async with _home(tmp_path, monkeypatch, model_server, language) as home:
        set_reminder(home.memory, f"{when} Tabletten nehmen", person="homer", room=HOMER)
        await home.turn("homer", HOMER, QUESTION)

    assert _line_with(model_server, "Tabletten nehmen").endswith(f"next {words}")


async def test_the_tool_lists_a_reminder_for_someone_else_with_the_words_too(tmp_path, monkeypatch, model_server):
    model_server.calls(LIST).answers("Bart: Brotdose.")

    async with _home(tmp_path, monkeypatch, model_server, "de") as home:
        set_reminder(home.memory, "at 2027-01-01 07:30 Brotdose --for bart", person="homer", room=HOMER)
        await home.turn("homer", HOMER, QUESTION)

    assert _line_with(model_server, "Brotdose", role="tool").endswith("next morgen, Freitag, 07:30 Uhr, morgens")


async def test_a_voice_room_hears_the_part_of_the_day(tmp_path, monkeypatch, model_server):
    model_server.answers("Tabletten nehmen: morgen, Freitag, 18:15 Uhr, abends.")

    async with _home(tmp_path, monkeypatch, model_server, "de") as home:
        home.homeserver.config[HOMER] = {"voice": "on"}
        set_reminder(home.memory, "at 2027-01-01 18:15 Tabletten nehmen", person="homer", room=HOMER)
        await home.turn("homer", HOMER, QUESTION)
        async with asyncio.timeout(10):   # the answer is said after it is written
            while not any("abends" in words for words in home.said):
                await asyncio.sleep(0.02)

    assert _line_with(model_server, "Tabletten nehmen").endswith("next morgen, Freitag, 18:15 Uhr, abends")


async def test_setting_a_reminder_answers_as_before(tmp_path, monkeypatch, model_server):
    add = {"action": "add", "text": "Tabletten nehmen", "at": "2027-01-01T18:15"}
    model_server.calls(("remind", add)).answers("Mach ich.")

    async with _home(tmp_path, monkeypatch, model_server, "de") as home:
        await home.turn("homer", HOMER, "Erinnere mich morgen um 18:15 an die Tabletten")
        (kept,) = reminders_in(home.memory).values()

    assert kept["when"] == "at 2027-01-01 18:15"
    assert ", next Fri 2027-01-01 18:15" in _line_with(model_server, "Tabletten nehmen", role="tool")
