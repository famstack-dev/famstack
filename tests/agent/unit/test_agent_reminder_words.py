"""A message about a reminder or a timer brings the reminders to the model.

German has one word for a reminder and a memory: "Erinnerung". The model
searched the memory for a reminder, or called no tool. It then said that
there was none. The runtime therefore reads the reminders before the model
runs, and the list is in the message that the model reads.

Each test talks to Stacky in a home (`home`). The model server is scripted
with the wrong call first, a search of the memory. The memory holds a note
about the bin.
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


@contextlib.asynccontextmanager
async def _home(tmp_path, model_server) -> AsyncIterator[Home]:
    """Homer's home, with a reminder about the bin and one about his pills."""
    async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
        set_reminder(home.memory, "daily 07:30 Mülltonne rausstellen", person="homer", room=HOMER)
        set_reminder(home.memory, "daily 18:15 Tabletten nehmen", person="homer", room=HOMER)
        yield home


def _message_read(model_server, request: int = 0) -> str:
    """The person's message with its context, as the model read it in a request."""
    return [m["content"] for m in model_server.requests[request]["messages"] if m["role"] == "user"][-1]


def _results(model_server) -> list[str]:
    """What the model read back from its calls, in order."""
    return [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "tool"]


def _name_of(home: Home, text: str) -> str:
    return next(name for name, entry in reminders_in(home.memory).items() if entry["text"] == text)


def _has_the_list(message: str) -> bool:
    """Whether Homer's two reminders are in a message, each with its time."""
    return all(told in message for told in ("07:30", "Mülltonne rausstellen", "18:15", "Tabletten nehmen"))


@pytest.mark.parametrize("message", ["welche Erinnerungen hab ich gerade?", "Which reminders do I have?"])
async def test_a_question_about_the_reminders_reads_them_before_the_memory(tmp_path, model_server, message):
    model_server.calls(FIND).answers("Mülltonne um 7:30, Tabletten um 18:15.")

    async with _home(tmp_path, model_server) as home:
        _, _, record = await home.turn("homer", HOMER, message)

    assert _has_the_list(_message_read(model_server))
    assert record["answer"] == "Mülltonne um 7:30, Tabletten um 18:15."


@pytest.mark.parametrize("message", ["Lösch alle Erinnerungen", "Delete all my reminders"])
async def test_all_reminders_are_removed_by_the_names_in_the_message(tmp_path, model_server, message):
    async with _home(tmp_path, model_server) as home:
        names = list(reminders_in(home.memory))
        model_server.calls(FIND)
        model_server.calls(*(("remind", {"action": "remove", "name": name}) for name in names))
        model_server.answers("Beide sind weg.")

        await home.turn("homer", HOMER, message)

        assert not Schedule(home.memory.root / "core" / "schedule").entries()
    assert all(name in _message_read(model_server) for name in names)


@pytest.mark.parametrize("message", ["Verschieb den Timer auf 20 Minuten", "Move the timer to 20 minutes"])
async def test_a_timer_is_moved_by_the_name_in_the_message(tmp_path, model_server, message):
    async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
        set_reminder(home.memory, "in 10m Nudeln", person="homer", room=HOMER)
        [timer] = reminders_in(home.memory)
        model_server.calls(FIND)
        model_server.calls(("remind", {"action": "remove", "name": timer}),
                           ("remind", {"action": "add", "text": "Nudeln", "in_minutes": 20}))
        model_server.answers("Der Timer steht auf 20 Minuten.")

        await home.turn("homer", HOMER, message)

        [moved] = reminders_in(home.memory).values()
        # 20 minutes from now can read as 19, because the scheduler keeps whole minutes.
        assert moved["text"] == "Nudeln" and moved["minutes"] in (19, 20)
    assert timer in _message_read(model_server)


async def test_a_reminder_no_longer_needed_is_removed_and_no_card_changes(tmp_path, model_server):
    async with _home(tmp_path, model_server) as home:
        bin_, pills = _name_of(home, "Mülltonne rausstellen"), _name_of(home, "Tabletten nehmen")
        model_server.calls(FIND).calls(("remind", {"action": "remove", "name": bin_}))
        model_server.answers("Die Erinnerung ist weg.")
        home.memory.new_commits()

        await home.turn("homer", HOMER, "die Erinnerung an die Mülltonne brauch ich nicht mehr")

        left = set(Schedule(home.memory.root / "core" / "schedule").entries())
        assert left == {pills, f"{pills}-say"}
        assert not home.memory.new_commits()


@pytest.mark.parametrize("message", ["Lösch die Erinnerung an die Mülltonne", "Wann erinnerst du mich an die Mülltonne?",
                                     "Lösch die Müllerinnerung", "Die Tablettenerinnerungen brauch ich nicht mehr",
                                     "Läuft noch ein Timer?", "Stopp den Nudeltimer",
                                     "when do you remind me of the bin?", "Woran erinnerst du mich demnächst?",
                                     "Erinnere mich morgen um 8 an die Mülltonne", "erinner Marge am Montag an den Müll",
                                     "Kannst du mich morgen an die Mülltonne erinnern?",
                                     "Remind me of the bin at 8", "can you remind Marge about the bin?",
                                     "Cancel the pasta timer"])
async def test_each_way_to_speak_of_a_reminder_brings_the_list(tmp_path, model_server, message):
    model_server.answers("Moment.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, message)

    assert _has_the_list(_message_read(model_server))


@pytest.mark.parametrize("message", ["was weißt du über die Mülltonne?",
                                     "erinnerst du dich an den Urlaub?",
                                     "kannst du dich an den Urlaub erinnern?", "das erinnert mich an den Urlaub",
                                     "ich erinnere mich an den Urlaub", "erinnerst du dich, was Marge sagte?",
                                     "do you remember the bin?", "that reminds me of the bin",
                                     "what does the bin remind you of?",
                                     "was steht im Brief von der Müllabfuhr?", "what does the letter say?"])
async def test_a_message_without_a_reminder_in_it_is_unchanged(tmp_path, model_server, message):
    model_server.calls(FIND).answers("Ein Rad ist kaputt.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, message)

    assert "remind" not in _message_read(model_server).replace(message, "")
    assert CARD in _results(model_server)[0]


async def test_the_memory_can_be_searched_at_once_in_a_message_with_the_list(tmp_path, model_server):
    """"Erinnerungen an den Urlaub" can mean memories: the word rule refuses no call."""
    model_server.calls(FIND).answers("Ein Rad ist kaputt.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, "welche Erinnerungen haben wir an den Urlaub?")

    assert _has_the_list(_message_read(model_server))
    assert CARD in _results(model_server)[0]


async def test_the_list_changes_nothing_that_the_engine_has_cached(tmp_path, model_server):
    """The list is in its own message only. What stands before that message stays the same."""
    model_server.answers("Hallo Homer.").answers("Zwei.").answers("Gern.")

    async with _home(tmp_path, model_server) as home:
        for message in ("hallo", "welche Erinnerungen hab ich?", "danke dir"):
            await home.turn("homer", HOMER, message)

    hello, asked, thanks = model_server.requests
    assert hello["tools"] == asked["tools"] == thanks["tools"]
    assert asked["messages"][:len(hello["messages"])] == hello["messages"]
    assert thanks["messages"][:len(asked["messages"])] == asked["messages"]
    assert _has_the_list(_message_read(model_server, 1))
    assert not _has_the_list(_message_read(model_server, 2))


async def test_the_remind_command_brings_no_list(tmp_path, model_server):
    """`!remind` runs without the model. The list would only stay in the history."""
    model_server.answers("Hallo.")

    async with _home(tmp_path, model_server) as home:
        await home.turn("homer", HOMER, "!remind in 10m Nudeln")
        await home.turn("homer", HOMER, "hallo")

    assert "Tabletten nehmen" not in str(model_server.requests[-1]["messages"])
