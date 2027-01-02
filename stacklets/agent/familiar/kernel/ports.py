"""The ports: the interfaces through which familiar reaches the outside world.

familiar answers messages with a language model and runs commands on a
command line. It speaks on a speaker and needs some facts that live
elsewhere. It delivers its answers to a chat. Each of these is a port: a
small interface the parts of familiar call, and an adapter implements.

The `Agent` and its parts never import an adapter. Because of this, a test
builds an Agent with fake ports. A new channel or engine is a new adapter,
not a change to the Agent.

    ports = Ports(model=OpenAIModel(client, "Qwen3.6-35B-A3B"), commands=StackAPI(token=token),
                  lists=ListsClient.from_env(), context=MemoryContext.from_env(), channel=MatrixChannel(bot),
                  speaker=MacSpeaker(api))
    agent = build_agent(settings, ports)

| Port | What it does | Implementation in Stacky |
|---|---|---|
| `Model` | streams a reply from the language model, and probes a prompt | `familiar.OpenAIModel` (`familiar.model.model`), the client of an OpenAI-compatible server |
| `CommandRunner` | runs one command line as a person and returns its output and exit code | `StackAPI` (`bot.stack_api`), famstack's `stack` command line through its host API |
| `Lists` | changes items of the household's lists and answers with data | `ListsClient` (`bot.memory_clients.lists_client`), the lists API of famstack's memory |
| `Speaker` | says a sentence aloud, back once it starts playing | `MacSpeaker` (`bot.mac_speaker`), `stack ai say --no-wait` on the Mac's speaker |
| `ContextSource` | gives the facts that are not in the conversation: shared, about one message, the list titles, a room's greeting | `MemoryContext` (`bot.memory_context`), the cards of famstack's memory |
| `FindPeople` | tells the `send` tool who of the family a name or a text means | `MemoryContext` (`bot.memory_context`), the person cards |
| `Channel` | delivers a turn's result to the chat. It also tells the bot's own events and fetches what a message refers to | `MatrixChannel` (`bot.matrix_channel`) |

The speaker is optional. It is the one switch for speech. Without one, a bot
has no voice rooms and no `aloud`. It also has no spoken reminder and no
skill that needs a speaker.

Three more are optional. `Ports.detect_language` tells a text's language (""
when it is too short to tell). A bot without `Ports.find_people` has no `send`
tool. `Ports.sees_pictures` tells whether the model sees pictures. Without it,
the model gets none from a command.

`Ports.now` is the clock that the messages' times (`Message.at`) come from.

Each protocol says what it promises and what it does when the outside
world fails, because a port is a contract. A `ContextSource` that is down
raises `OSError` for the shared facts and gives `{}` for the list titles.
A `Speaker` that fails raises, and the chat still has the answer. A
`CommandRunner` that cannot reach its command line raises `OSError`. The
agent loop reports this as a failed command.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from ..model import Event, ModelProfile, Reply

if TYPE_CHECKING:
    from .types import Message, TurnResult

__all__ = ["Channel", "CommandRunner", "ContextSource", "FindPeople", "Lists", "Model", "Ports", "Speaker"]


class Model(Protocol):
    """The language model, behind an OpenAI-compatible endpoint.

    `stream` gives a `TextDelta` with the answer's text, then one `Done`
    with the whole `Reply` and the time to its first token. No text carries
    the model's reasoning. `reply` gives the whole reply from one plain
    request: the agent loop asks once more with it when a stream breaks off.
    `probe` reads a prompt and writes one token, to measure it and fill the
    engine's cache. A failure raises. The agent loop then asks once more,
    and after that the turn fails.

        async for event in model.stream(messages, tools):
            ...                                   # TextDelta("Milk is on it."), Done(reply)
        (await model.probe(messages, tools)).usage.cached_tokens     # 17_319
    """

    model: str
    profile: ModelProfile

    def stream(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[Event]:
        """The answer's text, then `Done` as the last event."""
        ...

    async def reply(self, messages: list[dict], tools: list[dict], *,
                    max_tokens: int | None = None) -> Reply:
        """The whole reply, from one plain request. `max_tokens` caps it."""
        ...

    async def probe(self, messages: list[dict], tools: list[dict]) -> Reply:
        """A one-token reply: the prompt's tokens and how many were cached."""
        ...


class CommandRunner(Protocol):
    """Runs one command line, the agent's only way to act.

    `argv` is the command line, split into words. The runner runs it as
    `person`, the person who asked: a change it makes is theirs. How the
    command line names that person is the runner's to know. "" runs it as
    no one. `audience` names the
    people in the room, who will see the answer. The runner tells its
    command line who they are, because a read shows only what they may
    see.

    The result is the command's text and its exit code. A non-zero code
    is a failed command, which the agent loop reports and never raises.
    A runner that cannot reach its command line raises `OSError`. The loop
    reports that as a failed command too.

        await runner.run(["memory", "list", "add", "groceries", "milk"], person="marge",
                         audience=("marge", "bart"))
        # ("added milk to Groceries (by marge)", 0)
    """

    async def run(self, argv: list[str], *, person: str = "",
                  audience: Sequence[str] = ()) -> tuple[str, int]:
        """(the command's text, its exit code)."""
        ...


class Lists(Protocol):
    """Changes items of the household's lists, as a person and for the people in the room.

    `request` is `{"action": "tick", "list": ..., "items": [...]}`. The action can also be
    "add", "move", "untick" or "remove". An add and a move take a `section`, and a move takes the other list
    in `to_list`.

    With `"all": True`, a name means every item it fits. Without items, it means the whole list. A tick or an
    untick of a named list can have `ids` in place of `items`: the `id` of each choice that the person picked. It
    reaches exactly these items. The request never
    names `person` or `audience`, because its words come from the model. The
    service decides which items the names mean, and which lists the audience may read.

    The answer is data. An empty field is left out:

    - `action`: the one of the request;
    - `after`: each list that a name reached, as it is now. `changed` is False when nothing was written;
    - `said`: what happened, in a sentence;
    - `ambiguous`: each unclear name with its choices, as `name`, `list`, `section`, `id` and a
      `label` that tells two of the same name apart. Nothing changed for that name;
    - `not_found`: the names, or the `ids`, that fit no item. Nothing changed at all then;
    - `refused`: alone, a sentence that says how to correct the request;
    - `on_calendar`: alone, True when nothing ran, because the command makes this change.

    A service that cannot be reached, or that refuses the caller, raises `OSError`.

        await lists.change({"action": "tick", "list": "groceries", "items": ["Milk"]},
                           person="marge", audience=("marge", "bart"))
        # {"said": "ticked off Milk on Groceries", "after": [{"list": "groceries", "changed": True, ...}], ...}
    """

    async def change(self, request: Mapping[str, object], *, person: str,
                     audience: Sequence[str]) -> dict:
        """The answer to one change."""
        ...


class Speaker(Protocol):
    """Says a sentence aloud: the voice mode's way into the room.

    `language` is a two-letter code, or "" to let the speaker tell from the
    text. The call returns once the sentence starts playing, not when it
    ends. The next sentence is then made while one plays. A failure raises.
    The voice mode logs it, and the chat still has the answer.

        await speaker.say("On it.", "en")
    """

    async def say(self, text: str, language: str) -> None:
        """Speak `text`, and return once it starts playing."""
        ...


class ContextSource(Protocol):
    """The facts that are not in the conversation, from the place that keeps them.

    `shared_context` gives the facts every conversation shares, one per
    line. Their order is fixed: the users, then their lists. Calibration puts
    them in the shared part of the prompt, because then they are read once
    for every conversation. It raises `OSError` while the source is down.

    `message_context` gives the lines about one message's sender that go
    with that message (a short brief), [] when there are none.
    `list_titles` gives each list's title by its name, `{}` while the source
    is down. `greeting` gives the instruction for the bot's first words in a
    room it was just invited to.

    All three take the message, because they may give only what everyone in
    `Message.audience` may read. An empty audience is a room whose people
    are not known. It gets nothing that belongs to a person.

        await source.shared_context()     # ["- person-homer: Homer Simpson, also Homie, Dad", ...]
        await source.message_context(message)     # ["You are speaking with marge (@marge). ..."]
        await source.list_titles(message)         # {"groceries": "Groceries", "todos": "Todos"}
        await source.greeting(message)            # "Say in two sentences what you can do in this room."
    """

    async def shared_context(self) -> Sequence[str]:
        """The shared facts, one per line. Raises `OSError` while the source is down."""
        ...

    async def message_context(self, message: Message) -> Sequence[str]:
        """The facts about this message's sender, one per line, or [] for none."""
        ...

    async def list_titles(self, message: Message) -> dict[str, str]:
        """The titles of the lists the message's room may read, by name.

        `{}` while the source is down."""
        ...

    async def greeting(self, message: Message) -> str:
        """The instruction for the bot's first words in the message's room. The
        message has no sender and no text."""
        ...


class FindPeople(Protocol):
    """Who of the family a name means. Each person is `(full name, chat account)`.

    The account is "" for a person without one. More than one person for a
    name means that the name is ambiguous. Both calls raise `OSError` while
    the source is down.

        await family.find_people("Marge")          # [("Marge Simpson", "marge")]
        await family.named_people("Tell Mom hi")   # {"Mom": [("Marge Simpson", "marge")]}
    """

    async def find_people(self, name: str) -> Sequence[tuple[str, str]]:
        """Everyone `name` fits."""
        ...

    async def named_people(self, text: str) -> Mapping[str, Sequence[tuple[str, str]]]:
        """Each name that `text` uses for a person, with everyone it fits.

        A name that fits several people counts in any case. A name of one person
        counts only with a capital, because "will" can be a verb.
        """
        ...


class Channel(Protocol):
    """The chat the bot answers in: delivery of a result, facts about events, fetching.

    `deliver` posts a turn's result where its message came from, in the
    channel's own way. For example, the Matrix bot marks a spoken answer
    with 🔊 and quotes a voice message's transcript above the answer.
    `deliver` returns the ids of the events it sent, and the turn's record
    keeps them. `sent_by_agent` answers whether an event was the bot's own.
    Activation asks this for a reply.

    `say` posts one of the runtime's fixed lines there, for example that an
    answer comes later. `failed` tells the people there that a turn failed
    in the background. A failure in the foreground is raised to the
    channel instead.

    `resolve` fetches what a message only refers to, once the agent answers
    it. That is the photo (`Message.photo`, into `Message.photos`) and the
    message a new thread hangs off (`Message.thread_root`). When the model
    cannot read the photo, a note in the text takes its place. Nothing is
    fetched for a message the bot does not answer. A download costs time
    and can fail, and a failure must not show in a room where nobody asked
    the bot.

        sent = await channel.deliver(message, result)       # ["$answer"]
        await channel.sent_by_agent("!kitchen:simpson", "$answer")   # True
        await channel.resolve(message, new_thread=True)     # Message(thread_root=ThreadRoot(...))
    """

    async def deliver(self, message: Message, result: TurnResult) -> list[str]:
        """Post the result in the message's room or thread. Returns the ids of the events sent.

        Raises when the chat did not take it."""
        ...

    async def say(self, message: Message, line: str) -> None:
        """Post the runtime's own `line` in the message's room or thread.

        Raises when the chat did not take the line."""
        ...

    async def failed(self, message: Message, error: Exception) -> None:
        """Tell the message's room that its answer failed after the handler had returned.

        Raises when the chat did not take it."""
        ...

    async def sent_by_agent(self, room: str, event_id: str) -> bool:
        """Whether the event was the bot's own."""
        ...

    async def resolve(self, message: Message, *, new_thread: bool) -> Message:
        """The message with its photo fetched, and its thread's root when `new_thread`."""
        ...


@dataclass(frozen=True)
class Ports:
    """The ports an agent is built with (`familiar.agent.assembly.build_agent`).

    `speaker` is None for a bot that never speaks aloud.
    `detect_language` gives a text's two-letter language code, or "" when
    it cannot tell. A turn takes `Settings.language`, unless its message is
    long and clearly in another language (`familiar.loop.turns`).
    `find_people` tells the `send` tool who a name or a text means. None
    leaves the tool out.

    `now` gives the time in epoch seconds. It must be
    the clock of `Message.at`, because the agent compares the two.

    `sees_pictures` tells whether the model sees pictures, which only its
    server knows. When it is None, the model gets no picture from a command.

        Ports(model=model, commands=StackAPI(token=token), lists=lists, context=cards, channel=matrix,
              detect_language=written_in)
    """

    model: Model
    commands: CommandRunner
    lists: Lists
    context: ContextSource
    channel: Channel
    speaker: Speaker | None = None
    detect_language: Callable[[str], str] | None = None
    find_people: FindPeople | None = None
    now: Callable[[], float] = time.time
    sees_pictures: Callable[[], Awaitable[bool]] | None = None
