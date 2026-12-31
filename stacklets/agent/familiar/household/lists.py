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

A tick of named items is a request to the lists service (`household/list_ticks.py`).
It holds the names, never who asks: the service gets the person and the
listeners from the turn. A field `as` or `audience` of a tick is left out.

The tool runs `stack memory list` for the other changes, one line for a call (`list_line`):

    memory list tick groceries 'Pizza Teig' Milch
    memory list add calendar 'Wandertag für Bart' --due 2027-01-08

A tick has such a line too. The line gives the call its status line, its sentence and its record. It
runs as a `stack` line does: as the turn's person, for the people in the room.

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
from datetime import date
from typing import TYPE_CHECKING

from ..toolbox import Result, TypedTool, run_command, whole_texts
from .asked import (
    already_open,
    left_out,
    means_everything,
    names_list,
    said_in_full,
    says_bought,
    unclear,
    without_unpicked,
)
from .list_ticks import tick, which_one
from .picks import Picks
from .turn_notes import TurnNotes

if TYPE_CHECKING:
    from ..kernel import CommandRunner, Lists, Turn

__all__ = ["HELP", "USAGE", "list_line", "list_tool"]

# The item commands' usage, as a person reads it in the help of "!" (`help_for`).
USAGE = 'memory list add|tick|untick|remove|move <list> "<item>" ["<item>" ...]'
HELP = "Change the items of a list or the calendar"

# The fields each action takes, next to `action`, `list` and `items`.
_TAKES = {
    "add": ("section", "due", "for", "private"),
    "tick": ("all", "private"),
    "untick": ("all", "private"),
    "remove": ("private",),
    "move": ("to", "section"),
}
# Fields that a model invents to say who asks or who listens. The turn says both.
_THE_TURNS_OWN = ("as", "audience")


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
                    "action": {"type": "string", "enum": list(_TAKES)},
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


# The name of the family calendar in every household. It is always a list.
_CALENDAR = "calendar"
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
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

    A tick of named items goes to `lists`, any other change to `api`. The
    call's result is the answer in words, or "Error: ..." when the fields do not fit.

        tools = Tools(..., typed=[list_tool(api, lists, tool)])
        # the model calls change_list with {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]}
        # the result: "ticked off Pizza Teig on Groceries (by homer)"
    """
    # The lists the turn ticked everything on.
    ticked = TurnNotes[str]()
    picks = Picks(api)

    async def run(fields: dict, turn: Turn) -> Result:
        try:
            commands = _commands(fields)
        except ValueError as e:
            return _refused(str(e), _readable_items(fields))
        by_service = _ticks_by_name(fields)
        # The service itself refuses a list that is not there.
        unknown = None if by_service else await _unknown_list(api, _text(fields, "list"), turn)
        asked = ()
        if not unknown:
            action, items = _text(fields, "action").lower(), _texts(fields, "items")
            opens = items if action in ("untick", "remove") else []
            if settled := await picks.settle(_text(fields, "list"), _known_as(fields, turn), opens, turn):
                return settled
            if action == "tick" and items:
                fields = {**fields, "items": without_unpicked(items, turn.message)}
                commands = _commands(fields)
            if several := _several_lists(fields, turn, ticked.of(turn)):
                return _asking(commands[0], several)
            refused, doubts = await _contradiction(api, fields, turn)
            if refused:
                return refused
            if doubts:
                commands, asked = _clear_and_asked(fields, doubts)
        read, parts = [], []
        for argv in commands:
            if by_service:
                text, ran = await tick(lists, argv[3], argv[4:], turn)  # memory list tick <list> <items>
            else:
                ran = unknown or await run_command(api, argv, turn)
                ran = Result(_with_fields(ran.text), ran.error)
                text = ran.text
            read.append(text)
            parts.append((shlex.join(argv), ran))
            if _TICKED in ran.text and _ticks_everything(fields, turn):
                ticked.of(turn).add(_known_as(fields, turn))
            picks.note(ran.text, _known_as(fields, turn), turn)
        parts += asked
        read += [question.text for _, question in asked]
        return Result("\n".join(read), any(ran.error for _, ran in parts), tuple(parts))
    return TypedTool(schema(tool), list_line, run,
                     replaces=tuple(f"memory list {action}" for action in _TAKES))


def list_line(fields: dict) -> str | None:
    """The line a `change_list` call stands for, or None when its fields do not fit.

        >>> list_line({"action": "tick", "list": "groceries", "items": ["Pizza Teig"], "all": True})
        "memory list tick groceries 'Pizza Teig' --all"
        >>> list_line({"action": "move", "list": "groceries", "items": ["Eier"], "to": "market"})
        'memory list move groceries Eier --to market'
        >>> list_line({"action": "tick", "items": ["Eier"]}) is None
        True

    An `add` without a list has one line for each item:

        >>> list_line({"action": "add", "items": ["Eier", "Pizza Teig"]})
        "memory list add Eier\\nmemory list add 'Pizza Teig'"
    """
    try:
        return "\n".join(map(shlex.join, _commands(fields)))
    except ValueError:
        return None


# ── Running a call ──────────────────────────────────────────────────────────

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
    action, name = _text(fields, "action").lower(), _text(fields, "list")
    if name.casefold() == _CALENDAR or _text(fields, "due"):
        return None, {}
    items = _texts(fields, "items")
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
    if not name or name.casefold() in {_CALENDAR, *known}:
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

# How the command starts its answer when a tick changed an item (`stack.cards.list_pick`).
_TICKED = "ticked off "


def _asking(argv: list[str], *questions: str) -> Result:
    """The result of a line that ran nothing, because the person is asked first."""
    failed = Result("\n".join(questions), error=True)
    return Result(failed.text, True, ((shlex.join(argv), failed),))


def _clear_and_asked(fields: dict, doubts: dict[str, list[str]]) -> tuple[list[list[str]], tuple]:
    """The commands for the call's clear items, and the part that asks about the rest.

    The question has the form of the command's own answer, which
    `familiar.toolbox.changes` reads. A remove has no command, only the question."""
    choices = {choice.casefold() for fits in doubts.values() for choice in fits}
    clear = [item for item in _texts(fields, "items") if item.casefold() not in choices]
    runs = bool(clear) and _text(fields, "action").lower() == "tick"
    # SAFETY: never a command without items, because with `all` it means the whole list.
    commands = _commands({**fields, "items": clear}) if runs else []
    line, = _commands({**fields, "items": [*([] if runs else clear), *doubts]})
    questions = (which_one(word, [f'"{choice}"' for choice in fits]) for word, fits in doubts.items())
    return commands, _asking(line, *questions).parts


def _several_lists(fields: dict, turn: Turn, ticked: set[str]) -> str:
    """The question which lists are meant, "" when the call may run.

    It may run when it is the turn's only tick of everything, also counting the
    other calls of the same reply, or when the message names its list."""
    if not _ticks_everything(fields, turn):
        return ""
    this = _known_as(fields, turn)
    reply = [call.arguments or {} for call in turn.calls if call.name == "change_list"]
    lists = ticked | {this} | {_known_as(call, turn) for call in reply if _ticks_everything(call, turn)}
    if len(lists) == 1 or names_list(turn.message, this, turn.list_titles.get(this, "")):
        return ""
    titles = "; ".join(sorted(turn.list_titles.get(name, name) for name in lists))
    return f"Error: nothing ran. 'everything' matches several lists: {titles}. Name the list more exactly."


def _ticks_everything(fields: dict, turn: Turn) -> bool:
    """Whether a call ticks a whole list, or items that the message only calls "everything"."""
    if list_line(fields) is None or _text(fields, "action").lower() != "tick":
        return False
    items = _texts(fields, "items")
    return not items or means_everything(items, turn.message)


def _known_as(fields: dict, turn: Turn) -> str:
    """The name of a call's list, also when the call has its title."""
    said = _text(fields, "list").casefold()
    return next((name for name, title in turn.list_titles.items()
                 if said in (name.casefold(), title.casefold())), said)


# ── Reading a call's fields ─────────────────────────────────────────────────

def _commands(fields: dict) -> list[list[str]]:
    """The argv of each command a call runs.

    Raises ValueError with one line that names the field to fix. The list
    and the items come before the options, because the command table reads
    no item after an option."""
    action = _text(fields, "action").lower()
    _check_fields(fields, action)
    name, items = _text(fields, "list"), _texts(fields, "items")
    if name.casefold() == _CALENDAR:
        name = _CALENDAR
    options = [flag for field, flag in (("all", "--all"), ("private", "--private"))
               if _flag(fields, field)]
    for field in ("section", "to", "due"):
        if value := _text(fields, field):
            options += [f"--{field}", value]
    for person in _texts(fields, "for"):
        options += ["--for", person]
    _check_call(action, name, items, options)
    lines = [[name, *items]] if name else [[item] for item in items]
    return [["memory", "list", action, *words, *options] for words in lines]


def _check_fields(fields: dict, action: str) -> None:
    """Refuse an unknown action, and a field that `action` does not take.

    A field left out without a word would change what happens: a private
    `move` would act on the family's calendar."""
    if action not in _TAKES:
        raise ValueError(f'`action` must be one of {", ".join(_TAKES)}, e.g. "action": "tick", '
                         f"not {action!r}.")
    for field, value in fields.items():
        if field in ("action", "list", "items", *_TAKES[action]) or _is_unset(value):
            continue
        if action == "tick" and field in _THE_TURNS_OWN:
            continue
        takers = [other for other, takes in _TAKES.items() if field in takes]
        raise ValueError(f"`{field}` is for {' and '.join(takers)}, not for {action}." if takers
                         else f"there is no field `{field}`. The names go in `items`.")


def _ticks_by_name(fields: dict) -> bool:
    """Whether a call ticks the items it names, and no more, on a list and not on a private calendar."""
    return _text(fields, "action").lower() == "tick" and not (_flag(fields, "all") or _flag(fields, "private"))


def _check_call(action: str, name: str, items: list[str], options: list[str]) -> None:
    """Refuse a call whose fields do not fit together."""
    if not name and action != "add":
        raise ValueError('`list` is missing: the list the items are on, e.g. "list": "groceries". '
                         "Show the lists first, then call again.")
    if not items and "--all" not in options:
        raise ValueError('`items` is missing: the whole names, e.g. "items": ["Joghurt natur"].')
    if action == "move" and not {"--to", "--section"} & set(options):
        raise ValueError('`to` is missing: the other list or section, e.g. "to": "market".')
    if action == "add" and name == _CALENDAR and "--due" not in options:
        raise ValueError('`due` is missing: a date needs its day, e.g. "due": "2027-01-08".')
    if "--due" in options and not _is_day(options[options.index("--due") + 1]):
        raise ValueError('`due` must be a day as YYYY-MM-DD, e.g. "due": "2027-01-08".')
    if "--due" in options and len(items) > 1:
        raise ValueError(f"`due` is the day of one item, not of {len(items)}. Make a call for each item, "
                         "each with its own day, all in one reply.")
    if "--private" not in options:
        return
    if name != _CALENDAR:
        raise ValueError('`private` is for dates only: set "list": "calendar".')
    # The command would drop both without a word: a private date is the asking person's.
    for field in ("for", "section"):
        if f"--{field}" in options:
            raise ValueError(f"`{field}` does not go with `private`: a private date is only for "
                             "the person asking.")


def _texts(fields: dict, name: str) -> list[str]:
    """A field's whole texts, each once, none when it is left out.

    SAFETY: a text that starts with a dash is refused, because the command
    reads it as an option, also one that names who asked or who listens. An
    empty item is refused, because `all` without items means the whole list."""
    value = fields.get(name)
    if value is None or (name != "items" and _is_unset(value)):
        return []
    texts = whole_texts(value)
    if texts is None or not all(texts):
        raise ValueError(f"`{name}` must be text and not empty, not {value!r}.")
    if dashed := next((text for text in texts if text.startswith("-")), ""):
        raise ValueError(f"`{name}` must not start with a dash: {dashed!r}.")
    return list(dict.fromkeys(texts))


def _readable_items(fields: dict) -> tuple[str, ...]:
    """The items a call named that does not fit: what a later change must cover.

    >>> _readable_items({"action": "add", "list": "calendar", "items": ["Kino", ""]})
    ('Kino',)
    """
    return tuple(text for text in whole_texts(fields.get("items")) or ()
                 if text and not text.startswith("-"))


def _text(fields: dict, name: str) -> str:
    """A field's one text, "" when it is left out."""
    texts = _texts(fields, name)
    if len(texts) > 1:
        raise ValueError(f"`{name}` takes one value, not {len(texts)}. Make a call for each.")
    return texts[0] if texts else ""


def _flag(fields: dict, name: str) -> bool:
    value = fields.get(name)
    if _is_unset(value):
        return False
    if str(value).strip().lower() != "true":
        raise ValueError(f"`{name}` must be true or false, not {value!r}.")
    return True


def _is_unset(value) -> bool:
    """Whether a value says nothing: a model fills in a field it does not need."""
    return str(value).strip().lower() in ("", "none", "null", "false", "[]")


def _is_day(text: str) -> bool:
    try:
        return bool(_DAY.fullmatch(text) and date.fromisoformat(text))
    except ValueError:
        return False
