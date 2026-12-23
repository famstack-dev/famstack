"""The answerers: who answers a message, the fastest first.

A message is answered by the first answerer that takes it. Each one
either answers or passes the message on. The model turn comes last,
because it takes every message (chain of responsibility):

    message ──► courtesy ──► direct commands ──► model turn
                "thanks!"    "!memory list      everything
                             show groceries"    else

| Answerer | Takes | Without the model | `answered_by` |
|---|---|---|---|
| `CourtesyAnswerer` | a thank-you and nothing else, in a voice room | yes | "courtesy" |
| `DirectCommandsAnswerer` | a message that starts with "!" (`familiar.answering.direct_commands`) | yes | "direct" |
| `ModelTurn` | every message (`familiar.answering.model_turn`) | no | "" |

    answerers = Answerers([CourtesyAnswerer(courtesy, plugins),
                           DirectCommandsAnswerer(direct),
                           ModelTurn(model, tools, plugins=plugins, reporter=reporter)])
    result = await answerers.answer(turn, conversation)
    result.answered_by       # "direct" for "!memory list show groceries"

The conversation already holds the person's message when an answerer is
asked (`familiar.loop.turns`). An answerer that passes leaves the conversation
as it found it. The next one then starts from the same history.

A message with a photo goes to the model: only the model can look at it.

Which of the plugins' events an answerer sends (`familiar.kernel.plugins`):

| Answerer | Events |
|---|---|
| `CourtesyAnswerer` | the start and its phrase as a told sentence (voice mode says it), then the answer and the end |
| `DirectCommandsAnswerer` | none: its answer is the command's output |
| `ModelTurn` | all of them |
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Protocol

from typing_extensions import override

from ..kernel import Plugins, Turn, TurnResult

if TYPE_CHECKING:
    from ..presence import Courtesy
    from ..sessions import Conversation

__all__ = ["Answerer", "Answerers", "CourtesyAnswerer"]


class Answerer(Protocol):
    """One way to answer a message: a `TurnResult`, or None to pass it on.

        class Weather:
            name = "weather"
            async def answer(self, turn, conversation):
                return None if "weather" not in turn.message else TurnResult(answer="Sunny.")
    """

    name: str

    async def answer(self, turn: Turn, conversation: Conversation) -> TurnResult | None:
        """The answer to the turn's message, or None to pass it on."""
        ...


class Answerers:
    """The answerers, asked in order. The first answer wins.

    The last answerer must take every message: `ModelTurn` does.

        answerers = Answerers([DirectCommandsAnswerer(direct), ModelTurn(model, tools)])
        (await answerers.answer(turn, conversation)).answered_by     # "" for the model
    """

    def __init__(self, answerers: Sequence[Answerer]):
        self.answerers = list(answerers)

    async def answer(self, turn: Turn, conversation: Conversation) -> TurnResult:
        """The first answer to the turn's message, with the name of who answered.

        A `TurnFailed` from an answerer goes to the caller.
        """
        for answerer in self.answerers:
            result = await answerer.answer(turn, conversation)
            if result is not None:
                result.answered_by = result.answered_by or answerer.name
                return result
        raise AssertionError("the last answerer takes every message")

    async def greet(self, turn: Turn, conversation: Conversation) -> TurnResult:
        """The bot's first words in a room: always the model's, never a fast answer.

            await answerers.greet(turn, conversation)    # TurnResult(answer="Hello! ...")
        """
        return await self.answerers[-1].answer(turn, conversation)


class CourtesyAnswerer:
    """A thank-you and nothing else in a voice room, answered at once from the phrase book.

    The phrase goes into the conversation as the runtime's message. It is
    told as the runtime tells a change: voice mode says it at once. A
    thank-you in any other room passes on to the model.

        CourtesyAnswerer(Courtesy(), plugins)
        # "Thanks a lot!" in the living room, a voice room
        #   -> TurnResult(told=["You're welcome."], answer="")
        # "Thanks a lot!" in the kitchen -> None: the model answers it
    """

    name = "courtesy"

    def __init__(self, courtesy: Courtesy, plugins: Plugins):
        self.courtesy, self.plugins = courtesy, plugins

    @override
    async def answer(self, turn: Turn, conversation: Conversation) -> TurnResult | None:
        if not turn.voice_room or turn.photos or \
                not (said := self.courtesy.reply(turn.message, turn.language)):
            return None
        conversation.append({"role": "assistant", "content": said},
                            details={"provider": conversation.namespace, "model": "courtesy"})
        result = TurnResult(answer="", told=[said], notes={"courtesy": self.courtesy.last})
        # The reply is in the thank-you's language, which a bare "danke!" does not
        # tell the detector: without this the house's English voice reads "Gern
        # geschehen."
        turn = replace(turn, language=self.courtesy.last["language"])
        await self.plugins.agent_start(turn)
        await self.plugins.told(said, turn)
        result.spoken = await self.plugins.answer_ready("", turn)
        await self.plugins.agent_end(result, turn)
        return result
