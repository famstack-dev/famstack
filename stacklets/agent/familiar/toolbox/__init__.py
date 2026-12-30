"""Commands the agent can run, their metadata table, skills and change reporting.

The agent acts through `stack` command lines and typed tools. This package owns
the command table and Agent Skills discovery. It also handles tool dispatch
over a `CommandRunner` port and change reporting for failures and
confirmations, and it knows which links a command printed.

    from familiar.toolbox import CommandTable, Reporter, Skills, Tools

    table = CommandTable.discover(command_roots, status_dir, tool="stack")
    tools = Tools(runner, commands=commands, skills=skills, table=table)
    result = await tools.call("stack", {"command": "memory list show groceries"}, turn)

This package exists because command parsing, tool execution, skills and change
sentences share the command table. It depends on `familiar.kernel`, and on
`familiar.model` for the size of a picture. Other packages import only the names
listed in `__all__`.
"""

from __future__ import annotations

from .arguments import whole_texts
from .changes import REASON_CHARS, Changes, Reporter
from .commands import ANY, OWN_STATUS, Command, CommandTable, command_argv
from .printed_links import links_in, with_printed_links
from .skills import Skill, Skills, read_skill
from .tools import RESULT_CHARS, UNCONVERTED, Local, Result, Tools, TypedTool, run_command

__all__ = [
    "ANY",
    "OWN_STATUS",
    "REASON_CHARS",
    "RESULT_CHARS",
    "UNCONVERTED",
    "Changes",
    "Command",
    "CommandTable",
    "Local",
    "Reporter",
    "Result",
    "Skill",
    "Skills",
    "Tools",
    "TypedTool",
    "command_argv",
    "links_in",
    "read_skill",
    "run_command",
    "whole_texts",
    "with_printed_links",
]
