"""What a `remind` call asks for: a new reminder, the list, a move or a removal.

    read_call({"action": "add", "text": "Pizza", "in_minutes": 10}).line
    # "remind Pizza --when 'in 10m'"
    named_call({"action": "add", "text": "Pizza", "at": "later"})    # "remind Pizza"

`reminders.py` runs what is read here. Each call has a line that names it in the
status, the receipt and the record. A call whose fields cannot be read has one
too, because a later call that works repairs it by that name.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass

from .moves import Move
from .reminder_fields import field, name_asked, time_asked

__all__ = ["LIST", "Asked", "named_call", "read_call"]

# The command that lists what is scheduled, `--for` or `--by` a person.
LIST = ("core", "schedule", "list")


def read_call(fields: dict) -> Asked | Move:
    """What the call asks for. Raises the ValueError of the field that cannot be read."""
    return Move.read(fields) if field(fields, "action").lower() == "move" else Asked.read(fields)


def named_call(fields: dict) -> str:
    """The line for a call whose fields cannot be read, named by what can be read:
    its text, or the name to move or remove. A later call that works repairs this one,
    because it names the same (`familiar.toolbox.changes`). A list is named as the
    read it is, because a failed read is no failed change."""
    def readable(name: str) -> str:
        try:
            return " ".join(field(fields, name).split())
        except ValueError:
            return ""
    if readable("action").lower() == "list":
        return shlex.join(LIST)
    if (action := readable("action").lower()) in ("move", "remove"):
        name = readable("name")
        return f"remind {action} {shlex.quote(name)}" if name else f"remind {action}"
    text = readable("text")
    return f"remind {shlex.quote(text)}" if text else "remind"


@dataclass(frozen=True)
class Asked:
    """What a `remind` call asks for, read from its fields."""

    text: str = ""
    # The scheduler's time: `in 4m`, `at 2026-11-03 08:00`, `daily 08:00`, `weekly tue 08:00`.
    when: str = ""
    # The person to remind, or "" for the one asking.
    person: str = ""
    # The name of the reminder to remove, or "" for an add.
    remove: str = ""
    # Whether the call asks for the person's reminders.
    listing: bool = False

    @classmethod
    def read(cls, fields: dict) -> Asked:
        """Raises ValueError with one line that names the field to fix and gives an example."""
        action = field(fields, "action").lower() or "add"
        if action == "remove":
            return cls(remove=name_asked(fields))
        if action not in ("add", "list"):
            raise ValueError(f'`action` must be "add", "list", "move" or "remove", e.g. "action": "add", '
                             f"not {action!r}.")
        text = field(fields, "text")
        if action == "add" and not text:
            raise ValueError('`text` is missing: what to remind of, e.g. "text": "Müll rausbringen".')
        person = field(fields, "for").lower()
        if len(person.split()) > 1:
            raise ValueError(f'`for` takes one person, by their name in the family, e.g. '
                             f'"for": "homer", not {person!r}.')
        if action == "list":
            return cls(person=person, listing=True)
        return cls(text=text, when=time_asked(fields), person=person)

    @property
    def line(self) -> str:
        """The line the call stands for: the reminder named by its text, its time an option."""
        if self.listing:
            return shlex.join([*LIST, *(["--for", self.person] if self.person else [])])
        if self.remove:
            return f"remind remove {shlex.quote(self.remove)}"
        words = ["remind", shlex.quote(" ".join(self.text.split())), "--when", shlex.quote(self.when)]
        return " ".join(words + (["--for", shlex.quote(self.person)] if self.person else []))
