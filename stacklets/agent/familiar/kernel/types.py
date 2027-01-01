"""The types every part of familiar shares: a message in, a turn, a change, a result out.

The packages of familiar share these types and the ports (`familiar.kernel.ports`),
and nothing else of the kernel's data model. An adapter turns its channel's
event into a `Message`. The `Agent` answers it with a `TurnResult`, and hands
that to the channel to deliver.

    message = Message(room="!kitchen:simpson", sender="@marge:simpson",
                      text="add milk to the groceries list",
                      audience=("marge", "homer"), named=True)
    result = await agent.answer(message)
    result.told      # [] : the model confirms a change that worked
    result.receipt   # ["Milk is on the Groceries list."] : what the commands did
    result.text      # "Milk is on the list now.\n\n✓ Milk is on the Groceries list."

| Type | What it is | Made by |
|---|---|---|
| `Message` | one incoming message, as the channel saw it | the adapter |
| `ThreadRoot` | the message a thread hangs off, for a thread's first turn | the adapter |
| `Turn` | one message and everything done to answer it | the turns (`familiar.loop.turns`) |
| `Change` | a command that changed something, with the sentence that tells it | the reporter (`familiar.toolbox.changes`) |
| `TurnResult` | what a turn gives back: the told sentences, the failures, the answer, spoken or not | an answerer |
| `TurnFailed` | a turn that could not be answered, with what it did before | the model turn |

All six types live here so no package needs to import `loop` or `toolbox`
merely to name a turn or a change.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .language import LANGUAGE_NAMES
from .pace import Pace

if TYPE_CHECKING:
    from ..model import Usage

__all__ = ["Change", "Message", "ThreadRoot", "Turn", "TurnFailed", "TurnResult",
           "without_receipt"]

# Starts each line of the receipt under an answer (`TurnResult.receipt`).
_RECEIPT_MARK = "✓ "


@dataclass(frozen=True)
class ThreadRoot:
    """The message a thread hangs off, as its conversation starts with it.

    `by_agent` is true when the bot wrote it. The conversation then records
    it as the bot's own answer.

        ThreadRoot(sender="@marge:simpson", text="who takes the car on Friday?", by_agent=False)
    """

    sender: str
    text: str
    by_agent: bool = False


@dataclass(frozen=True)
class Message:
    """One incoming message, as its channel saw it: who, where, what, and how.

    `audience` holds the person names of the room's members, the bot left
    out: who will see the answer. A read of shared data shows only what
    they may all read, and a room with one person is a direct chat.

    `named` is true when the message mentions the bot or starts with its
    name. The adapter knows this best, from a mention or a wake word.
    `text` has the name taken off already.

    `spoken` marks a voice message:
    `text` is its transcript. `heard` is the transcript with the bot's name
    still in it. The channel quotes `heard` above the answer.

    `photo` is the channel's reference to a photo sent with it (a Matrix
    URL). `photos` are the photos as data URLs, once the channel fetched
    them (`Channel.resolve`). `thread_root` is the message a thread hangs
    off, fetched for the first message the bot answers in a thread
    (`Channel.resolve`).

    `room_name` is the room's display name.

    `voice_room` is true when the room is a voice room. The people there set
    it in the room's own config (the Matrix bot: `!config voice on`), and
    the adapter reads it from there. Every message of a voice room is for the agent, and every answer
    is spoken in the house (`familiar.presence.voice_mode`).

    `voice_room` holds for the family only. The adapter sets it for a message from one of the
    family. A message from anyone else in that room is handled as in any
    room.

        Message(room="!kitchen:simpson", sender="@marge:simpson", text="what's on tomorrow?",
                audience=("marge", "homer", "lisa"), named=True, room_name="Kitchen",
                event_id="$abc", at=1793450603.7)
        Message(room="!dm-marge:simpson", sender="@marge:simpson", text="thanks!", audience=("marge",))
        Message(room="!living-room:simpson", sender="@marge:simpson",
                text="What's on the shopping list?", audience=("marge", "homer"),
                voice_room=True)
    """

    room: str
    sender: str
    text: str
    audience: tuple[str, ...]
    named: bool = False
    thread: str | None = None
    thread_root: ThreadRoot | None = None
    reply_to: str | None = None
    room_name: str = ""
    spoken: bool = False
    heard: str = ""
    photo: str = ""
    photos: tuple[str, ...] = ()
    event_id: str = ""
    at: float = 0.0
    voice_room: bool = False

    @property
    def person(self) -> str:
        """The sender as the conversation names them: the user part of their id.

        >>> Message(room="!r:simpson", sender="@marge:simpson", text="hi", audience=("marge",)).person
        'marge'
        """
        return self.sender.split(":")[0].lstrip("@")

    @property
    def conversation(self) -> str:
        """The key of the conversation the message belongs to: the room, or room/thread.

        >>> Message(room="!r:simpson", sender="@marge:simpson", text="hi", audience=("marge",),
        ...         thread="$root").conversation
        '!r:simpson/$root'
        """
        return self.room + (f"/{self.thread}" if self.thread else "")

    @property
    def direct(self) -> bool:
        """Whether the message comes from a direct chat: one person besides the bot.

        >>> Message(room="!dm:simpson", sender="@marge:simpson", text="hi", audience=("marge",)).direct
        True
        """
        return len(self.audience) <= 1


@dataclass(frozen=True)
class Change:
    """One change a command made or failed to make, with the sentence that tells it.

        Change("memory list add groceries Milk", ok=True,
               sentence="Milk is on the Shopping list.")
    """

    line: str
    ok: bool
    sentence: str
    reason: str = ""
    # What a retry or a later success matches: the command, and its items or the
    # words of its free text, sorted.
    identity: tuple = ()
    # How often the turn tried it: a failure tried again on the same items counts up.
    attempts: int = 1
    # Whether the line names the change exactly (`Command.exact`), and the words
    # of its free text. For a call that did not run: every item it named.
    exact: bool = True
    text: tuple[str, ...] = ()
    # The items a done change acted on. For a failed call that did not run, the
    # items it named that no later change of the turn acted on (`Change.uncovered`).
    items: tuple[str, ...] = ()
    # The parsed `Command` from the command table, to tell several changes in one sentence.
    command: Any = field(default=None, repr=False, compare=False)
    # Whether the sentence is the runtime's question for the person (several items fit).
    question: bool = False
    # Whether the reason is written for the model: how to correct its call. The
    # record keeps it, and the person reads only the sentence.
    for_model: bool = False
    # For a call that did not run: the command it should have been ("memory list tick"), "" unknown.
    meant: str = ""

    def repairs(self, failure: Change) -> bool:
        """Whether this change, done, repairs `failure`.

        It does when it is the same change. It also does when it is an exact
        change for what a loose failure named:

        - A call that did not run names the start of a command and the items
          it was for. A change of the same kind repairs it only when it covers
          all of those items. "memory list" for Milk is repaired by any change
          of Milk on a list, never by a change of Bread.
        - The command that such a call should have been (`meant`) can name an
          item in other words. It repairs the call when it has another item
          for each one that it does not cover.
        - Such a call that named no item is repaired by any change of its kind.
        - A line that names its change by free text is repaired by a change
          whose text it holds."""
        if failure.identity == self.identity:
            return True
        if not self._is_exact_kind_of(failure):
            return False
        if failure.items:
            left = self.uncovered(failure)
            return not left or (self.identity[0] == failure.meant and len(self._others(failure)) >= len(left))
        named = failure.identity[1] if len(failure.identity) > 1 else ()
        return not named or set(self.text) <= set(named)

    def uncovered(self, failure: Change) -> tuple[str, ...]:
        """The items `failure` named that this change, done, did not act on.

        A corrected call can be several changes, one for each item. What one
        leaves is still open for the next.

        A name is covered by an item of the same name, never by a longer one:
        "Hafer Milch" is not "Milch". A command can also hold "Pizza Teig" as
        two names. The item then covers both, when all its words are names of
        the failure. A name with a space shows that the names are whole."""
        if not self._is_exact_kind_of(failure):
            return failure.items
        done = [item.casefold().split() for item in self.items]
        named = [name.casefold().split() for name in failure.text]
        split = {words[0] for words in named} if all(len(words) == 1 for words in named) else set()
        covered = [*done, *([word] for words in done if set(words) <= split for word in words)]
        return tuple(name for name in failure.items if name.casefold().split() not in covered)

    def _others(self, failure: Change) -> list[str]:
        """The items this change acted on that `failure` did not name."""
        named = {name.casefold() for name in failure.text}
        return [item for item in self.items if item.casefold() not in named]

    def _is_exact_kind_of(self, failure: Change) -> bool:
        """Whether `failure` is loose, and this is an exact change of the command it starts."""
        done, failed = (str(change.identity[0]) if change.identity else "" for change in (self, failure))
        return self.exact and not failure.exact and f"{done} ".startswith(f"{failed} ")

    @property
    def paragraph(self) -> str:
        """The change as the chat shows it: its sentence, and below it the reason a
        failure gives, unless that reason is for the model."""
        return self.sentence if self.question or self.for_model else f"{self.sentence}\n{self.reason}".strip()

    def record(self) -> dict:
        """The change as the turn record keeps it: line, ok, sentence, reason, and the
        attempts when there was more than one."""
        return {"line": self.line, "ok": self.ok, "sentence": self.sentence,
                **({"reason": self.reason} if self.reason else {}),
                **({"attempts": self.attempts} if self.attempts > 1 else {})}


@dataclass(frozen=True)
class Turn:
    """Who the agent is answering, where, and in which language.

        Turn(person="marge", room="!kitchen:simpson", language="en",
             message="What's on the shopping list?")
    """

    person: str
    room: str
    # The language to answer in, as a two-letter code ("de"). "" is unknown.
    language: str = ""
    # What was said and in which thread, for plugins that speak to the room.
    message: str = ""
    thread: str | None = None
    # When the message came in, for plugins that wait on the turn (`time.monotonic`).
    started: float = field(default_factory=time.monotonic)
    # Who will see the answer: the people in the room (person slugs). Reads of
    # the family memory show only what they may all read. Empty: no filter.
    audience: tuple[str, ...] = ()
    # Whether the message was spoken (a voice message). Its answer is text, as for a typed one.
    spoken: bool = False
    # Whether the message came from a voice room (`Message.voice_room`). Then
    # voice mode speaks this turn and `aloud` stays out of it. The record notes it.
    voice_room: bool = False
    # How many tokens of the request the engine likely reads fresh, estimated
    # before it is sent (`familiar.cache.warmup`): a long read says "One moment.".
    uncached_tokens: int = 0
    # The channel's id of the message, for the turn's record ("" none).
    event: str = ""
    # The id of the person's message before it in the conversation, for a tool that
    # reads this message as the answer to that turn ("" none).
    previous_event: str = ""
    # What answers the turn, read once at its start: the model, the shared
    # prompt's fingerprint, the calibration and the code (`familiar.sessions.records`).
    version: dict | None = None
    # The photos sent with the message, as data URLs (`familiar.model.images`).
    photos: tuple[str, ...] = ()
    # Sentences the runtime tells before the model answers (a courtesy).
    told: tuple[str, ...] = ()
    # The shared `Prompt` the turn is sent with, read once at its start:
    # calibration may replace the prompt while the turn runs.
    prompt: Any = None
    # The lists' titles by name, for sentences that name a list. They are the
    # turn's own, because rooms are answered at the same time and each may
    # read other lists.
    list_titles: dict[str, str] = field(default_factory=dict)
    # How fast the turn may go on. It changes when the turn moves to the
    # background while it runs (`familiar.agent.promotion`).
    pace: Pace = field(default_factory=Pace, repr=False, compare=False)
    # What each command of the turn that worked printed, whole. A link in the
    # answer or in a message to a person comes from here
    # (`familiar.toolbox.printed_links`). The reminders that the runtime read for the
    # message are here too, because the claim check asks whether the turn read
    # something (`familiar.loop.claims`).
    printed: list[str] = field(default_factory=list)
    # The calls of the model's reply that runs now (`familiar.loop.calls`). A typed
    # tool reads them when one call is only right without the others.
    calls: list[Any] = field(default_factory=list, repr=False, compare=False)
    # The lines that looked at a picture. A turn has a limit of them (`familiar.toolbox.pictures`).
    looks: list[str] = field(default_factory=list, repr=False, compare=False)

    @property
    def reminder(self) -> str:
        """Appended to every tool result.

        The model writes in the language of what it read last. Thus a German
        list made it answer an English question in German. Claude Code
        attaches reminders to tool results for the same reason."""
        if not self.language:
            return ""
        answer = f"Answer {self.person}" if self.person else "Answer"  # a greeting answers no one
        return f"\n\n({answer} in {LANGUAGE_NAMES.get(self.language, self.language)}.)"

    @property
    def whole(self) -> str:
        """Appended instead of `reminder` to a list's result in a text room
        (`Command.whole`): show it whole, as written. In the A/B on the family's
        model, the list was translated and told as prose without it. This
        also happened with the text room's line (`familiar.loop.turns.TEXT_ROOM`).
        With both, the list was whole in 10 of 10 runs.

        It asks only "if they asked what is on this list". With it, a list
        read before an add went on to the add in 10 of 10 runs. The runtime
        knows the result is a list."""
        whole = ("This chat is read, not heard: if they asked what is on this list, show it "
                 "whole. Copy every item and every ## heading exactly as written above, without "
                 "translating them.")
        return f"{self.reminder[:-1]} {whole})" if self.reminder else f"\n\n({whole})"


@dataclass
class TurnResult:
    """What a turn produced, and what it cost: the parts of the answer, whether
    it was spoken, the model's calls. A channel builds its message from it
    (the Matrix bot adds 🔊 when `spoken`).

        result = await run_turn(model, tools, prompt, talk, turn, reporter=reporter)
        result.told      # [] : the model confirms what worked
        result.answer    # "Donuts are on the shopping list now."
        result.failed    # [] : a failure the model did not repair would be the answer
        result.receipt   # ["Donuts is on the Shopping list."] : from the command, for the chat only
        result.text      # "Donuts are on the shopping list now.\n\n✓ Donuts is on the Shopping list."
    """

    # The model's answer after every rewrite. "" when a failure is the answer.
    answer: str
    # What the runtime told the person, in order: a courtesy, the changes that worked.
    told: list[str] = field(default_factory=list)
    # The changes that failed and were not repaired: they are the answer.
    failed: list[Change] = field(default_factory=list)
    # The changes that worked, shown under the model's answer. No plugin speaks them
    # and the conversation does not hold them. Empty when `told` tells the changes.
    receipt: list[str] = field(default_factory=list)
    calls: int = 0
    usage: list[Usage] = field(default_factory=list)
    # What each change did, as told (`Change.record`).
    changes: list[dict] = field(default_factory=list)
    # Whether a plugin spoke the answer (`Plugin.answer_ready`).
    spoken: bool = False
    # What plugins add to the turn record (voice mode's filler choice).
    notes: dict = field(default_factory=dict)
    # Which answerer answered, for the record: "courtesy", "direct", an intent
    # recognizer's name, or "" for the model.
    answered_by: str = ""

    @property
    def text(self) -> str:
        """The whole answer as plain paragraphs: what was told, each failure with
        its reason, the model's answer, the receipt. Each receipt line is a paragraph,
        because a single line break is lost when a chat shows the text as markdown."""
        parts = [" ".join(self.told), *(f.paragraph for f in self.failed), self.answer.strip(),
                 *(f"{_RECEIPT_MARK}{line}" for line in self.receipt)]
        return "\n\n".join(p for p in parts if p)


def without_receipt(text: str) -> str:
    """An answer as posted (`TurnResult.text`), without the receipt at its end.

    A thread's conversation starts with such an answer. With the receipt in it,
    the model would learn to write receipts itself.

        >>> without_receipt("Both are done.\\n\\n✓ Eggs is ticked off.\\n\\n✓ hue on kitchen")
        'Both are done.'
    """
    paragraphs = text.split("\n\n")
    while paragraphs and paragraphs[-1].startswith(_RECEIPT_MARK):
        paragraphs.pop()
    return "\n\n".join(paragraphs)


class TurnFailed(Exception):
    """A turn that could not be answered, with what it did before it failed.

    Raised when the model server broke off a reply twice, or did not answer
    in time. `partial` holds what the turn did before. A change that
    worked is told, because no model confirms it. The channel delivers it
    before it says the turn failed. The person's message stays in its conversation.

        try:
            result = await agent.answer(message)
        except TurnFailed as failure:
            failure.partial.told       # ["Milk is on the Groceries list."]
    """

    def __init__(self, partial: TurnResult, reason: str = "the turn could not be answered"):
        super().__init__(reason)
        self.partial = partial
