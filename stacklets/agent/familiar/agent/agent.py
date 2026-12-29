"""The Agent: the orchestrator that answers a message with a turn.

The `Agent` knows the order of a turn and nothing about how each step
works. It holds the parts of familiar and calls them.

Activation decides whether to answer. The conversations hold the room's
history for the turn. The prompt cache says what the engine has cached.
The turns make the `Turn`, and the answerers answer. The channel delivers,
and the records keep what happened.

It has no input or output of its own: an adapter (the Matrix bot) gives
it a `Message`, and the `Channel` port delivers the result.

```python
agent = build_agent(settings, ports)       # familiar.agent.assembly
await agent.start()                         # calibrate, warm the recent conversations
result = await agent.answer(message)        # delivered already; None when it stays quiet
await agent.tidy()                          # every minute: compact and warm quiet ones
```

For example, a user writes "Stacky, add milk to the groceries list":

    activation        answers: the message names the bot
    conversations     hold the room's conversation for this turn
    channel           resolves what the message refers to: a photo, a thread's root
    cache             ready: its history is cached, the wait is short
    turns             begin: the message goes into the conversation with its context
    answerers         courtesy and direct commands pass; the model turn calls
                      `change_list` to add milk to groceries; the model confirms
                      "Milk is on the list now."
    channel           delivers it to the room
    activation        hears what the bot said (an open question waits for its answer)
    records           keep the turn, with the events the channel sent
    -> TurnResult(told=[], answer="Milk is on the list now.")

Each step is a part with its own module and tests. The Agent is the
table of contents that calls them. A channel is an adapter around it
(ports and adapters, `familiar.kernel.ports`). A decision the Agent starts to
make belongs in a part.

The Agent keeps these promises (the failure table of the developer guide,
`docs/README.md`):

- **One turn per conversation at a time.** A second message in a
  conversation whose turn still runs waits for it and is answered after
  it, in order. Messages in other conversations do not wait. The hold
  covers the delivery and the record too, and keeps the warm-up away.
- **A slow turn holds nobody up.** A turn that still runs after 15 seconds
  goes on in the background, and `answer` returns
  (`familiar.agent.promotion`). No call of `answer` waits for a background
  turn, because a channel may hand over one message at a time.
- **Nothing for a message it does not answer.** Such a message gets no
  turn and no record, and its conversation stays unchanged. Nothing is
  fetched, because the channel resolves a photo or a thread's root only
  after activation.
- **Never a half answer, never silence.** A turn that cannot be answered
  delivers what it did before (a change that worked). It records the turn
  as failed and raises `TurnFailed`. The adapter says so in its channel.
  For a turn in the background, `Channel.failed` says it. When a restart
  cuts such a turn, the next start says it (`tell_cut_answers`).
- **Never waiting for the cache.** A message that comes while calibration
  or a warm-up runs is answered at once. The prompt cache counts that as a
  long wait.
- **A message is added once.** A message the channel gives again (a
  replay after a restart) is answered, but not added to its conversation
  a second time.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ..kernel import Message, TurnFailed, TurnResult
from .promotion import Job, Markers, Promotion

if TYPE_CHECKING:
    from ..answering import Answerers
    from ..cache import PromptCache
    from ..kernel import Channel, Plugins, Turn
    from ..loop import Turns
    from ..sessions import Conversation, Conversations, Records
    from .activation import Activation

__all__ = ["Agent"]

_log = logging.getLogger("agent.agent")


class Agent:
    """Answers messages by calling its parts in the order of a turn.

    `familiar.agent.assembly.build_agent` makes the parts. Build an Agent
    with it. A test may pass fakes.

        agent = build_agent(settings, ports)
        result = await agent.answer(Message(room="!kitchen:simpson", sender="@marge:simpson",
                                            text="what's on the groceries list?",
                                            audience=("marge", "homer"), named=True))
        result.text      # "Milk and eggs."
    """

    def __init__(self, *, activation: Activation, conversations: Conversations,
                 cache: PromptCache, turns: Turns, answerers: Answerers, channel: Channel,
                 records: Records, plugins: Plugins):
        self.activation = activation
        self.conversations = conversations
        self.cache = cache
        self.turns = turns
        self.answerers = answerers
        self.channel = channel
        self.records = records
        self.promotion = Promotion(conversations, plugins, channel,
                                   Markers(records.folder / "background"),
                                   language_of=turns.language_of)

    async def start(self) -> None:
        """Calibrate the shared prompt and warm the recent conversations.

        A channel runs it in the background of its own start: `answer` does
        not wait for it. A context source that is down is waited for
        briefly, then the agent starts without the shared context and `tidy`
        fills it in later.

            asyncio.create_task(agent.start())     # and go on receiving messages
        """
        await self.cache.start()

    async def tell_cut_answers(self) -> None:
        """Tell each room whose late answer a restart cut to ask again.

        A channel calls it at its start, once it can post and before it
        hands over the first message.

            await agent.tell_cut_answers()     # nothing to tell: nothing is posted
        """
        await self.promotion.tell_cut_answers()

    async def stop(self) -> None:
        """End the turns that still run. A channel calls it when it stops.

            await agent.stop()     # after the last message, before the program ends
        """
        await self.promotion.stop()

    async def answer(self, message: Message) -> TurnResult | None:
        """Answer `message` and deliver the result.

        None when activation says stay quiet, and when the answer comes
        later: the turn is slow, or its conversation has a background turn.

        Raises `TurnFailed` when the turn could not be answered, after it
        delivered and recorded what the turn did before. An answer the
        channel could not deliver raises the channel's error.

            await agent.answer(Message(room="!kitchen:simpson", sender="@marge:simpson",
                                       text="add milk to the groceries list",
                                       audience=("marge", "homer"), named=True))
            # TurnResult(answer="Milk is on the list now.", ...)
        """
        if not await self.activation.answers(message):
            return None
        if message.conversation in self.conversations.promoted:
            return await self.promotion.queue(message, self._turn)
        return await self.promotion.promote_when_slow(message, self._turn)

    async def _turn(self, job: Job) -> TurnResult:
        """One turn, from the hold on its conversation to its record."""
        message = job.message
        async with self.conversations.hold(message) as conversation:
            message = await self.channel.resolve(
                message, new_thread=bool(message.thread) and not conversation.messages)
            readiness = self.cache.ready(conversation)
            turn = await self.turns.begin(message, conversation, readiness)
            job.began(turn)
            try:
                result = await self.answerers.answer(turn, conversation)
            except TurnFailed as failure:
                await job.ready()
                await self._deliver(message, turn, conversation, failure.partial, failed=True)
                raise
            await job.ready()
            await self._deliver(message, turn, conversation, result)
            self.activation.agent_said(message.room, to=message.sender, text=result.text)
            return result

    async def greet(self, room: str, *, room_name: str, audience: tuple[str, ...]) -> TurnResult | None:
        """Say what the bot is for in a room that just invited it. None in a known room.

        One ordinary model turn on the context source's greeting, delivered
        like any answer. A greeting that fails is logged and not said.

            await agent.greet("!kitchen:simpson", room_name="Kitchen", audience=("marge", "homer"))
            # TurnResult(answer="Hello! In this room I keep your groceries list ...")
        """
        message = Message(room=room, sender="", text="", audience=audience, room_name=room_name)
        async with self.conversations.hold(message) as conversation:
            if conversation.messages:
                return None
            try:
                turn = await self.turns.begin_greeting(message, conversation,
                                                       self.cache.ready(conversation))
                result = await self.answerers.greet(turn, conversation)
            except Exception as e:  # noqa: BLE001  (a greeting is a courtesy)
                _log.warning("greeting in %s failed: %s", room, e)
                return None
            if result.text:
                await self.channel.deliver(message, result)
            return result

    async def tidy(self) -> None:
        """Compact the conversations that went quiet over their budget, and warm them.

        A channel calls it about once a minute. After a start without the
        shared context, it also fills the context in once its source answers.

            while True:
                await asyncio.sleep(60)
                await agent.tidy()
        """
        await self.cache.tidy()

    def feedback(self, room: str, said) -> None:
        """Record feedback on a turn next to that turn.

        `said` is what the channel read (`familiar.sessions.feedback.Feedback`). An
        event that no turn holds is left alone. Feedback is a reaction, an
        edit, a deletion or a reply. It is never answered here. A reply that
        should be answered comes to `answer` as well.

            agent.feedback("!kitchen:simpson", Feedback(kind="reaction", judges="$answer", ...))
        """
        self.records.feedback(room, said)

    async def _deliver(self, message: Message, turn: Turn, conversation: Conversation,
                       result: TurnResult, *, failed: bool = False) -> None:
        """Hand the result to the channel, and record the turn with the events it sent.

        A failed turn that did nothing yet delivers nothing: the adapter
        says the turn failed. A result the channel could not deliver raises,
        and its turn is on record as failed.
        """
        sent: list[str] = []
        try:
            if result.text or not failed:
                sent = await self.channel.deliver(message, result)
        except BaseException:  # a stop during the delivery too
            failed = True
            raise
        finally:
            self.records.keep(turn, conversation, result, sent=sent, failed=failed)
