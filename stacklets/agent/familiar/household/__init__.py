"""The family's reminders, built on the command runner port.

This package schedules or removes chat and spoken reminders (`remind`,
`remind_tool`) through a `CommandRunner`.

    from familiar.household import remind_tool

    tool = remind_tool(runner)

This package exists because reminder scheduling is a household domain tool
above the generic command layer. It depends only on
`familiar.kernel` and `familiar.toolbox`. Other packages import only the names
listed in `__all__`.
"""

from __future__ import annotations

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
    "remind",
    "remind_line",
    "remind_tool",
    "removal_lines",
    "schedule_line",
    "schedule_lines",
    "spoken_text",
]
