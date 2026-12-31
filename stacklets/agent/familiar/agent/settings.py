"""What a bot is, as the engine reads it: `Settings`.

A channel (the Matrix bot) reads its own configuration and fills one
`Settings`. `build_agent` makes every part from it and from the ports
(`familiar.agent.assembly`). Settings hold values only: names, folders,
budgets and switches. What talks to the outside comes through the ports.

    settings = Settings(records=Path("/data/familiar/stacky"), profile=Path("profiles/stacky"),
                        name="Stacky", tool="stack", namespace="famstack", language="en",
                        plugins=("personality", "aloud"))
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..kernel import Ports

__all__ = ["CONTEXT_WAIT_SECONDS", "Settings"]

# How long `start` waits for a context source that does not answer yet. A
# server that boots its parts in any order has them up in this time. Because
# of this, a normal boot calibrates once, with the shared context.
CONTEXT_WAIT_SECONDS = 30.0


@dataclass(frozen=True)
class Settings:
    """What a bot is: its name, its records, its profile, its language, its plugins, its commands.

    `records` is where the runtime keeps its own files (conversations, turn
    records, calibration, the prefill log). `profile` holds the bot's rules
    (`AGENTS.md`), persona and skills. `language` is the household's: the
    bot answers in it, unless a message is long and clearly in another
    language. "" when none is set. `timezone` dates each message for the
    model.

    `tool` is the name of the agent's one command tool, which runs the
    command lines (`stack` in famstack). `namespace` is the adapter's name
    (`famstack`): the records keep the conversations and the runtime's own
    entries under it. The adapter gives both, because the engine names
    neither.

    `commands` are the command lines the agent may run, each with its help
    line. `plugins` names the plugins for every room ("personality",
    "aloud"). `command_docs` explain how each command is used, for the
    shared part of the prompt. `command_roots` are folders whose
    `*/cli/status.toml` bring status lines and change sentences for their
    commands (`familiar.toolbox.commands`). `granted_table` is a JSON file
    with the same data for commands whose folders the bot cannot read. `commit` names the code that
    answers, for the record.

    The budgets are in tokens of history. `model_timeout_seconds` bounds
    each model call. `turn_seconds` bounds a whole turn. The channel sets it
    below its own timeout (the Matrix bot: 480 s, under the bot runner's
    600 s). The reason is that a turn that runs out of time must still
    deliver and record what it did. None: no bound.

    `speak_reminders` has the house say a reminder when it is due, too
    (`familiar.household.reminders`).

        Settings(records=Path("/data/familiar/stacky"), profile=Path("profiles/stacky"),
                 name="Stacky", tool="stack", namespace="famstack", plugins=("aloud",),
                 language="de", timezone="Europe/Berlin")
    """

    records: Path
    profile: Path
    name: str
    tool: str
    namespace: str
    language: str = "en"
    timezone: str = ""
    plugins: tuple[str, ...] = ()
    commands: tuple[tuple[str, str], ...] = ()
    command_docs: tuple[str, ...] = ()
    command_roots: tuple[Path, ...] = ()
    granted_table: Path | None = None
    direct_commands: bool = True
    commit: str | None = None
    history_budget_tokens: int = 16_000
    history_limit_tokens: int = 24_000
    quiet_seconds: float = 15 * 60
    model_timeout_seconds: float = 300.0
    turn_seconds: float | None = None
    speak_reminders: bool = True
    context_wait_seconds: float = CONTEXT_WAIT_SECONDS

    def has_aloud(self, ports: Ports) -> bool:
        """Whether the bot has the `aloud` command: its plugins name it and there is a speaker.

            Settings(..., plugins=("aloud",)).has_aloud(ports_without_speaker)   # False
        """
        return ports.speaker is not None and "aloud" in self.plugins
