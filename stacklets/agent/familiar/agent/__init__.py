"""Builds the agent, decides when to answer and orchestrates a turn.

This package sits at the top of the engine. `build_agent` is the composition
root that wires every package from `Settings` and `Ports`. `Activation` decides
whether to answer a message, and `Agent` runs the steps of one turn in order.

    from familiar.agent import Agent, Settings, build_agent

    agent = build_agent(settings, ports)
    await agent.start()
    result = await agent.answer(message)

This package exists so wiring, activation and turn orchestration stay at the
top of the dependency graph and no lower package imports them. Other packages
import only the names listed in `__all__`.
"""

from __future__ import annotations

from .activation import (
    WINDOW_SECONDS,
    Activation,
    Command,
    DirectChat,
    Named,
    OpenQuestion,
    OwnThread,
    ReplyToAgent,
    Trigger,
    Verdict,
    VoiceRoom,
    asks,
)
from .agent import Agent
from .assembly import build_agent
from .settings import CONTEXT_WAIT_SECONDS, Settings

__all__ = [
    "CONTEXT_WAIT_SECONDS",
    "WINDOW_SECONDS",
    "Activation",
    "Agent",
    "Command",
    "DirectChat",
    "Named",
    "OpenQuestion",
    "OwnThread",
    "ReplyToAgent",
    "Settings",
    "Trigger",
    "Verdict",
    "VoiceRoom",
    "asks",
    "build_agent",
]
