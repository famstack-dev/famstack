"""A reminder moves to another time in one `remind` call.

With a remove and an add, the model sometimes sent only the add. The old
reminder then stayed next to the new one, and the phone rang twice.

Each test talks to Stacky in a home (`home`). It is six in the morning on
Thursday, 2026-12-31. The model server is scripted, and the schedule is read from disk
after the turn. The spoken entry belongs to its reminder and moves with it.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator

import pytest
from stack.schedule import Entry, Schedule

from .home import Home, direct_room, running_home
from .home_reminders import reminders_in, set_reminder
from .home_seed import person_page

HOMER, MARGE = direct_room("homer"), direct_room("marge")
FILES = {f"family/people/{person}.md": person_page(person) for person in ("homer", "marge")}
TO_FOUR = "Erinnere mich morgen erst um 16 Uhr an den Grill, nicht schon um 11"


@pytest.fixture
def home(tmp_path, monkeypatch, model_server):
    """Opens the home with the reminders of one person, each as `!remind` takes it."""
    monkeypatch.setenv("STACK_NOW", "2026-12-31T06:00:00+00:00")

    @contextlib.asynccontextmanager
    async def opened(*reminders: str, person: str = "homer") -> AsyncIterator[Home]:
        async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
            for words in reminders:
                set_reminder(home.memory, words, person=person, room=direct_room(person))
            yield home
    return opened


def _entries(home: Home) -> dict[str, Entry]:
    """Everything scheduled, the spoken entries too."""
    return Schedule(home.memory.root / "core" / "schedule").entries()


def _whens(home: Home) -> list[str]:
    return [entry.when for entry in _entries(home).values()]


def _move(name: str, **time) -> tuple[str, dict]:
    return "remind", {"action": "move", "name": name, **time}


def _result(model_server) -> str:
    """What the model read back from its last call."""
    return [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "tool"][-1]


async def test_a_moved_reminder_fires_at_the_new_time_only(home, model_server):
    text = "Grill anheizen und die Würstchen aus dem Kühlschrank holen"
    async with home(f"at 2027-01-01 11:00 {text}") as at_home:
        before = _entries(at_home)
        [name] = reminders_in(at_home.memory)
        model_server.calls(_move(name, at="2027-01-01T16:00")).answers("Morgen um 16 Uhr.")

        _, _, record = await at_home.turn("homer", HOMER, TO_FOUR)

        after = _entries(at_home)
    assert set(after) == {name, f"{name}-say"} == set(before)
    assert {entry.when for entry in after.values()} == {"at 2027-01-01 16:00"}
    # The text is longer than the list shows, and each entry still runs what it ran.
    assert after[name].title == text
    assert {n: (e.title, e.run, e.by, e.person) for n, e in after.items()} == {
        n: (e.title, e.run, e.by, e.person) for n, e in before.items()}
    assert "next Fri 2027-01-01 16:00" in _result(model_server)
    assert record["answer"].startswith("Morgen um 16 Uhr.")
    assert [change["sentence"] for change in record["changes"]] == ["Die Erinnerung ist verschoben."]


async def test_an_unclear_reminder_moves_only_after_the_answer(home, model_server):
    async with home("at 2027-01-01 09:00 Blumen auf dem Balkon", "at 2027-01-01 10:00 Blumen im Wohnzimmer",
                    person="marge") as at_home:
        before = _entries(at_home)
        names = {entry["text"]: name for name, entry in reminders_in(at_home.memory).items()}
        balcony, living_room = names["Blumen auf dem Balkon"], names["Blumen im Wohnzimmer"]
        model_server.answers("Welche: Balkon oder Wohnzimmer?")
        model_server.calls(_move(balcony, at="2027-01-01T18:00")).answers("Erledigt.")

        _, _, asked = await at_home.turn("marge", MARGE, "Verschieb die Erinnerung an die Blumen auf 18 Uhr")
        unchanged = _entries(at_home)
        await at_home.turn("marge", MARGE, "die auf dem Balkon")

        after = _entries(at_home)
    assert asked["answer"] == "Welche: Balkon oder Wohnzimmer?" and unchanged == before
    assert after[balcony].when == after[f"{balcony}-say"].when == "at 2027-01-01 18:00"
    assert after[living_room] == before[living_room]


@pytest.mark.parametrize("fields, told", [
    ({"at": "2026-12-31T05:00"}, "2026-12-31 05:00 has passed already."),
    ({"at": "morgen um vier"}, "`at`"),
    ({}, "`at`"),
    ({"name": "", "at": "2027-01-01T16:00"}, "`name` is missing"),
    ({"name": "remind-homer-000000", "at": "2027-01-01T16:00"}, "No entry 'remind-homer-000000'"),
], ids=["a time that has passed", "a time in words", "no time", "no name", "an unknown name"])
async def test_a_move_that_cannot_be_made_changes_nothing_and_says_so(home, model_server, fields, told):
    async with home("at 2027-01-01 11:00 Grill") as at_home:
        before = _entries(at_home)
        [name] = reminders_in(at_home.memory)
        model_server.calls(_move(**({"name": name} | fields))).answers("Ist verschoben!")

        _, _, record = await at_home.turn("homer", HOMER, TO_FOUR)

        assert _entries(at_home) == before
    assert told in _result(model_server)
    assert record["answer"].startswith("Die Erinnerung konnte ich nicht verschieben.")
    assert "Ist verschoben!" not in record["answer"]


@pytest.mark.parametrize("when, time, moved", [
    ("daily 18:15", {"at": "19:00"}, "daily 19:00"),
    ("daily 18:15", {"at": "2026-12-31T19:00"}, "daily 19:00"),
    ("weekly sun 15:00", {"at": "17:00"}, "weekly sun 17:00"),
    ("weekly sun 15:00", {"at": "2027-01-04T17:00"}, "weekly mon 17:00"),
    ("weekly sun 15:00", {"at": "2026-12-31T17:00", "repeat": "daily"}, "daily 17:00"),
    ("at 2027-01-05 11:00", {"at": "16:00"}, "at 2027-01-05 16:00"),
])
async def test_a_moved_reminder_keeps_its_repeat_and_its_day(home, model_server, when, time, moved):
    async with home(f"{when} Tabletten") as at_home:
        [name] = reminders_in(at_home.memory)
        model_server.calls(_move(name, **time)).answers("Erledigt.")

        await at_home.turn("homer", HOMER, "Verschieb die Erinnerung an die Tabletten")

        assert _whens(at_home) == [moved, moved]


async def test_minutes_move_a_timer_and_never_end_a_repeat(home, model_server):
    async with home("in 10m Nudeln", "daily 18:15 Tabletten") as at_home:
        names = {entry["text"]: name for name, entry in reminders_in(at_home.memory).items()}
        model_server.calls(_move(names["Nudeln"], in_minutes=20), _move(names["Tabletten"], in_minutes=20))
        model_server.answers("Erledigt.")

        await at_home.turn("homer", HOMER, "Verschieb den Timer und die Tabletten um 20 Minuten")

        assert sorted(set(_whens(at_home))) == ["at 2026-12-31 06:20", "daily 18:15"]
    assert "repeats" in _result(model_server)
