"""What a typed tool did earlier in the same turn.

    ticked = TurnNotes[str]()            # one for each tool, for all turns
    ticked.of(turn).add("groceries")
    ticked.of(turn)                      # {"groceries"}, and empty in the next turn

A typed tool lives as long as the bot, and its calls see only their own
fields. These notes let a call depend on the calls before it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Generic, TypeVar

if TYPE_CHECKING:
    from ..kernel import Turn

__all__ = ["TurnNotes"]

Note = TypeVar("Note")


class TurnNotes(Generic[Note]):
    """The notes of each conversation's current turn.

    The next turn of a conversation replaces the entry of the last one, because
    a conversation answers one turn at a time.
    """

    def __init__(self):
        self._turns: dict[tuple[str, str | None], tuple[float, set[Note]]] = {}

    def of(self, turn: Turn) -> set[Note]:
        """What was noted in `turn` so far, to add to."""
        conversation = (turn.room, turn.thread)
        started, notes = self._turns.get(conversation, (None, set()))
        if started != turn.started:
            notes = set()
            self._turns[conversation] = (turn.started, notes)
        return notes
