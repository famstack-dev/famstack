"""When the agent answers a message: activation.

In a direct chat every message is for the agent. In a room with several
people most messages are not. An agent that answers them all talks over
the family. An agent that answers only its name misses the natural
follow-ups, such as "Yes, those can go" after it asked.

Each rule for that is a trigger, asked in order. The first trigger with an opinion
decides. With no opinion the agent stays quiet. A decision model (one that weighs the message, the
room and who is talking) plugs in as one more trigger.

This module holds the triggers without Matrix in it. The adapter hands in
a `Message` (`familiar.kernel.types`). The `Channel` says whether an event was
the bot's own (`familiar.kernel.ports`).
The conversations say whether the bot is part of a thread
(`familiar.sessions.conversations`).

    activation = Activation.default(channel, conversations)
    verdict = await activation.decide(Message(room="!kitchen:simpson", sender="@homer:simpson",
                                              text="what's on tomorrow?",
                                              audience=("homer", "marge", "lisa")))
    if verdict.respond: ...
    activation.agent_said(room, to="@homer:simpson", text="Which list?")

A worked example in the kitchen room, where Homer, Marge and Lisa write:

    message                               trigger that decides   answer?
    Homer: "Stacky, add donuts."          named                  yes
    Stacky: "Which list, Homer?"          (agent_said opens a question to Homer)
    Homer: "The shopping list."           open-question          yes
    Marge: "I'm leaving in a minute."     none                   no
    "!memory list show groceries"         command                yes

The same messages in the living room, a voice room (`Message.voice_room`):

    Marge: "What's on the shopping list?"       voice-room       yes
    Marge: "I'm leaving in a minute."           voice-room       yes

A voice room is a room where the family talks to the agent like to a
speaker in the house. Nobody says its name first. Every message there is
for the agent, because nobody addresses it by name. The people who set
the room up chose that (the Matrix bot: `!config voice on`). The agent
does not guess it.

Every rule that has no opinion passes the message on. The order matters:
a "!" command is the bot's even in a busy room, and a direct chat or a
voice room needs no name.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from typing_extensions import override

from ..kernel import Message

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..kernel import Channel
    from ..sessions import Conversations

__all__ = ["WINDOW_SECONDS", "Activation", "Command", "DirectChat", "Named", "OpenQuestion",
           "OwnThread", "ReplyToAgent", "Trigger", "Verdict", "VoiceRoom", "asks"]

# ── What the triggers look at ─────────────────────────────────────────────


@dataclass(frozen=True)
class Verdict:
    """Whether to answer, which trigger said so, and how sure it was.

        Verdict(True, "named")          # answer: the message named the agent
        Verdict(False, "none")          # stay quiet: no trigger had an opinion
    """

    respond: bool
    by: str
    confidence: float = 1.0


class Trigger(Protocol):
    """One rule: True to answer, False to stay quiet, None for no opinion.

    A trigger that learns from what the agent says also has `agent_said`.
    An example is an open question. A trigger with a confidence of its own
    returns a `Verdict` instead of a bool.

        class Quiet:
            name = "quiet-hours"
            async def decide(self, message, channel):
                return False if is_night(message.at) and not message.named else None
    """

    name: str

    async def decide(self, message: Message, channel: Channel) -> bool | Verdict | None:
        """True to answer `message`, False to stay quiet, None for no opinion."""
        ...


# ── The triggers ──────────────────────────────────────────────────────────

class Command:
    """"!<command>" is for the bot, as with chat bots generally.

    >>> import asyncio
    >>> def said(text):
    ...     message = Message("!kitchen:simpson", "@homer:simpson", text,
    ...                       audience=("homer", "marge", "lisa"))
    ...     return asyncio.run(Command().decide(message, channel=None))
    >>> said("!memory list show groceries"), said("!!Careful"), said("Hello")
    (True, None, None)
    """

    name = "command"

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        text = message.text.lstrip()
        return True if text.startswith("!") and not text.startswith("!!") else None


class DirectChat:
    """A room with one person in it is a conversation with the agent.

    >>> import asyncio
    >>> def in_room_of(*people):
    ...     message = Message("!lisa:simpson", "@lisa:simpson", "Hello", audience=people)
    ...     return asyncio.run(DirectChat().decide(message, channel=None))
    >>> in_room_of("lisa"), in_room_of("homer", "marge", "lisa")
    (True, None)
    """

    name = "direct-chat"

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        return True if message.direct else None


class VoiceRoom:
    """In a voice room every message is for the agent, named or not.

    >>> import asyncio
    >>> def in_living_room(voice_room):
    ...     message = Message("!living-room:simpson", "@marge:simpson", "What's on tomorrow?",
    ...                       audience=("homer", "marge", "lisa"), voice_room=voice_room)
    ...     return asyncio.run(VoiceRoom().decide(message, channel=None))
    >>> in_living_room(True), in_living_room(False)
    (True, None)
    """

    name = "voice-room"

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        return True if message.voice_room else None


class Named:
    """The agent was mentioned, or the message starts with its name.

    A voice message counts the same way: its transcript must name the agent.

    >>> import asyncio
    >>> message = Message("!kitchen:simpson", "@marge:simpson", "what's on tomorrow?",
    ...                   audience=("homer", "marge", "lisa"), named=True)
    >>> asyncio.run(Named().decide(message, channel=None))
    True
    """

    name = "named"

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        return True if message.named else None


class OwnThread:
    """Inside a thread the agent is part of, nobody repeats its name.

    A thread is the agent's when it hangs off the agent's message, which
    the channel knows. It is also the agent's when the agent has a
    conversation in it, which the conversations know. Another bot's
    thread, such as a filing under its document, stays that bot's. A yes
    is kept, because a message cannot leave a thread. A no is asked again,
    because the agent can be named in it later.

        own = OwnThread(conversations)
        await own.decide(Message(..., text="And bread too", thread="$answer"), channel)
        # True: the thread hangs off the agent's answer
        await own.decide(Message(..., text="And bread too", thread="$filing"), channel)
        # None: the thread is another bot's
    """

    name = "own-thread"

    def __init__(self, conversations: Conversations) -> None:
        self.conversations = conversations
        self._ours: set[tuple[str, str]] = set()

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        if not message.thread:
            return None
        key = (message.room, message.thread)
        if key in self._ours:
            return True
        if await channel.sent_by_agent(message.room, message.thread) or \
                self.conversations.exists(message.conversation):
            self._ours.add(key)
            return True
        return None


class ReplyToAgent:
    """Tapping Reply on the agent's message answers the agent.

        await ReplyToAgent().decide(Message(..., text="Yes, those can go.",
                                            reply_to="$question"), channel)
        # True: "$question" is the agent's "Shall I delete the ticked items?"
        await ReplyToAgent().decide(Message(..., reply_to="$marge"), channel)
        # None: a reply to Marge
    """

    name = "reply-to-agent"

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        if message.reply_to and await channel.sent_by_agent(message.room, message.reply_to):
            return True
        return None


# How long a question stays open. It is long enough to read it and type an
# answer. It is short enough that a message an hour later about something
# else is not one.
WINDOW_SECONDS = 300
# A sentence that asks: up to a question mark that ends it.
_QUESTION = re.compile(r"\?(?=[\s\"'”“»«)\]*_~\U0001F300-\U0001FAFF☀-➿]*(?:\s|$))")


def asks(text: str) -> bool:
    """True when `text` asks something.

    The question can be anywhere in the message, not only at its end.
    The agent often asks and lists the choices. Then it closes with
    "Just tell me which one suits you." A rhetorical question can be taken
    for a real one. Then the asked person's next message is answered once,
    which is the cheaper mistake.

        >>> asks("Which list? Just tell me which one suits you.")
        True
        >>> asks("Donuts are on the shopping list now.")
        False
        >>> asks("The page is famstack.dev/go?list=market")
        False
    """
    return bool(_QUESTION.search(text or ""))


class OpenQuestion:
    """An answer to the agent's own question needs no name.

    The agent's last message in a room can ask someone something. Then
    that person's next message in the room counts once, within
    `WINDOW_SECONDS`.
    Anything else the agent says in the room closes the question.

        question = OpenQuestion()
        question.agent_said("!kitchen:simpson", to="@homer:simpson",
                            text="Which list, Homer?", at=100.0)
        await question.decide(Message(..., sender="@homer:simpson", at=130.0), channel)  # True
        await question.decide(Message(..., sender="@homer:simpson", at=140.0), channel)  # None
    """

    name = "open-question"

    def __init__(self, window: float = WINDOW_SECONDS) -> None:
        self._window = window
        self._open: dict[str, tuple[str, float]] = {}

    @override
    async def decide(self, message: Message, channel: Channel) -> bool | None:
        asked = self._open.get(message.room)
        if not asked or asked[0] != message.sender:
            return None
        del self._open[message.room]
        return True if message.at - asked[1] <= self._window else None

    def agent_said(self, room: str, *, to: str, text: str, at: float) -> None:
        """What the agent said in `room`: a question to `to` opens, anything else closes."""
        if asks(text) and to:
            self._open[room] = (to, at)
        else:
            self._open.pop(room, None)


# ── Asking them ───────────────────────────────────────────────────────────

class Activation:
    """The triggers, asked in order. The first opinion decides.

    A trigger's own `Verdict` below `threshold` is passed over. Because of
    this, a decision model only decides when it is sure.

        activation = Activation.default(channel, conversations)
        await activation.decide(Message(room="!kitchen:simpson", sender="@bart:simpson",
                                        text="got a minute?", audience=("homer", "bart", "lisa"),
                                        named=True))
        # Verdict(respond=True, by="named", confidence=1.0)
    """

    def __init__(self, triggers: list[Trigger], channel: Channel, *, threshold: float = 0.9,
                 now: Callable[[], float] = time.time):
        self.triggers, self.channel, self.threshold = list(triggers), channel, threshold
        self._now = now

    @classmethod
    def default(cls, channel: Channel, conversations: Conversations, *,
                now: Callable[[], float] = time.time) -> Activation:
        """The triggers a family agent uses, in their order: command, direct chat,
        voice room, named, own thread, reply to the agent, open question."""
        return cls([Command(), DirectChat(), VoiceRoom(), Named(), OwnThread(conversations),
                    ReplyToAgent(), OpenQuestion()], channel, now=now)

    async def answers(self, message: Message) -> bool:
        """Whether the agent answers `message`.

            await activation.answers(Message(room="!dm-lisa:simpson", sender="@lisa:simpson",
                                             text="hi", audience=("lisa",)))     # True
        """
        return (await self.decide(message)).respond

    async def decide(self, message: Message) -> Verdict:
        """The first sure verdict for `message`, or `Verdict(False, "none")` when there is none."""
        for trigger in self.triggers:
            opinion = await trigger.decide(message, self.channel)
            if opinion is None:
                continue
            verdict = opinion if isinstance(opinion, Verdict) else Verdict(opinion, trigger.name)
            if verdict.confidence >= self.threshold:
                return verdict
        return Verdict(False, "none")

    def agent_said(self, room: str, *, to: str, text: str, at: float | None = None) -> None:
        """What the agent said in `room`, in answer to `to`: triggers that learn read it.

        `at` is when it said it, now unless given."""
        at = self._now() if at is None else at
        for trigger in self.triggers:
            said = getattr(trigger, "agent_said", None)
            if said:
                said(room, to=to, text=text, at=at)
