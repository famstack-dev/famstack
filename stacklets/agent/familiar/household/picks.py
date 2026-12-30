"""One item picked after a tick took several: that item stays ticked, the others open again.

    Marge: "Joghurt ist erledigt"     # ticks "Joghurt natur" and "Joghurt Erdbeer"
    Marge: "den natur"                # "Joghurt natur" stays ticked, "Joghurt Erdbeer" opens again

    picks = Picks(api)                                      # one for each tool, for all turns
    picks.note(ran.text, "groceries", turn)                 # after each command of the first turn
    await picks.settle("groceries", "groceries", [], turn)  # before a call of the second turn runs

The pick needs an untick of the other items, which the message does not say.
Left to the model, it ticked and unticked the same items in turn until the
time ran out. Thus the model's first change of that list makes the whole pick,
and its fields do not count. A later change of the list in the same turn runs
nothing, because the pick is complete.

One call is refused instead: an untick or a remove of the picked item alone.
It is the opposite of the pick, and the model then says what it meant.

A pick is read only from the message right after the tick, and only while every
item of the group is still ticked. After that, "Joghurt natur gekauft" can be
the next purchase.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..toolbox import Result, run_command
from .asked import picked, ticked_together

if TYPE_CHECKING:
    from ..kernel import CommandRunner, Turn

__all__ = ["Picks"]

# The items a tick changed, as the command answers (`stack.cards.list_pick`).
_TICKED = re.compile(r"^ticked off (.+) on ", re.MULTILINE)
# A ticked item as `memory list show --all` prints it, without the people and the day after it.
_SHOWN_TICKED = re.compile(r"^- \[x\] (.+?)(?:  \(.*\))?$", re.MULTILINE)

# What the model reads when its call would open the very item that the person picked.
_OPPOSITE = ("Error: nothing ran. The message picks {chosen}, and this call would take its tick away. To "
             "keep it as the only ticked one, call again with \"action\": \"tick\" and this item.")


@dataclass
class _Ticked:
    """The items that one word ticked together on `list`, in the turn of `event`.

    `settled_in` is the turn that made the pick, with what the model read then."""

    event: str
    list: str
    items: list[str]
    settled_in: str = ""
    answer: str = ""


class Picks:
    """What each conversation's last ticks took together, and the pick that follows.

    It is kept in memory only. After a restart, the model answers the pick alone."""

    def __init__(self, api: CommandRunner):
        self._api = api
        self._ticked: dict[tuple[str, str | None], list[_Ticked]] = {}

    def note(self, answer: str, name: str, turn: Turn) -> None:
        """Keep the items that `answer`, a command's output, says were ticked together on `name`."""
        items = [item for said in _TICKED.findall(answer) for item in said.split("; ")]
        if groups := ticked_together(items, turn.message):
            conversation = (turn.room, turn.thread)
            same_turn = [t for t in self._ticked.get(conversation, []) if t.event == turn.event]
            self._ticked[conversation] = same_turn + [_Ticked(turn.event, name, group) for group in groups]

    async def settle(self, name: str, known_as: str, opens: list[str], turn: Turn) -> Result | None:
        """Make the pick of the turn's message on the list `name`, None when it makes none.

        `known_as` is the list's name as `note` got it. `opens` are the items
        that the call would open or remove."""
        for ticked in self._ticked.get((turn.room, turn.thread), []):
            if ticked.list != known_as:
                continue
            if turn.event and ticked.settled_in == turn.event:
                return Result(f"Not run: the pick is complete. {ticked.answer}")
            if not turn.previous_event or ticked.event != turn.previous_event:
                continue
            chosen = picked(ticked.items, turn.message)
            if chosen and await self._all_ticked(name, ticked.items, turn):
                if opens and set(opens) <= set(chosen):
                    failed = Result(_OPPOSITE.format(chosen="; ".join(chosen)), error=True, loose=True)
                    return Result(failed.text, True, (("memory list", failed),))
                return await self._make(name, ticked, chosen, turn)
        return None

    async def _all_ticked(self, name: str, items: list[str], turn: Turn) -> bool:
        shown = await run_command(self._api, ["memory", "list", "show", name, "--all"], turn)
        return not shown.error and set(items) <= set(_SHOWN_TICKED.findall(shown.text))

    async def _make(self, name: str, ticked: _Ticked, chosen: list[str], turn: Turn) -> Result:
        """Open the items that were not chosen. The tick of the chosen ones changes
        nothing, and gives the answer its line that they are ticked."""
        others = [item for item in ticked.items if item not in chosen]
        parts = []
        for action, items in (("untick", others), ("tick", chosen)):
            argv = ["memory", "list", action, name, *items]
            ran = await run_command(self._api, argv, turn)
            parts.append((shlex.join(argv), ran))
            if ran.error:
                return Result(ran.text, True, tuple(parts))
        ticked.settled_in = turn.event
        ticked.answer = (f"Ticked: {'; '.join(chosen)}. Open again: {'; '.join(others)}. "
                         "Nothing is left to change: tell the person this.")
        return Result("\n".join([*(ran.text for _, ran in parts), ticked.answer]), parts=tuple(parts))
