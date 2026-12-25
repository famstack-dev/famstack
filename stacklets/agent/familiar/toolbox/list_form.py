"""The answer to a list command that carries the fields of the `remind` tool.

`remind` takes fields (`{"action": "add", "text": "..."}`), and a list
command takes words. Qwen3.5-9B mixes the two up: it sends the reminder's
fields under the name of a list command.

    stack memory list add   {"action": "add", "text": "Milk, Greek yogurt"}

Such a call cannot run, because the command has no option `action` and no
field names the list. The CLI answers it with its usage text, which does not
show the form a call needs. This answer shows that form instead:

    list_form(["memory", "list", "add"], {"action": "add", "text": "Milk, Greek yogurt"})
    # ('memory list add', 'Error: nothing ran. ... {"args": ["memory", "list", "add", "groceries", ...]}.')

It is an error and never a repaired command. An item's own text can hold a
comma, and a guessed list puts the item where nobody looks for it. The error
asks for the call again, because the model often ends its turn after an error.
"""

from __future__ import annotations

import json

__all__ = ["REMINDER_FIELDS", "list_form"]

# The fields of the `remind` tool that a list command does not have.
REMINDER_FIELDS = ("action", "text")
_LIST_COMMAND = ["memory", "list"]


def list_form(words: list[str], arguments: dict) -> tuple[str, str] | None:
    """The command that was meant and the error that shows its form. None when
    the call is no list command or lacks one of the `REMINDER_FIELDS`.

    `words` are the command's words without these fields. A command that ends
    before its verb gets the verb from `action`:

        >>> list_form(["memory", "list"], {"action": "tick", "text": "Milk"})[0]
        'memory list tick'
        >>> list_form(["memory", "list", "add"], {"text": "Milk"}) is None
        True
    """
    if words[:2] != _LIST_COMMAND or not all(name in arguments for name in REMINDER_FIELDS):
        return None
    named = words[2:3] if words[2:3] and not words[2].startswith("-") else [str(arguments["action"])]
    command = [*_LIST_COMMAND, *named]
    form = json.dumps({"args": [*command, "groceries", "Milk", "Greek yogurt"]})
    return " ".join(command), (
        'Error: nothing ran. A list command has no fields "action" and "text". Send the call again with its '
        f'words in "args": the command, the list\'s name, then each item as its own entry, for example {form}.')
