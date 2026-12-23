"""Answerers: the chain that answers a message, fastest first.

Each incoming message passes through a chain of answerers in order. Courtesy
replies run first, then direct "!" commands. The model turn loop runs
last.

    from familiar.answering import (
        Answerers,
        CourtesyAnswerer,
        DirectCommands,
        DirectCommandsAnswerer,
        ModelTurn,
    )

    chain = Answerers([CourtesyAnswerer(courtesy, plugins),
                       DirectCommandsAnswerer(direct),
                       ModelTurn(model, tools)])
    result = await chain.answer(turn, conversation)

This package exists because the answerers that need no model and the chain
decide who handles a turn before the model runs. It depends on
`familiar.kernel`, `familiar.loop`, `familiar.toolbox` and type-only on
`familiar.presence` and `familiar.sessions`. Other packages
import only the names listed in `__all__`.
"""

from __future__ import annotations

from .answerers import Answerer, Answerers, CourtesyAnswerer
from .direct_commands import (
    FORGET,
    PREFIX,
    DirectCommands,
    DirectCommandsAnswerer,
    Runner,
    help_for,
    tools_runner,
)
from .model_turn import ModelTurn

__all__ = [
    "FORGET",
    "PREFIX",
    "Answerer",
    "Answerers",
    "CourtesyAnswerer",
    "DirectCommands",
    "DirectCommandsAnswerer",
    "ModelTurn",
    "Runner",
    "help_for",
    "tools_runner",
]
