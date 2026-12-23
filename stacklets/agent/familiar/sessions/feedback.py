"""User feedback on a turn, as the session record keeps it.

A channel translates a reaction, edit, deletion or reply into a `Feedback`
record (for Matrix, `bot.read_feedback.read`). `note_feedback` links it to
the turn it judges (`familiar.sessions.turn_records.find_turn`). Then it
writes a `famstack.feedback` entry into that conversation.
`Records.feedback` calls it.

    said = Feedback("reaction", judges="$answer", by="lisa", event="$thumb",
                    ts=1793313000.0, key="👍")
    note_feedback(records / "conversations", "!kitchen:simpson", said, "famstack")

Each kind names one user action on an earlier event:

- `reaction`: an emoji or annotation on a message, with `key`.
- `edit`: a rewrite of a message, with the new `text`.
- `deletion`: a redaction of a message.
- `reply`: a reply to a message or thread, with its `text`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .conversation import Conversation
from .turn_records import find_turn

__all__ = ["Feedback", "note_feedback"]


@dataclass(frozen=True)
class Feedback:
    """One person's reaction to one event, as the record keeps it.

    `kind` is reaction, edit, deletion or reply.

        >>> said = Feedback("reaction", judges="$answer", by="lisa", event="$thumb",
        ...                 ts=1793313000.0, key="👍")
        >>> said.entry("turn-12")
        {'kind': 'reaction', 'by': 'lisa', 'ts': 1793313000.0, 'event': '$thumb', 'judges': '$answer', 'turn': 'turn-12', 'key': '👍'}
    """

    kind: str
    judges: str  # the event id it is about
    by: str  # the person, as the turn line names them (`homer`)
    event: str  # its own event id
    ts: float  # when the homeserver received it, in seconds
    key: str = ""  # a reaction's key
    text: str = ""  # an edit's new text, a reply's text

    def entry(self, turn: str) -> dict:
        """The record's `famstack.feedback` entry, linked to the turn's entry id."""
        data = {"kind": self.kind, "by": self.by, "ts": self.ts, "event": self.event,
                "judges": self.judges, "turn": turn}
        if self.key:
            data["key"] = self.key
        if self.text:
            data["text"] = self.text
        return data


def note_feedback(conversations: Path, room: str, said: Feedback | None, namespace: str) -> None:
    """Put `said` on record next to the turn it judges, once.

    `conversations` is the bot's conversations folder. A reply counts only
    when it replies to the bot. The other kinds count on either side of a
    turn. An event that no turn holds is left alone, and so is None.
    `namespace` is the adapter's name (`Settings.namespace`).

        note_feedback(records / "conversations", "!kitchen:simpson",
                      Feedback(kind="reaction", judges="$answer", event="$thumbs", ...), "famstack")
    """
    found = find_turn(conversations, room, said.judges, namespace) if said else None
    if said is None or found is None or said.event in found.noted:
        return
    if said.kind == "reply" and not found.by_agent:
        return
    Conversation.open(conversations, found.key, namespace).note(f"{namespace}.feedback",
                                                                said.entry(found.entry))
