"""The ticks of the `change_list` tool: named items, and everything on a list.

A tick of named items is one request to the lists service, told in words:

    read, told = await tick(lists, "groceries", ["Milch", "Pizza"], turn)
    read         # for the model: 'ticked off Milch on Groceries (by homer)
                 #   'Pizza' matches several items: "Pizza Käse" in "Kühlregal"; ...'
    told.text    # for the runtime: the same, and the choices by their names alone

The service answers with data (`familiar.kernel.ports.Lists`). It decides which
items the names mean. This module only words the answer.

A tick of a whole list is a command. `TicksOfEverything` asks which list is meant when a
turn would tick everything on more than one.

The runtime reads two forms in the text: "ticked off ... on ..."
(`household/picks.py`) and "... matches several items: ..." (`toolbox/changes.py`).
The model also reads the section of each choice, because the person can name it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from ..toolbox import Result
from .asked import means_everything, names_list
from .list_fields import known_as, list_line, text_of, texts_of
from .turn_notes import TurnNotes

if TYPE_CHECKING:
    from ..kernel import Lists, Turn

__all__ = ["TicksOfEverything", "tick", "which_one"]

_log = logging.getLogger("agent.tools")

# What the model reads when the service gave no answer.
_NO_ANSWER = "Error: the lists do not answer, and nothing was ticked. Tell the person that it did not work."
_EVERY_ONE = " If every one is meant, set all to tick every one."


async def tick(lists: Lists, name: str, items: Sequence[str], turn: Turn, *,
               every: bool = False) -> tuple[str, Result]:
    """Tick `items` on the list `name` as the turn's person, for the people in the room.

    With `every`, each name means all the items it fits.

    Returns what the model reads, and the result that the turn's record keeps.
    A service that does not answer is a failure without a reason. The person
    reads only that it did not work. The log has the cause.
    """
    try:
        answer = await lists.change({"action": "tick", "list": name, "items": list(items),
                                     **({"all": True} if every else {})},
                                    person=turn.person, audience=turn.audience)
    except OSError as e:
        _log.warning("a tick on %r was not made: %s", name, e)
        return _NO_ANSWER, Result("", error=True)
    if refused := answer.get("refused"):
        return refused, Result(refused, error=True)
    if answer.get("not_found"):
        return answer["said"], Result(answer["said"], error=True)
    return _worded(answer, turn, _with_section), Result(_worded(answer, turn, _label), error="lists" not in answer)


def which_one(name: str, choices: Sequence[str]) -> str:
    """The line for a name that fits several items, which the runtime turns into its question.

    Each of `choices` is in double quotes:

        which_one("Pizza", ['"Pizza Käse"', '"Pizza Teig"'])
        # 'Pizza' matches several items: "Pizza Käse"; "Pizza Teig". Name the item more exactly.
    """
    return f"{name!r} matches several items: {'; '.join(choices)}. Name the item more exactly."


def _worded(answer: dict, turn: Turn, choice: Callable[[dict], str]) -> str:
    """The answer's lines: what was ticked, then one line for each unclear name."""
    by = f" (by {turn.person})" if any(one.get("changed") for one in answer.get("lists", ())) else ""
    lines = [f"{answer['said']}{by}"] if answer.get("said") else []
    return "\n".join(lines + [which_one(name, [choice(each) for each in fits]) + _EVERY_ONE
                              for name, fits in answer.get("ambiguous", {}).items()])


def _label(choice: dict) -> str:
    """The choice as the person reads it: its name, with its place only when two read the same."""
    return f'"{choice.get("label") or choice["name"]}"'


def _with_section(choice: dict) -> str:
    """The choice as the model reads it: `"Pizza Käse" in "Kühlregal"`."""
    section = "" if choice.get("label") else choice.get("section")
    return _label(choice) + (f' in "{section}"' if section else "")


# ── Everything on a list ────────────────────────────────────────────────────

# How the answer to a tick that changed an item starts (`stack.cards.list_pick`).
_TICKED = "ticked off "


class TicksOfEverything:
    """The lists that a turn ticked everything on, and the question when it is more than one.

        everything = TicksOfEverything()             # one for the tool, for all turns
        everything.question(fields, turn)            # "" for the turn's first list
        everything.note(fields, answer, turn)        # after the call ran
    """

    def __init__(self):
        self._ticked = TurnNotes[str]()

    def question(self, fields: dict, turn: Turn) -> str:
        """The question which lists are meant, "" when the call may run.

        It may run when it is the turn's only tick of everything. The other calls of
        the same reply count too. It may also run when the message names its list."""
        if not _ticks_everything(fields, turn):
            return ""
        this = known_as(fields, turn)
        reply = [call.arguments or {} for call in turn.calls if call.name == "change_list"]
        lists = self._ticked.of(turn) | {this} | {known_as(call, turn) for call in reply
                                                  if _ticks_everything(call, turn)}
        if len(lists) == 1 or names_list(turn.message, this, turn.list_titles.get(this, "")):
            return ""
        titles = "; ".join(sorted(turn.list_titles.get(name, name) for name in lists))
        return f"Error: nothing ran. 'everything' matches several lists: {titles}. Name the list more exactly."

    def note(self, fields: dict, answer: str, turn: Turn) -> None:
        """Keep the call's list when its `answer` says that it ticked everything there."""
        if _TICKED in answer and _ticks_everything(fields, turn):
            self._ticked.of(turn).add(known_as(fields, turn))


def _ticks_everything(fields: dict, turn: Turn) -> bool:
    """Whether a call ticks a whole list, or items that the message only calls "everything"."""
    if list_line(fields) is None or text_of(fields, "action").lower() != "tick":
        return False
    items = texts_of(fields, "items")
    return not items or means_everything(items, turn.message)
