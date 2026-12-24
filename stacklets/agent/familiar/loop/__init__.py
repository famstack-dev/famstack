"""One turn of the agent: turn setup and the model-and-tool loop.

`Turns` adds an incoming `Message` to its `Conversation` with timestamp,
language and sender context and builds a `Turn`. `run_turn` then asks the
model, runs each requested tool call and returns a `TurnResult` or raises
`TurnFailed`.

    from familiar.loop import Turns, run_turn

    turn = await turns.begin(message, conversation, readiness)
    result = await run_turn(model, tools, turn.prompt, conversation, turn)

This package exists because preparing a turn and stepping through its model
calls form the execution core of one reply. It depends on `familiar.cache`
(types), `familiar.kernel`, `familiar.model`, `familiar.presence`,
`familiar.sessions` and `familiar.toolbox`. Other packages import only the
names listed in `__all__`.
"""

from __future__ import annotations

from .calls import TRUNCATED
from .loop import (
    CAP_ANSWER,
    CLAIM_NOTE,
    EARLIER_RESULTS_NOTE,
    MAX_CALLS,
    StepHook,
    already_told,
    run_turn,
)
from .turns import ANSWER_LANGUAGE, TEXT_ROOM, VOICE_ROOM, Turns

__all__ = [
    "ANSWER_LANGUAGE",
    "CAP_ANSWER",
    "CLAIM_NOTE",
    "EARLIER_RESULTS_NOTE",
    "MAX_CALLS",
    "TEXT_ROOM",
    "TRUNCATED",
    "VOICE_ROOM",
    "StepHook",
    "Turns",
    "already_told",
    "run_turn",
]
