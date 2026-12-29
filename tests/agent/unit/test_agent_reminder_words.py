"""A message about reminders reads the reminders before the family's memory.

German has one word for a reminder and a memory: "Erinnerung". The model
searched the memory for a reminder and then said that there was none. The
runtime therefore keeps memory searches back in such a message until the model
has used the `remind` tool. Afterwards they run, because the word can also
mean a memory.

Each test talks to Stacky in a home (`home`). The model server is scripted
with the wrong call first, as the model on the test machine made it. The
memory holds a note about the bin. A search that runs shows it.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator

import pytest
from stack.schedule import Schedule

from .home import Home, direct_room, running_home
from .home_reminders import reminders_in, set_reminder
from .home_seed import list_page, person_page

HOMER = direct_room("homer")
CARD, NOTE = "note-0b1a2c3d4e", "The bin has a broken wheel"
FILES = {"family/people/homer.md": person_page("homer"),
         "family/lists/groceries.md": list_page("groceries", "Groceries", "Milch"),
         "family/lists/calendar.md": list_page("calendar", "Calendar", kind="calendar"),
         "family/notes/bin.md": (f"---\ntype: note\ncard_id: {CARD}\ntitle: Mülltonne Urlaub\n"
                                 f"date: 2026-06-01\nsummary: {NOTE}\n---\n\n{NOTE}\n")}
FIND = ("stack", {"args": ["memory", "find", "Mülltonne"]})
HISTORY = ("stack", {"args": ["memory", "history"]})
LIST = ("remind", {"action": "list"})


@contextlib.asynccontextmanager
async def _home(tmp_path, model_server) -> AsyncIterator[Home]:
    """Homer's home, with a reminder about the bin and one about his pills."""
    async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
        set_reminder(home.memory, "daily 07:30 Mülltonne rausstellen", person="homer", room=HOMER)
        set_reminder(home.memory, "daily 18:15 Tabletten nehmen", person="homer", room=HOMER)
        yield home


def _results(model_server) -> list[str]:
    """What the model read back from its calls, in order."""
    return [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "tool"]


def _name_of(home: Home, text: str) -> str:
    return next(name for name, entry in reminders_in(home.memory).items() if entry["text"] == text)


async def test_a_question_about_the_reminders_reads_them_and_not_the_memory(tmp_path, model_server):
    model_server.calls(HISTORY).calls(LIST).answers("Mülltonne um 7:30, Tabletten um 18:15.")

    async with _home(tmp_path, model_server) as home:
        _, _, record = await home.turn("homer", HOMER, "welche Erinnerungen hab ich gerade?")

    refused, listed = _results(model_server)
    assert refused.startswith("Error: nothing ran.") and "`remind`" in refused
    assert "07:30" in listed and "18:15" in listed
    assert record["answer"] == "Mülltonne um 7:30, Tabletten um 18:15."


async def test_a_reminder_no_longer_needed_is_removed_and_no_card_changes(tmp_path, model_server):
    async with _home(tmp_path, model_server) as home:
        bin_, pills = _name_of(home, "Mülltonne rausstellen"), _name_of(home, "Tabletten nehmen")
        model_server.calls(FIND).calls(LIST).calls(("remind", {"action": "remove", "name": bin_}))
        model_server.answers("Die Erinnerung ist weg.")
        home.memory.new_commits()

        await home.turn("homer", HOMER, "die Erinnerung an die Mülltonne brauch ich nicht mehr")

        left = set(Schedule(home.memory.root / "core" / "schedule").entries())
        assert left == {pills, f"{pills}-say"}
        assert not home.memory.new_commits()
    assert CARD not in _results(model_server)[0]


@pytest.mark.parametrize("message", ["was weißt du über die Mülltonne?",
                                     "erinnerst du dich an den Urlaub?",
                                     "do you remember the bin?"])
async def test_a_question_about_the_memory_still_searches_it(tmp_path, model_server, message):
    model_server.calls(FIND).answers("Ein Rad ist kaputt.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, message)

    assert CARD in _results(model_server)[0]


@pytest.mark.parametrize("message", ["Lösch die Erinnerung an die Mülltonne", "Wann erinnerst du mich an die Mülltonne?",
                                     "Lösch die Müllerinnerung", "Die Tablettenerinnerungen brauch ich nicht mehr",
                                     "Läuft noch ein Timer?", "Stopp den Nudeltimer", "which reminders do I have?",
                                     "when do you remind me of the bin?"])
async def test_each_way_to_speak_of_a_reminder_keeps_the_memory_back(tmp_path, model_server, message):
    model_server.calls(FIND).answers("Moment.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, message)

    assert _results(model_server)[0].startswith("Error: nothing ran.")


@pytest.mark.parametrize("message, read", [
    ("Stell mir eine Erinnerung eine Stunde vor Barts Training", ["calendar", "--days", "7"]),
    ("Welche Termine und Erinnerungen hab ich morgen?", ["calendar", "--days", "2"]),
    ("Zeig mir die Einkaufsliste und meine Erinnerungen", ["groceries"]),
])
async def test_the_calendar_and_the_lists_are_read_at_once(tmp_path, model_server, message, read):
    """An appointment or a list is no memory that the word can be mistaken for."""
    model_server.calls(("stack", {"args": ["memory", "list", "show", *read]})).answers("Moment.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, message)

    result = _results(model_server)[0]
    assert not result.startswith("Error:") and "(exit " not in result


async def test_the_memory_is_read_once_the_reminders_were(tmp_path, model_server):
    """"Erinnerungen an den Urlaub" can mean memories: the reminders do not hold them."""
    model_server.calls(LIST).calls(FIND).answers("Ein Rad ist kaputt.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, "welche Erinnerungen haben wir an den Urlaub?")

    assert CARD in _results(model_server)[1]


async def test_reminders_that_could_not_be_read_do_not_open_the_memory(tmp_path, model_server):
    refused_list = ("remind", {"action": "list", "for": "homer and marge"})
    model_server.calls(refused_list).calls(FIND).answers("Das ging nicht.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, "welche Erinnerungen haben Marge und ich?")

    assert _results(model_server)[1].startswith("Error: nothing ran.")


async def test_a_change_in_the_same_message_is_not_kept_back(tmp_path, model_server):
    create = ("stack", {"args": ["memory", "list", "create", "camping", "--title", "Camping"]})
    model_server.calls(create).answers("Die Liste ist da.")

    async with _home(tmp_path, model_server) as home:
        _, after, _ = await home.turn("homer", HOMER, "Neue Liste Camping, und lösch alle Erinnerungen")

    assert "camping" in after["lists"]
