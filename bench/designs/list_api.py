"""The design `list_api`: lists as data, read with `show_list` and changed with `change_list`.

    design = Design({"groceries": {"Kühlregal": ["Milch", "Pizza Teig"]}})
    design.typed_tools                           # for the agent, in place of its own `change_list`
    design.lists()["groceries"]["Milch"]         # {"ticked": False, "section": "Kühlregal", ...}

The two tools answer with typed JSON from a core in memory
(`bench/lists_in_memory.py`). The core also finds an item by its id, by a
part of its name and in spite of a typo.

`bench/run --design list_api` runs the cases against it. No release ships
these tools.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Mapping

from bench.lists_in_memory import PREFERS, Lists, entries_of, flag_of, names_of, text_of
from stacklets.agent.familiar import Result, Turn, TypedTool

__all__ = ["Design"]

SHOW_LIST = {"type": "function", "function": {
    "name": "show_list",
    "description": "Show a list with its sections, the open items and the ticked items with the day they "
                   "were ticked. Without `list`: every list with its sections and open items. Changes nothing.",
    "parameters": {"type": "object", "properties": {
        "list": {"type": "string", "description": "the list's name, for example groceries"}}}}}

CHANGE_LIST = {"type": "function", "function": {
    "name": "change_list",
    "description": "Change items. Answers with what changed and the whole lists after the change. A name "
                   "means the item that has it, or the one item that contains it; several fit -> "
                   "`ambiguous`, nothing changes for that name. Without `list`, tick, untick, remove and move "
                   "find the item on any list. add of a ticked item puts it back. A section must exist, "
                   "unless new_section is true. add of an open item with another section moves it there. "
                   "The answer says when an added item is open on another list (also_open_on) or has no "
                   "section on a list with sections (without_section).",
    "parameters": {"type": "object", "required": ["action"], "properties": {
        "action": {"type": "string", "enum": list(PREFERS)},
        "list": {"type": "string", "description": "required for add"},
        "items": {"type": "array",
                  "description": "one entry per item: its id from show_list, its name, or {id or name, section}",
                  "items": {"anyOf": [{"type": "string"}, {"type": "object", "properties": {
                      "id": {"type": "string"}, "name": {"type": "string"},
                      "section": {"type": "string"}}}]}},
        "section": {"type": "string", "description": "add: the section for items without their own"},
        "new_section": {"type": "boolean", "description": "true: make a section that does not exist yet"},
        "to_section": {"type": "string", "description": "move: the section the items go to"},
        "to_list": {"type": "string", "description": "move: the list the items go to"},
        "all": {"type": "boolean", "description": "tick: every open item of the list"},
        "except": {"type": "array", "items": {"type": "string"},
                   "description": "with all: names to leave open"}}}}}

# The profile's own LISTS rules stay in the prompt, because a design changes no
# profile. These lines therefore say that they come first.
PROMPT = """## Lists with show_list and change_list

These rules take the place of every LISTS rule above. `memory list show` and
the fields of `change_list` named there do not exist any more.

```
LISTS:
  read a list                       -> show_list; the items not known yet -> show_list first, then change_list
  name an item                      -> by its id from show_list or an earlier answer, else by its name
  bought|have it|done               -> change_list: action tick, on the list that has the item
  write it down|we need it (again)  -> change_list: action add; a ticked item of that name comes back
     list has sections              -> give each new item its section
  not needed any more               -> change_list: action remove
  belongs elsewhere                 -> change_list: action move
  not bought after all              -> change_list: action untick
  a name fits several open items    -> ask which one; until they answer, change only what is clear
  after a call                      -> say only what its answer confirms
```"""


# ── The design, as the bench loads it ─────────────────────────────────────

class Design:
    """The typed tools and the core they work on, seeded from a case's lists.

        design = Design({"groceries": {"Kühlregal": ["Milch"]}})
        [tool.name for tool in design.typed_tools]     # ["show_list", "change_list"]
    """

    def __init__(self, seed: Mapping[str, Mapping[str, list[str]]]):
        self._core = Lists(seed)
        self.typed_tools = (
            TypedTool(SHOW_LIST, _show_line, self._show, replaces=("memory list show",)),
            TypedTool(CHANGE_LIST, _change_line, self._change, prompt=PROMPT,
                      replaces=tuple(f"memory list {action}" for action in PREFERS)))

    def lists(self) -> dict[str, dict[str, dict]]:
        """The lists as the judge reads them: `{list: {item: fields}}`."""
        return {slug: {item.name: {"ticked": bool(item.ticked), "section": item.section or "",
                                   "people": [], "date": ""} for item in shown.items}
                for slug, shown in self._core.lists.items()}

    async def _show(self, fields: dict, _turn: Turn) -> Result:
        answer = self._core.show(text_of(fields, "list"))
        text = json.dumps(answer, ensure_ascii=False)
        shown = Result(text, error="error" in answer)
        return Result(text, shown.error, ((_show_line(fields), shown),))

    async def _change(self, fields: dict, _turn: Turn) -> Result:
        """Run the call, and name what it did to the runtime.

        The items it reached are one change that worked. A refused call and
        the names it could not act on are one that failed. A name that fits several
        items is neither, because the model asks about it.
        """
        change = self._core.change(fields)
        text = json.dumps(change.answer, ensure_ascii=False)
        parts = [(_line(fields, slug, names), Result(text)) for slug, names in change.reached.items()]
        if change.missed or "error" in change.answer:
            reason = change.answer.get("error") or f"not changed: {', '.join(change.missed)}"
            parts.append(("memory list", Result(reason, error=True, loose=True,
                                                items=tuple(change.missed))))
        return Result(text, any(part.error for _, part in parts), tuple(parts))


# ── The call as a command line ────────────────────────────────────────────
# The status line, the receipt and the record read a call as such a line.

def _show_line(fields: dict) -> str:
    return shlex.join(["memory", "list", "show", *filter(None, [text_of(fields, "list")])])


def _change_line(fields: dict) -> str:
    return _line(fields, text_of(fields, "list"), [name for name, _ in entries_of(fields)])


def _line(fields: dict, slug: str, names: list[str]) -> str:
    """The line for `names` on the list `slug`, with every option of the call.

    The runtime runs a change with the same words only once in a turn. The
    options therefore tell one call from another.
    """
    options = [word for flag in ("all", "new_section") if flag_of(fields, flag)
               for word in [f"--{flag.replace('_', '-')}"]]
    sections = [section for _, section in entries_of(fields)]
    for option, values in (("--section", [*sections, text_of(fields, "section"), text_of(fields, "to_section")]),
                           ("--to", [text_of(fields, "to_list")]), ("--except", names_of(fields.get("except")))):
        options += [word for value in values if value for word in (option, value)]
    return shlex.join(filter(None, ["memory", "list", text_of(fields, "action"), slug, *names, *options]))
