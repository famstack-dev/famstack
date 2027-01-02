"""familiar: an agent loop for assistants that run on a local model.

familiar answers chat messages. It runs commands for the user. It can also
speak its answers aloud. It is built for local inference: a prompt laid out
for the engine's cache, and rules before model calls. It is also built for
speech: a sentence is spoken only once it is known to be true. Stacky, the assistant of famstack, is the
first bot built on it.

This package is the front door: everything an adapter needs is imported from
here, and nothing else. An adapter connects familiar to the outside world: a
chat channel, the model server, a speaker. It implements the ports, builds the
agent once, and hands it each message:

    import familiar

    ports = familiar.Ports(model=..., commands=..., lists=..., context=...,
                           channel=..., speaker=...)
    settings = familiar.Settings(records=Path("records"), profile=Path("profiles/stacky"),
                                 name="Stacky", language="en")
    agent = familiar.build_agent(settings, ports)
    await agent.start()                    # calibrate the prompt, warm recent rooms
    result = await agent.answer(message)   # a familiar.Message in, a TurnResult out

What the names are for:

| Names | What they are |
|---|---|
| `build_agent`, `Settings` | the composition root and what a bot is: its name, profile, language, plugins |
| `Agent` | the orchestrator: it answers a message, greets a room, tidies, takes feedback |
| `Model`, `CommandRunner`, `Lists`, `Speaker`, `ContextSource`, `Channel`, `FindPeople`, `Ports` | the ports an adapter implements, and their bundle |
| `Message`, `Turn`, `TurnResult`, `TurnFailed`, `Change`, `ThreadRoot` | the types that cross the border |
| `Plugin` | the interface for code that hears the events of a turn |
| `OpenAIModel`, `as_data_url` | the `Model` port over an OpenAI-compatible server, and a photo as the data URL it takes |
| `CommandTable`, `StatusLines`, `StatusLine` | the commands' status lines, for a channel that shows what a turn is doing |
| `TypedTool`, `Result` | a tool of the adapter's own that the model fills in as fields, and what a call returns |
| `Feedback` | a person's feedback on an answer |
| `LANGUAGES` | the phrase files: what an adapter writes into a room itself, in the turn's language |

Why one front door: familiar is one bounded context with its own language.
An adapter that reaches into a module couples itself to how the module
works today. Only these names are promised. Every other module is the
implementation behind them.

Where to read on: the developer guide (`docs/README.md`) explains the design.
It also shows a turn step by step and what happens when something fails.
The API reference (`docs/api/`) has one page per module.
"""

from __future__ import annotations

from .agent import Agent, Settings, build_agent
from .kernel import (
    LANGUAGES,
    Change,
    Channel,
    CommandRunner,
    ContextSource,
    FindPeople,
    Lists,
    Message,
    Model,
    Plugin,
    Ports,
    Speaker,
    ThreadRoot,
    Turn,
    TurnFailed,
    TurnResult,
)
from .model import Model as OpenAIModel
from .model import as_data_url
from .presence import StatusLine, StatusLines
from .sessions import Feedback
from .toolbox import CommandTable, Result, TypedTool

__all__ = [  # noqa: RUF022 - grouped as the table above
    "build_agent", "Settings", "Agent",
    "Model", "CommandRunner", "Lists", "Speaker", "ContextSource", "Channel", "FindPeople", "Ports",
    "Message", "Turn", "TurnResult", "TurnFailed", "Change", "ThreadRoot",
    "Plugin",
    "OpenAIModel", "as_data_url",
    "CommandTable", "StatusLines", "StatusLine",
    "TypedTool", "Result",
    "Feedback",
    "LANGUAGES",
]
