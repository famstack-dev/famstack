"""Takes the model's replies into a turn, one after the other.

Between the model's text and the turn stand three questions. Did the server
break off (`familiar.loop.model_call`)? Was the text a command line
(`familiar.loop.written_commands`)? Does it claim a change that no command made
(`familiar.loop.claims`)? This module asks them in this order. The loop then only
runs the calls of a reply or ends the turn with its text.

    replies = Replies(model, tools, prompt, conversation, turn, result, changes=changes)
    reply = await replies.next()     # None: held back, the model gets one more try
    replies.unmade                   # the runtime's sentence, once the second try failed too

A reply that is held back is not in the conversation, because the model copies
what it reads there. A note takes its place, which says that nothing is changed.
"""

from __future__ import annotations

from ..kernel import Turn, TurnResult
from ..model import Model, Reply
from ..sessions import Conversation, Prompt
from ..toolbox import Changes, Tools
from .claims import NUDGE, Claims, nothing_changed
from .model_call import call_model, details_of
from .written_commands import as_meant

__all__ = ["Replies"]


class Replies:
    """The replies of one turn. Each is counted in `result` and added to the conversation.

        reply = await Replies(model, tools, prompt, talk, turn, result, changes=changes).next()
    """

    def __init__(self, model: Model, tools: Tools, prompt: Prompt, conversation: Conversation,
                 turn: Turn, result: TurnResult, *, changes: Changes | None = None,
                 timeout: float | None = None, deadline: float | None = None):
        self._model, self._tools, self._prompt = model, tools, prompt
        self._conversation, self._turn, self._result = conversation, turn, result
        self._changes, self._timeout, self._deadline = changes, timeout, deadline
        self._claims = Claims(model, turn, deadline)
        self._claimed = ""
        # What the turn answers when the model changed nothing on its second try either.
        self.unmade = ""

    async def next(self) -> Reply | None:
        """The model's next reply, or None when it claims a change that no command made."""
        self._conversation.saw(self._prompt.system, self._prompt.tool_list)
        reply = as_meant(await call_model(self._model, self._prompt, self._conversation,
                                          self._timeout, self._deadline, self._turn.pace),
                         self._tools, self._conversation)
        self._result.calls += 1
        self._result.usage.append(reply.usage)
        if await self._held_back(reply):
            return None
        self._conversation.append(reply.message, details=details_of(self._model, reply))
        return reply

    async def _held_back(self, reply: Reply) -> bool:
        """Whether the reply is a claim. The first one is answered with a note to the
        model. After it, any text without a change gives `unmade`. An answer to
        a question that the turn read for is never a claim, on both tries."""
        if reply.tool_calls or not self._changes or not self._changes.none_tried:
            return False
        if self._claimed:
            stands = await self._claims.answers_a_read()
            self._note_checks()
            if not stands:
                self.unmade = nothing_changed(self._turn, self._claimed)
            return not stands
        claim = await self._claims.made_by(reply.text)
        self._note_checks()
        if claim:
            self._claimed = reply.text
            self._conversation.append({"role": "user", "content": NUDGE + self._turn.reminder},
                                      injected=f"{self._conversation.namespace}.unmade-change")
        return claim

    def _note_checks(self) -> None:
        """Keep what the model was asked about the turn, for the turn record."""
        for name, check in (("message_check", self._claims.message_record),
                            ("claim_check", self._claims.record)):
            if check:
                self._result.notes[name] = check
