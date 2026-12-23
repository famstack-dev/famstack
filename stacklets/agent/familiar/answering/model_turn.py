"""The model turn: the last answerer, which takes every message.

The chain of answerers asks the model last (`familiar.answering.answerers`).
The model turn runs the agent loop (`familiar.loop`): the model answers,
with the commands it asks for. Its `answered_by` is "".

    turn_answerer = ModelTurn(model, tools, plugins=plugins, reporter=reporter,
                              timeout=300.0, turn_seconds=480.0)
    result = await turn_answerer.answer(turn, conversation)
    result.calls       # 2: one call ran a command, the second answered
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from typing_extensions import override

from ..kernel import Plugins, Turn, TurnResult
from ..loop import run_turn
from ..toolbox import Reporter, Tools

if TYPE_CHECKING:
    from ..kernel import Model
    from ..sessions import Conversation

__all__ = ["ModelTurn"]


class ModelTurn:
    """The agent loop: the model answers, with the commands it asks for (`familiar.loop`).

    It takes every message.

    The turn's `prompt` is the shared prompt read at its start. `told` are sentences the runtime told first (a courtesy
    preface). `timeout` bounds each model call. `turn_seconds` bounds the
    whole turn from its start. A turn whose model fails twice raises
    `TurnFailed`. A turn that runs out of time raises it too.

        ModelTurn(model, tools, plugins=plugins, reporter=reporter)
        # "what's on the groceries list?" -> TurnResult(answer="Milk and eggs.", calls=2)
    """

    name = ""

    def __init__(self, model: Model, tools: Tools, *, plugins: Plugins | None = None,
                 reporter: Reporter | None = None, timeout: float | None = None,
                 turn_seconds: float | None = None):
        self.model, self.tools = model, tools
        self.plugins, self.reporter, self.timeout = plugins or Plugins(), reporter, timeout
        self.turn_seconds = turn_seconds

    @override
    async def answer(self, turn: Turn, conversation: Conversation) -> TurnResult:
        return await run_turn(self.model, self.tools, turn.prompt, conversation, turn,
                              plugins=self.plugins, reporter=self.reporter, told=turn.told,
                              timeout=self.timeout,
                              deadline=turn.started + self.turn_seconds if self.turn_seconds
                              else None)
