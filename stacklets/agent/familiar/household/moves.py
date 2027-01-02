"""A reminder moved to another time, in one `remind` call.

    {"action": "move", "name": "remind-homer-3f9a1c", "at": "2026-11-01T16:00"}
    {"action": "move", "name": "remind-homer-3f9a1c", "at": "16:00"}        # on the day it has

With a remove and an add in its place, the model sometimes sent only the add.
The reminder then came at both times.

The scheduler keeps the text, the chat and the person (`core schedule move`).
The model does not repeat them, because the list it reads shortens a long text.
The scheduler also keeps a daily or weekly reminder repeating.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass

from .reminder_fields import clock_in, field, name_asked, time_asked

__all__ = ["Move"]


@dataclass(frozen=True)
class Move:
    """The reminder `name` and its new time, read from a call's fields.

        move = Move.read({"action": "move", "name": "remind-homer-3f9a1c", "at": "16:00"})
        move.line     # "remind move remind-homer-3f9a1c --when 16:00"
    """

    name: str
    # The scheduler's time (`at 2026-11-01 16:00`, `in 20m`), or `16:00` on the day it has.
    when: str

    @classmethod
    def read(cls, fields: dict) -> Move:
        """Raises ValueError with one line that names the field to fix and gives an example."""
        alone = not (field(fields, "in_minutes") or field(fields, "repeat"))
        clock = clock_in(field(fields, "at")) if alone else ""
        return cls(name_asked(fields), clock or time_asked(fields))

    @property
    def line(self) -> str:
        """The line the call stands for, with the time as an option like a new reminder's."""
        return shlex.join(["remind", "move", self.name, "--when", self.when])

    def schedule_lines(self, spoken: str) -> list[list[str]]:
        """The `core schedule move` argvs: the message's, then that of its spoken
        entry, whose name ends with `spoken`."""
        name = self.name.removesuffix(spoken)
        return [["core", "schedule", "move", entry, self.when] for entry in (name, name + spoken)]
