"""The agent's list file, written as `stack up agent` writes it.

The adapter reads the commands it offers from the list file that the agent's
start hook writes (`stack.agent.commands`). Every test that builds the bot
first runs that hook on a throwaway instance. The bot then reads the same
file that an install gives it:

    session_dir = start_agent(tmp_path)                 # tmp_path/data/agent/bot
    AgentBot(..., session_dir=str(session_dir))

The instance has no AI server. Therefore the hook stops after the list.
The tests need nothing more from it.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from stack.stack import Stack
from stack.stacklet_code import load

from .paths import FAMILIAR, FAMSTACK


def start_agent(root: Path, *, speech: bool = True, data: str = "data",
                extensions: Path | None = None, allow: str = "") -> Path:
    """Run the agent's start hook on an instance in `root`.

    Returns the login folder with the list file it wrote (`<data>/agent/bot`).

    `speech=False` writes `[ai] speech = false`, the instance where nothing speaks.
    `extensions` is the instance's folder of extensions, and `allow` the one
    entry of `[agent] allow`.
    """
    data_dir = root / data
    (root / ".stack").mkdir(parents=True, exist_ok=True)
    (root / "stack.toml").write_text(
        f'[core]\ndata_dir = "{data_dir}"\n'
        + (f'extension_dirs = ["{extensions}"]\n' if extensions else "")
        + f'[ai]\n{"" if speech else "speech = false"}\n'
        + (f'[agent]\nallow = ["{allow}"]\n' if allow else ""))
    ctx = SimpleNamespace(stack=Stack(FAMSTACK, data_dir, instance_dir=root),
                          env={"AGENT_DATA_DIR": str(data_dir / "agent"), "AGENT_OPENAI_URL": ""})
    on_start = load(FAMILIAR, FAMILIAR / "hooks" / "on_start.py")
    with pytest.raises(RuntimeError, match="No AI server"):
        on_start.run(ctx)
    return data_dir / "agent" / "bot"
