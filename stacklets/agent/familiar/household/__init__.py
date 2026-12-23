"""The family's lists and reminders built on the command runner port.

This package resolves family list names and titles (`Lists`) and schedules or
removes chat and spoken reminders (`remind`, `remind_tool`) through a
`CommandRunner`.

    from familiar.household import Lists, remind_tool

    lists = Lists.at(vault)
    lists.slug_for("Groceries list") # "groceries"
    tool = remind_tool(runner)

This package exists because list lookup and reminder scheduling are household
domain tools above the generic command layer. It depends only on
`familiar.kernel` and `familiar.toolbox`. Other packages import only the names
listed in `__all__`.
"""

from __future__ import annotations

from .lists import Lists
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
    removal_lines,
    schedule_line,
    schedule_lines,
    spoken_text,
)

__all__ = [
    "REMIND_HELP",
    "REMIND_SCHEMA",
    "REMIND_SPOKEN",
    "REMIND_USAGE",
    "Lists",
    "remind",
    "remind_line",
    "remind_tool",
    "removal_lines",
    "schedule_line",
    "schedule_lines",
    "spoken_text",
]
