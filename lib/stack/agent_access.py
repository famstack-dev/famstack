"""`[agent] allow`: the stacklet commands the admin lets the agent run.

The agent reaches the CLI only through the core API's plaintext surface,
which runs a fixed set of memory, docs and speech commands. An admin
who wants it to operate something more lists that stacklet's commands
in stack.toml:

    [agent]
    allow = ["kettle"]                  # every command of the kettle stacklet
    allow = ["kettle status"]           # only this one

An entry is honoured only when its first word is a discovered stacklet
with CLI commands. Its second word, if any, must be one of them. Further
words narrow the match, as the API matches leading words. No entry can
name a framework command (`up`, `destroy`, `config`), because those are
not stacklet commands. A stacklet whose id collides with one cannot shadow
it either, because the CLI refuses to build its parser at all then.

The rule lives in `stack.agent.commands` (`judge_allow`), which also
writes the agent's list file. This module keeps only nanobot's copy of
the granted commands. On `stack up agent`, `write_command_skill` writes
them as an always-loaded skill. Each command has its own `HELP` line. It
returns the entries it refused, and the hook warns about them.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .agent_audience import outside_the_table
from .agent.commands import judge_allow
from .plugins import plugin_help, stacklet_commands

# An always-loaded nanobot skill, so the agent sees the commands without
# spending a turn on `--help`. Sorts before `zz-cache-pad`, which has to
# stay last in the prompt.
SKILL_NAME = "stack-commands"


# ── The skill the agent reads ────────────────────────────────────────────

def _command_lines(granted: list[list[str]], commands: dict) -> list[tuple[str, str]]:
    """`(stack <id> <cmd>, HELP)` per allowed command the API runs, each listed once.

    A memory or docs command the audience table does not name is left out
    (`stack.agent_audience.outside_the_table`): the API refuses it in every
    room, so the agent would be told of a command that never runs.
    """
    lines: dict[str, str] = {}
    for words in granted:
        sid = words[0]
        names = [words[1]] if len(words) > 1 else list(commands[sid])
        for name in names:
            if outside_the_table([sid, name, *words[2:]]):
                continue
            call = " ".join(["stack", sid, name, *words[2:]])
            lines.setdefault(call, plugin_help(commands[sid][name])[0] or "")
    return list(lines.items())


def _render_skill(lines: list[tuple[str, str]]) -> str:
    width = max(len(call) for call, _ in lines)
    table = "\n".join(f"  {call:<{width}}  {text}".rstrip() for call, text in lines)
    return (
        "---\n"
        f"name: {SKILL_NAME}\n"
        "description: The stack commands the admin lets me run.\n"
        'metadata: {"nanobot": {"always": true}}\n'
        "---\n"
        "# Stack commands\n\n"
        "Commands I can run with exec:\n\n"
        f"```\n{table}\n```\n"
    )


def write_command_skill(stack, workspace_dir: Path) -> list[str]:
    """Write the agent's command list into its workspace; return refused entries.

    With nothing allowed that the API runs there is no skill directory at
    all, a stale one
    included, so the agent's prompt is the same as on an instance that
    never used `[agent] allow`.
    """
    granted, refused = judge_allow(stack)
    lines = _command_lines(granted, stacklet_commands(stack))
    skill_dir = Path(workspace_dir) / "skills" / SKILL_NAME
    if not lines:
        shutil.rmtree(skill_dir, ignore_errors=True)
        return refused
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(_render_skill(lines))
    return refused
