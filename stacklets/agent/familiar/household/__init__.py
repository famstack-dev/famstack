"""The household tools: reminders, list items and messages to a person.

This package schedules or removes chat and spoken reminders (`remind`,
`remind_tool`). It reads them for a message about one (`reminders_asked`).
It changes list items (`list_tool`) and sends a note to one person of the
family (`send_tool`). All of them use a `CommandRunner`. A tick of list
items goes through the `Lists` port.

    from familiar.household import list_tool, remind_tool

    typed = [remind_tool(runner), list_tool(runner, lists, tool)]

This package exists because these are household domain tools
above the generic command layer. It depends only on
`familiar.kernel` and `familiar.toolbox`. Other packages import only the names
listed in `__all__`.
"""

from __future__ import annotations

from .list_fields import list_line
from .lists import HELP as LIST_HELP
from .lists import USAGE as LIST_USAGE
from .lists import list_tool
from .reminders import (
    HELP as REMIND_HELP,
)
from .reminders import (
    SCHEMA as REMIND_SCHEMA,
)
from .reminders import (
    SPOKEN as REMIND_SPOKEN,
)
from .reminders import (
    USAGE as REMIND_USAGE,
)
from .reminders import (
    remind,
    remind_line,
    remind_tool,
    reminders_asked,
    removal_lines,
    schedule_line,
    schedule_lines,
    spoken_text,
)
from .sending import send_tool

__all__ = [
    "LIST_HELP",
    "LIST_USAGE",
    "REMIND_HELP",
    "REMIND_SCHEMA",
    "REMIND_SPOKEN",
    "REMIND_USAGE",
    "list_line",
    "list_tool",
    "remind",
    "remind_line",
    "remind_tool",
    "reminders_asked",
    "removal_lines",
    "schedule_line",
    "schedule_lines",
    "send_tool",
    "spoken_text",
]
