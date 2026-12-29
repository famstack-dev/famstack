"""The reminders of a home: set before a turn, and read as its scheduler keeps them on disk.

    set_reminder(memory, "daily 07:30 Müll", person="homer", room="!homer-dm:home.test")
    reminders_in(memory)
    # {"remind-homer-3f9a1c": {"text": "Müll", "person": "homer", "when": "daily 07:30", "minutes": None}}

The home runs no scheduler, and a reminder therefore never comes due.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from stack.schedule import Schedule

from stacklets.agent.familiar import Turn
from stacklets.agent.familiar.household import REMIND_SPOKEN, schedule_lines
from tests.memory.unit.instance import RunningMemory
from tests.unit.stacklets.host_api_on_a_memory import run_command

__all__ = ["reminders_in", "set_reminder"]


def reminders_in(memory: RunningMemory) -> dict[str, dict]:
    """The reminders by name, each with its `text`, `person`, `when` and `minutes`.

    `when` is the scheduler's time: `at 2027-01-05 07:30` or `daily 07:30`.
    `minutes` is how far ahead a reminder was set that comes once, else None.
    The entry that says a reminder aloud belongs to it and is left out.
    """
    found = {}
    for name, entry in Schedule(memory.root / "core" / "schedule").entries().items():
        if name.endswith(REMIND_SPOKEN):
            continue
        due = entry.parsed(ZoneInfo("UTC")).moment
        ahead = due and round((due - datetime.fromisoformat(entry.added)).total_seconds() / 60)
        found[name] = {"text": entry.title, "person": entry.person, "when": entry.when, "minutes": ahead}
    return found

def set_reminder(memory: RunningMemory, words: str, *, person: str, room: str) -> None:
    """The reminder that `person` sets with `!remind <words>` in `room`, without the message.

        set_reminder(memory, "daily 07:30 Brotdose", person="bart", room="!bart-dm:home.test")

    Raises `ValueError` for a time that the scheduler refuses.
    """
    for line in schedule_lines(words, Turn(person=person, room=room, language="de")):
        code, output = run_command(memory, line)
        if code:
            raise ValueError(f"no reminder {words!r} for {person}: {output.strip()}")
