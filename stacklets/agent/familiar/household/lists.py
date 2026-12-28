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

The tool runs `stack memory list`, one line for a call (`list_line`):

    memory list tick groceries 'Pizza Teig' Milch
    memory list add calendar 'Wandertag für Bart' --due 2027-01-08

This line gives the call its status line, its sentence and its record. It
runs as a `stack` line does: as the turn's person, for the people in the room.

An `add` can leave the list out. Each item is then a line of its own,
because the first of several words would be read as the list.

A call that does not fit its action runs nothing. The model reads one line
that names the field. The call is a failed change, because the model can
claim it all the same. It keeps the items it named. Changes of a list that
cover all of them repair it, also with another action.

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

if TYPE_CHECKING:
    from ..kernel import CommandRunner, Turn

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
                    "due": {"type": "string", "description": "add: the day, YYYY-MM-DD"},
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


def list_tool(api: CommandRunner, tool: str) -> TypedTool:
    """The `change_list` tool: a call's fields change the named items, as the turn's person.

    The call's result is the command's answer, or "Error: ..." when the
    fields do not fit.

        tools = Tools(..., typed=[list_tool(api, tool)])
        # the model calls change_list with {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]}
        # the result: "ticked off Pizza Teig on Groceries (by homer)"
    """
    async def run(fields: dict, turn: Turn) -> Result:
        try:
            commands = _commands(fields)
        except ValueError as e:
            failed = Result(f"Error: {e}", error=True, loose=True, items=_readable_items(fields))
            return Result(failed.text, True, ((_ANY_CHANGE, failed),))
        unknown = await _unknown_list(api, _text(fields, "list"), turn)
        parts = []
        for argv in commands:
            ran = unknown or await run_command(api, argv, turn)
            parts.append((shlex.join(argv), Result(_with_fields(ran.text), ran.error)))
        return Result("\n".join(ran.text for _, ran in parts),
                      any(ran.error for _, ran in parts), tuple(parts))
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
        takers = [other for other, takes in _TAKES.items() if field in takes]
        raise ValueError(f"`{field}` is for {' and '.join(takers)}, not for {action}." if takers
                         else f"there is no field `{field}`. The names go in `items`.")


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
