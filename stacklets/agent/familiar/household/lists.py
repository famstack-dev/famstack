"""List items: add, tick, untick, remove and move them by their whole names.

The model changes items of the family's lists and calendar with the
`change_list` tool (`list_tool`), as fields:

    {"action": "tick", "list": "groceries", "items": ["Pizza Teig", "Milch"]}
    {"action": "tick", "list": "groceries", "items": ["Pizza"], "all": true}
    {"action": "add", "list": "calendar", "items": ["Wandertag für Bart"], "due": "2027-01-08"}
    {"action": "move", "list": "groceries", "items": ["Eier"], "to": "market"}

The tool only changes, and its name and its description say so. A model can
take it for a way to read, and fill in `add` for "what is in the calendar?".
An invented date is then in the calendar. A read is `stack memory list show`.
The description names only the `stack` tool for it, because a model calls a
command that it reads there as if it were a tool.

The fields exist because of the names. A model that writes a command splits
"Pizza Teig" into two words. Each word then becomes an item. An entry of
`items` is one item. The tool never splits or joins it.

A tick, an untick and a remove are requests to the lists service (`household/list_marks.py`).
A request holds the names, never who asks: the service gets the person and the
listeners from the turn. A field `as` or `audience` of a tick is left out.

The tool runs `stack memory list` for the other changes, one line for a call (`list_line`).
These are an add, a move and a private date. The service also leaves a remove or an untick
of a calendar entry to the command:

    memory list tick groceries 'Pizza Teig' Milch
    memory list add calendar 'Wandertag für Bart' --due 2027-01-08

A request to the service has such a line too. The line gives the call its status line, its sentence
and its record. A command runs as a `stack` line does: as the turn's person, for the people in the room.

Before a call runs, it is compared with the message (`household/asked.py`).
These calls contradict it:

- a remove when the person says that something is bought, or an add of an
  item that is open already. Both stand for a tick.
- a tick or a remove of an item the person did not name, which misses the
  items they did name.

Such a call runs nothing, and the model reads what was asked for.

A message can pick one of several items ("den natur"). A tick then takes only
the picked one of the items that share its name. When the turn before ticked them all, the
runtime sets the whole pick itself (`household/picks.py`).

Two calls end the turn with a question to the person, because only they know
the answer (`Changes.asking`):

- a tick or a remove of one item, when the person's word fits several. A tick
  still changes the call's clear items. A remove changes nothing, as in the
  command, because a removed item is gone.
- a tick of everything on several lists, when the message does not name them.
  "Alles gekauft" is meant for one list. The calls of one reply are weighed
  together (`Turn.calls`), because the first of them can be on the wrong
  list. Of a later reply, no other list is ticked.

A call makes one dated entry, because it has one day (`due`). Several
entries would all get the first day.

An `add` can leave the list out. Each item is then a line of its own,
because the first of several words would be read as the list.

A call that does not fit its action runs nothing. The model reads one line
that names the field. The call is a failed change, because the model can
claim it all the same. It keeps the items it named. Changes of a list that
cover all of them repair it, also with another action. After a remove or an
add of bought items, a tick can name them in the list's words (`Change.meant`).

The command answers with its options (`--all`). The tool names its fields in
their place, because a model that reads `--all` writes it into `items`.

The tool takes these commands over from the `stack` tool (`TypedTool.replaces`).
A person still types them after "!" (`USAGE`).
"""

from __future__ import annotations

import re
import shlex
from typing import TYPE_CHECKING

from ..toolbox import Result, TypedTool, run_command
from .asked import (
    already_open,
    left_out,
    said_in_full,
    says_bought,
    unclear,
    without_unpicked,
)
from .list_fields import (
    CALENDAR,
    TAKES,
    commands,
    goes_to_service,
    known_as,
    list_line,
    readable_items,
    text_of,
    texts_of,
)
from .list_marks import TicksOfEverything, mark_items, which_one
from .picks import Picks

if TYPE_CHECKING:
    from ..kernel import CommandRunner, Lists, Turn

__all__ = ["HELP", "USAGE", "list_tool"]

# The item commands' usage, as a person reads it in the help of "!" (`help_for`).
USAGE = 'memory list add|tick|untick|remove|move <list> "<item>" ["<item>" ...]'
HELP = "Change the items of a list or the calendar"

def schema(tool: str) -> dict:
    """The `change_list` tool as the model sees it, sending reads to `tool`, the command tool.

    It is the same in every turn and room, because it stands in the part of
    the prompt that the engine caches."""
    return {
        "type": "function",
        "function": {
            "name": "change_list",
            "description": HELP + ": every item named, in one call. It shows nothing. A question "
                                  f"about a list or the calendar goes to the {tool} tool.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(TAKES)},
                    "list": {"type": "string",
                             "description": "the list's name, or calendar; only add may leave it out"},
                    "items": {"type": "array", "items": {"type": "string"},
                              "description": "whole names, one entry per item, as show prints them, "
                                             "e.g. [\"Joghurt natur\", \"Milch\"]"},
                    "all": {"type": "boolean",
                            "description": "tick, untick: every item a name fits; without items, "
                                           "the whole list"},
                    "section": {"type": "string", "description": "add, move: the section they go in"},
                    "to": {"type": "string", "description": "move: the other list or section"},
                    "due": {"type": "string", "description": "add: the day, YYYY-MM-DD, of the one item in this call"},
                    "for": {"type": "array", "items": {"type": "string"},
                            "description": "add: the people it is for"},
                    "private": {"type": "boolean",
                                "description": "calendar: a date only the person asking sees"},
                },
                "required": ["action"],
            },
        },
    }


# The line of a call that cannot be read. It names no action, because the
# corrected call can have another one (`Change.repairs`).
_ANY_CHANGE = "memory list"
# The hint of a refused move, which names a command that the model may not run.
_COMMAND_HINT = re.compile(r' To sort items into a section of .*? --section "<section>"\.')
# The command's options, as its answers name them.
_OPTION = re.compile(r"(?<![\w-])--(section|private|due|for|to)\b")
# An open item as `memory list show` prints it, without the people and the day after it.
_SHOWN = re.compile(r"^- \[ \] (.+?)(?:  \(.*\))?$", re.MULTILINE)


def list_tool(api: CommandRunner, lists: Lists, tool: str) -> TypedTool:
    """The `change_list` tool: a call's fields change the named items, as the turn's person.

    `lists` makes a tick, an untick or a remove. `api` runs any other change. The
    call's result is the answer in words, or "Error: ..." when the fields do not fit.

        tools = Tools(..., typed=[list_tool(api, lists, tool)])
        # the model calls change_list with {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]}
        # the result: "ticked off Pizza Teig on Groceries (by homer)"
    """
    everything, picks = TicksOfEverything(), Picks(api)

    async def run(fields: dict, turn: Turn) -> Result:
        try:
            argvs = commands(fields)
        except ValueError as e:
            return _refused(str(e), readable_items(fields))
        # The lists service itself refuses a list that is not there.
        unknown = None if goes_to_service(fields) else await _unknown_list(api, text_of(fields, "list"), turn)
        if unknown:
            answer = _with_fields(unknown.text)
            return Result(answer, unknown.error,
                          tuple((shlex.join(argv), Result(answer, unknown.error)) for argv in argvs))
        action, items = text_of(fields, "action").lower(), texts_of(fields, "items")
        opens = items if action in ("untick", "remove") else []
        if settled := await picks.settle(text_of(fields, "list"), known_as(fields, turn), opens, turn):
            return settled
        if action == "tick" and items:
            fields = {**fields, "items": without_unpicked(items, turn.message)}
            argvs = commands(fields)
        if several := everything.question(fields, turn):
            return _asking(argvs[0], several)
        refused, doubts = await _contradiction(api, fields, turn)
        if refused:
            return refused
        runs, asked = _clear_and_asked(fields, doubts) if doubts else (fields, ())
        read, parts = [], []
        for argv in commands(runs) if runs else []:
            answer, ran = await _ran(api, lists, argv, runs, turn)
            read.append(answer)
            parts.append((shlex.join(argv), ran))
            everything.note(fields, ran.text, turn)
            picks.note(ran.text, known_as(fields, turn), turn)
        return _joined(read, parts, asked)

    return TypedTool(schema(tool), list_line, run,
                     replaces=tuple(f"memory list {action}" for action in TAKES))


# ── Running a call ──────────────────────────────────────────────────────────

async def _ran(api: CommandRunner, lists: Lists, argv: list[str], fields: dict,
               turn: Turn) -> tuple[str, Result]:
    """Run a call, or one line of an add: what the model reads, and the result for the turn's record."""
    if goes_to_service(fields) and (marked := await mark_items(lists, fields, turn)):
        return marked
    ran = await run_command(api, argv, turn)
    ran = Result(_with_fields(ran.text), ran.error)
    return ran.text, ran


def _joined(read: list[str], parts: list[tuple[str, Result]], asked: tuple) -> Result:
    """One result of the lines that ran and of the questions `asked`, line by line."""
    whole = (*parts, *asked)
    return Result("\n".join([*read, *(question.text for _, question in asked)]),
                  any(ran.error for _, ran in whole), whole)


def _refused(why: str, items: tuple[str, ...], meant: str = "") -> Result:
    """The result of a call that ran nothing. `items` are what a later change must cover.
    `meant` is the command that the message asks for, when the call had the wrong action."""
    failed = Result(f"Error: {why}", error=True, loose=True, items=items, meant=meant)
    return Result(failed.text, True, ((_ANY_CHANGE, failed),))


# ── Comparing a call with the message ───────────────────────────────────────

# The command for bought items, as the command table names it.
_TICK = "memory list tick"
_TICK_INSTEAD = ('nothing ran. The message says these items are bought or done. Call again with '
                 '"action": "tick" and the same items: a tick keeps them on the list.')
_ADDED_AGAIN = ("nothing ran. The message says that something is bought, and these are on the list "
                'already: {open}. Call again with "action": "tick" for what is bought. Add only what '
                "the message asks to add.")
_ADD_WHERE = ("nothing ran. The message says that something is bought. Bought items are ticked, not "
              "added. To add another item, call again and name its `list`.")
_OTHER_ITEMS = ("nothing ran. The message does not name every item of this call, and it names others "
                "that are open: {open}. Call again with all the items the message names, in one call.")


async def _contradiction(api: CommandRunner, fields: dict,
                         turn: Turn) -> tuple[Result | None, dict[str, list[str]]]:
    """The refusal of a call that contradicts the turn's message, None when it can be
    right, and the person's words that leave open which item they mean (`unclear`).

    A date is left alone, because "tickets bought" can well add the show."""
    action, name = text_of(fields, "action").lower(), text_of(fields, "list")
    if name.casefold() == CALENDAR or text_of(fields, "due"):
        return None, {}
    items = texts_of(fields, "items")
    if action in ("add", "remove") and says_bought(turn.message):
        why = _TICK_INSTEAD if action == "remove" else await _added_again(api, name, items, turn)
        # An add without a list can be for an item that was not bought (`_ADD_WHERE`).
        return _refused(why, tuple(items), meant=_TICK if name else "") if why else None, {}
    if action in ("tick", "remove"):
        # The list is read only when the message does not say each item in full.
        if said_in_full(items, turn.message):
            return None, {}
        open_items = await _open_items(api, name, turn)
        if missed := left_out(items, turn.message, open_items):
            # Any later change makes up for the call, because its items are the wrong ones.
            return _refused(_OTHER_ITEMS.format(open="; ".join(missed)), ()), {}
        return None, unclear(items, turn.message, open_items)
    return None, {}


async def _added_again(api: CommandRunner, name: str, items: list[str], turn: Turn) -> str:
    """Why an add next to something bought does not run, "" when it adds something new.

    "Brot gekauft, dann Eier bitte" asks for the eggs. Only an item that is open
    already shows that the add stands for a tick, and only a named list shows that."""
    if not name:
        return _ADD_WHERE
    again = already_open(items, await _open_items(api, name, turn))
    return _ADDED_AGAIN.format(open="; ".join(again)) if again else ""


async def _open_items(api: CommandRunner, name: str, turn: Turn) -> list[str]:
    """The texts of the list's open items, none when it cannot be read."""
    shown = await run_command(api, ["memory", "list", "show", name], turn)
    return [] if shown.error else _SHOWN.findall(shown.text)


async def _unknown_list(api: CommandRunner, name: str, turn: Turn) -> Result | None:
    """The refusal when `name` is no list, None when it is one or none is named.

    The command reads a first word that names no list as an item, and could
    tick it. The turn's titles can miss a list started in the turn, so only
    a name they lack is looked up."""
    known = {word.casefold() for names in turn.list_titles.items() for word in names}
    if not name or name.casefold() in {CALENDAR, *known}:
        return None
    shown = await run_command(api, ["memory", "list", "show", name], turn)
    return shown if shown.error else None


def _with_fields(answer: str) -> str:
    """The command's answer with this tool's fields in place of the command's options,
    and without its hint at a command line.

    >>> _with_fields("Name the item more exactly. If every one is meant, add --all to tick every one.")
    'Name the item more exactly. If every one is meant, set all to tick every one.'
    >>> _with_fields("an entry on Dates needs its date: --due YYYY-MM-DD")
    'an entry on Dates needs its date: due YYYY-MM-DD'
    """
    answer = _COMMAND_HINT.sub("", answer).replace("meant, add --all to", "meant, set all to")
    return _OPTION.sub(r"\1", answer)


# ── Asking the person ───────────────────────────────────────────────────────

def _asking(argv: list[str], *questions: str) -> Result:
    """The result of a line that ran nothing, because the person is asked first."""
    failed = Result("\n".join(questions), error=True)
    return Result(failed.text, True, ((shlex.join(argv), failed),))


def _clear_and_asked(fields: dict, doubts: dict[str, list[str]]) -> tuple[dict, tuple]:
    """The call with its clear items alone, empty when nothing runs, and the part that asks about the rest.

    The question has the form of the command's own answer, which
    `familiar.toolbox.changes` reads. A remove does not run, only the question is asked."""
    choices = {choice.casefold() for fits in doubts.values() for choice in fits}
    clear = [item for item in texts_of(fields, "items") if item.casefold() not in choices]
    runs = bool(clear) and text_of(fields, "action").lower() == "tick"
    # SAFETY: never a call without items, because with `all` it means the whole list.
    clear_call = {**fields, "items": clear} if runs else {}
    line, = commands({**fields, "items": [*([] if runs else clear), *doubts]})
    questions = (which_one(word, [f'"{choice}"' for choice in fits]) for word, fits in doubts.items())
    return clear_call, _asking(line, *questions).parts
