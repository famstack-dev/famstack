"""The fields of a `change_list` call, read and checked.

    fields = {"action": "tick", "list": "groceries", "items": ["Pizza Teig", "Milch"]}
    commands(fields)          # [["memory", "list", "tick", "groceries", "Pizza Teig", "Milch"]]
    texts_of(fields, "items")    # ["Pizza Teig", "Milch"]
    goes_to_service(fields)      # True

Every value can be wrong, because a model fills in the fields. A field that does not
fit raises `ValueError` with one line that names it. The model reads that line.

Pure: no I/O. `household/lists.py` runs the call.
"""

from __future__ import annotations

import re
import shlex
from datetime import date
from typing import TYPE_CHECKING

from ..toolbox import whole_texts

if TYPE_CHECKING:
    from ..kernel import Turn

__all__ = ["CALENDAR", "TAKES", "commands", "flag_of", "goes_to_service", "known_as", "line_fields",
           "list_line", "readable_items", "text_of", "texts_of", "with_fields"]

# The fields each action takes, next to `action`, `list` and `items`.
TAKES = {
    "add": ("section", "due", "for", "private"),
    "tick": ("all", "private"),
    "untick": ("all", "private"),
    "remove": ("private",),
    "move": ("to", "section"),
}
# Fields that a model invents to say who asks or who listens. The turn says both.
_THE_TURNS_OWN = ("as", "audience")
# The name of the family calendar in every household. It is always a list.
CALENDAR = "calendar"
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# The hint of a refused move, which names a command that the model may not run.
_COMMAND_HINT = re.compile(r' To sort items into a section of .*? --section "<section>"\.')
# The command's options, as its answers name them.
_OPTION = re.compile(r"(?<![\w-])--(section|private|due|for|to)\b")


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
        return "\n".join(map(shlex.join, commands(fields)))
    except ValueError:
        return None


def known_as(fields: dict, turn: Turn) -> str:
    """The name of a call's list, also when the call has its title."""
    said = text_of(fields, "list").casefold()
    return next((name for name, title in turn.list_titles.items()
                 if said in (name.casefold(), title.casefold())), said)


def commands(fields: dict) -> list[list[str]]:
    """The argv of each command a call runs.

    Raises ValueError with one line that names the field to fix. The list
    and the items come before the options, because the command table reads
    no item after an option."""
    action = text_of(fields, "action").lower()
    _check_fields(fields, action)
    name, items = text_of(fields, "list"), texts_of(fields, "items")
    if name.casefold() == CALENDAR:
        name = CALENDAR
    options = [flag for field, flag in (("all", "--all"), ("private", "--private"))
               if flag_of(fields, field)]
    for field in ("section", "to", "due"):
        if value := text_of(fields, field):
            options += [f"--{field}", value]
    for person in texts_of(fields, "for"):
        options += ["--for", person]
    _check_call(action, name, items, options)
    lines = [[name, *items]] if name else [[item] for item in items]
    return [["memory", "list", action, *words, *options] for words in lines]


def _check_fields(fields: dict, action: str) -> None:
    """Refuse an unknown action, and a field that `action` does not take.

    A field left out without a word would change what happens: a private
    `move` would act on the family's calendar."""
    if action not in TAKES:
        raise ValueError(f'`action` must be one of {", ".join(TAKES)}, e.g. "action": "tick", '
                         f"not {action!r}.")
    for field, value in fields.items():
        if field in ("action", "list", "items", *TAKES[action]) or _is_unset(value):
            continue
        if action == "tick" and field in _THE_TURNS_OWN:
            continue
        takers = [other for other, takes in TAKES.items() if field in takes]
        raise ValueError(f"`{field}` is for {' and '.join(takers)}, not for {action}." if takers
                         else f"there is no field `{field}`. The names go in `items`.")


def goes_to_service(fields: dict) -> bool:
    """Whether the lists service makes the change of a call. The command makes an add to the
    calendar, and one with a day or a person.

    SAFETY: never a private one. The service would change the family's entry of that name."""
    if flag_of(fields, "private"):
        return False
    return text_of(fields, "action").lower() != "add" or not (
        text_of(fields, "list").casefold() == CALENDAR or text_of(fields, "due") or texts_of(fields, "for"))


def line_fields(fields: dict) -> list[dict]:
    """The fields of each line of a call (`commands`): the whole call, or one item of an add without a list.

        >>> line_fields({"action": "add", "items": ["Eier", "Milch"]})
        [{'action': 'add', 'items': ['Eier']}, {'action': 'add', 'items': ['Milch']}]
    """
    return [fields] if text_of(fields, "list") else [
        {**fields, "items": [item]} for item in texts_of(fields, "items")]


def with_fields(answer: str) -> str:
    """The command's or the service's answer with the tool's fields in place of the command's options,
    and without its hint at a command line.

    >>> with_fields("Name the item more exactly. If every one is meant, add --all to tick every one.")
    'Name the item more exactly. If every one is meant, set all to tick every one.'
    >>> with_fields("an entry on Dates needs its date: --due YYYY-MM-DD")
    'an entry on Dates needs its date: due YYYY-MM-DD'
    """
    answer = _COMMAND_HINT.sub("", answer).replace("meant, add --all to", "meant, set all to")
    return _OPTION.sub(r"\1", answer)


def _check_call(action: str, name: str, items: list[str], options: list[str]) -> None:
    """Refuse a call whose fields do not fit together."""
    if not name and action != "add":
        raise ValueError('`list` is missing: the list the items are on, e.g. "list": "groceries". '
                         "Show the lists first, then call again.")
    if not items and "--all" not in options:
        raise ValueError('`items` is missing: the whole names, e.g. "items": ["Joghurt natur"].')
    if action == "move" and not {"--to", "--section"} & set(options):
        raise ValueError('`to` is missing: the other list or section, e.g. "to": "market".')
    if action == "add" and name == CALENDAR and "--due" not in options:
        raise ValueError('`due` is missing: a date needs its day, e.g. "due": "2027-01-08".')
    if "--due" in options and not _is_day(options[options.index("--due") + 1]):
        raise ValueError('`due` must be a day as YYYY-MM-DD, e.g. "due": "2027-01-08".')
    if "--due" in options and len(items) > 1:
        raise ValueError(f"`due` is the day of one item, not of {len(items)}. Make a call for each item, "
                         "each with its own day, all in one reply.")
    if "--private" not in options:
        return
    if name != CALENDAR:
        raise ValueError('`private` is for dates only: set "list": "calendar".')
    # The command would drop both without a word: a private date is the asking person's.
    for field in ("for", "section"):
        if f"--{field}" in options:
            raise ValueError(f"`{field}` does not go with `private`: a private date is only for "
                             "the person asking.")


def texts_of(fields: dict, name: str) -> list[str]:
    """A field's whole texts, each once, none when it is left out.

    SAFETY: a text that starts with a dash is refused, because the command
    reads it as an option. Such an option can name who asked or who listens. An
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


def readable_items(fields: dict) -> tuple[str, ...]:
    """The items a call named that does not fit: what a later change must cover.

    >>> readable_items({"action": "add", "list": "calendar", "items": ["Kino", ""]})
    ('Kino',)
    """
    return tuple(text for text in whole_texts(fields.get("items")) or ()
                 if text and not text.startswith("-"))


def text_of(fields: dict, name: str) -> str:
    """A field's one text, "" when it is left out."""
    texts = texts_of(fields, name)
    if len(texts) > 1:
        raise ValueError(f"`{name}` takes one value, not {len(texts)}. Make a call for each.")
    return texts[0] if texts else ""


def flag_of(fields: dict, name: str) -> bool:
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
