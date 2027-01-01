"""The turns: a message goes into its conversation with its context, and becomes a `Turn`.

Before anyone answers, the message is added to its conversation as the
model will read it. The person's name and the words come first. The
context of this one message follows them. The context goes into the message,
because it changes with every message. Thus nothing earlier in the
history moves (`familiar.sessions.conversation`):

    Marge: what's on the groceries list?

    <context>
    Sent Saturday, 2026-10-31 09:00 (CET).
    Days: Sat 2026-10-31 (today), Sun 2026-11-01 (tomorrow), ...
    This message is written in English. Answer in English.
    You are speaking with marge (@marge). ...
    </context>

| Context line | Why | From |
|---|---|---|
| when it was sent | "by Friday" needs a date | the message's time and `Settings.timezone` (`familiar.kernel.clock`) |
| the days ahead | the model counts weekdays badly | the same |
| the answer's language | a German history outweighs a rule at the top of the prompt | `Settings.language`, or the message's own (`Turns.language_of`) |
| "This room is a voice room" | every answer there is heard. The shared prompt holds its rules | `Message.voice_room` |
| "This room is a text room" | a list asked for is shown whole. It keeps the list's form, not the form of the voice examples | `Message.voice_room` false |
| facts about the sender | who they are | `ContextSource.message_context` |
| the reminders that are set | their word can also mean a memory, and the model then searches the wrong store. Only in a message about a reminder or a timer | `reminders` (`familiar.household.reminders_asked`) |
| what the runtime already told | a thank-you's courtesy is said once | the courtesy (`familiar.presence.courtesy`) |

    turns = Turns(context, timezone="Europe/Berlin", language="en", detect_language=written_in)
    turn = await turns.begin(message, conversation, readiness)
    turn.language            # "en"
    turn.uncached_tokens     # 41: what the engine reads fresh, the message said

The first message the bot sees in a thread brings the message the thread
hangs off (`Message.thread_root`). That root goes in first, because the
model must know what the thread is about.

A spoken message outside a voice room gets the text room's line: its
answer is read in the chat, not heard. The voice room's rules and
examples are in the shared prompt, the same for every room
(`familiar.presence.voice_mode.HEARD`). The reason is the engine's cache:
it serves the shared prompt, but not a message's context. In the context
of every voice room message, 400 tokens of rules would be read fresh each
turn and stay in the history. The turn carries the flag on
(`Turn.voice_room`), and voice mode, `aloud` and the courtesy read it
there.

    turn = await turns.begin(Message(room="!living-room:simpson", sender="@marge:simpson",
                                     text="What's on the shopping list?",
                                     audience=("marge", "homer"), voice_room=True),
                             conversation, readiness)
    turn.voice_room          # True
    # its context: "This room is a voice room: your answer is heard as well as read. ..."

The answer comes in the household's language (`Settings.language`). Only a
message that is long and clearly in another language is answered in that
one. A chat message is often too short to tell its language ("Pizza
gekauft."). The turns also read the list titles once per turn
(`ContextSource.list_titles`). The reporter, the status lines and voice
mode name a list by its title (`Turn.list_titles`).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from ..kernel import LANGUAGE_NAMES, Turn, days_ahead, sent_at, when_sent, without_receipt
from ..presence import TO_BE_HEARD
from .loop import already_told

if TYPE_CHECKING:
    from ..cache import Readiness
    from ..kernel import ContextSource, Message
    from ..presence import Courtesy
    from ..sessions import Conversation

__all__ = ["ANSWER_LANGUAGE", "TEXT_ROOM", "VOICE_ROOM", "Turns"]

# The answer's language when no household language is set and the message is
# too short to tell its own.
ANSWER_LANGUAGE = "Answer in the language this message is written in."
# From this many words on, a message can change the answer's language. The
# detector counts common words, and a shorter message has only a few of them.
_LONG = 7
# The words of a message that are read for its language. A pasted page has
# thousands, and the start says enough.
_READ = 40
# A note of the channel in the message ("[A photo came with this message, ...]").
# It is English in every household, and the person did not write it.
_NOTE = re.compile(r"\[[^\]]*\]")
# A text room's message's context, 35 tokens. A list asked for is shown whole,
# because its answer is read. The voice room's examples are in the shared prompt
# for every room. A text room copied them, for example with the answer
# "18 things, toilet paper first" and an offer to read the rest.
#
# Two hints fix this: this line and the note on a list's result
# (`familiar.loop.Turn.whole`). With both, the family's model showed the whole
# list in 10 of 10 runs. With neither, it showed it in 0 of 10. The line asks
# only "when they ask", because then the model does not show the list after a
# change.
TEXT_ROOM = ("This room is a text room. When they ask what is on a list, show it whole, one "
             "item per line under its sections, as the list writes them.")
# A voice room's message's context: every answer there is heard. The full
# rules are the shared prompt's section "Answers in a voice room".
VOICE_ROOM = ("This room is a voice room: your answer is heard as well as read. Write it as "
              "\"Answers in a voice room\" says. " + TO_BE_HEARD)


class Turns:
    """Adds each message to its conversation with its context, and makes its `Turn`.

    `language` is the household's, "" when none is set. `detect_language`
    tells a text's language ("" when it cannot). `courtesy` prefaces a
    thank-you with more in it, in a voice room. `reminders` gives the context
    lines of a message about a reminder and the list as it was read, both []
    for any other message.

        Turns(context, timezone="Europe/Berlin", language="de", detect_language=written_in,
              courtesy=Courtesy())
    """

    def __init__(self, context: ContextSource, *, timezone: str = "", language: str = "",
                 detect_language: Callable[[str], str] | None = None,
                 courtesy: Courtesy | None = None,
                 reminders: Callable[[Message], Awaitable[tuple[list[str], list[str]]]] | None = None):
        self.context, self.timezone, self.language = context, timezone, language
        self.detect = detect_language or (lambda text: "")
        self.courtesy = courtesy
        self.reminders = reminders

    async def begin(self, message: Message, conversation: Conversation,
                    readiness: Readiness) -> Turn:
        """Add the message to its conversation with its context, and return its turn.

            turn = await turns.begin(message, conversation, cache.ready(conversation))
            conversation.messages[-1]["content"]    # "Marge: what's on ...\\n\\n<context>..."
        """
        titles = await self.context.list_titles(message)
        if message.thread_root and not conversation.messages:
            _begin_thread(conversation, message)
        language = self.language_of(message.text)
        told = self._told_first(message, language)
        previous = conversation.last_event
        # The reminders come last. Further up, the model overlooked their lines more often.
        reminders, listed = await self.reminders(message) if self.reminders else ([], [])
        context = [*await self._context(message, language), *reminders, *([already_told(told)] if told else [])]
        conversation.say(message.person.capitalize(), message.text, images=message.photos,
                         context=context, event=message.event_id)
        return Turn(person=message.person, room=message.room, language=language,
                    message=message.text, thread=message.thread, audience=message.audience,
                    spoken=message.spoken, voice_room=message.voice_room,
                    uncached_tokens=readiness.uncached(conversation),
                    event=message.event_id, previous_event=previous, version=readiness.version, photos=message.photos,
                    told=tuple(told), prompt=readiness.prompt, list_titles=titles,
                    printed=list(listed))

    def language_of(self, text: str) -> str:
        """The language a message is answered in: the household's, unless the message
        is long and clearly in another one.

        Without a household language, it is the message's own, "" when it
        cannot be told.

            turns = Turns(context, language="de", detect_language=written_in)
            turns.language_of("ok thx")                                                 # "de"
            turns.language_of("Could you put oat milk on the shopping list, please?")   # "en"
        """
        if not self.language:
            return self.detect(text)
        return self._clear_language(_NOTE.sub(" ", text)) or self.language

    def _clear_language(self, text: str) -> str:
        """The language of a long text, when no single word decides it. Else "".

        One English word in a German shopping list ("Kaffee to go") is
        enough for the detector. Therefore each word is left out once, and
        the detector must still give the same language.
        """
        words = text.split()[:_READ]
        if len(words) < _LONG:
            return ""
        found = {self.detect(" ".join(words[:i] + words[i + 1:])) for i in range(len(words))}
        return found.pop() if len(found) == 1 else ""

    async def begin_greeting(self, message: Message, conversation: Conversation,
                             readiness: Readiness) -> Turn:
        """Add the instruction for the bot's first words in a room, and return their turn.

        The instruction comes from the context source. It is marked as the
        runtime's (`famstack.greeting`), not as something a person said.

            turn = await turns.begin_greeting(Message(room="!kitchen:simpson", sender="",
                                                      text="", audience=("homer", "marge"),
                                                      room_name="Kitchen"),
                                              conversation, readiness)
        """
        titles = await self.context.list_titles(message)
        conversation.append({"role": "user", "content": await self.context.greeting(message)},
                            injected=f"{conversation.namespace}.greeting")
        return Turn(person="", room=message.room, language=self.language,
                    audience=message.audience or ("",), version=readiness.version, prompt=readiness.prompt, list_titles=titles)

    def _told_first(self, message: Message, language: str) -> list[str]:
        """The courtesy that goes first in the answer of a thank-you with more in it,
        in a voice room."""
        if not self.courtesy or message.photos or not message.voice_room:
            return []
        preface = self.courtesy.preface(message.text, language)
        return [preface] if preface else []

    async def _context(self, message: Message, language: str) -> list[str]:
        sent = sent_at(round(message.at * 1000), self.timezone)
        return [when_sent(sent), days_ahead(sent), self._answer_in(language, message.text),
                VOICE_ROOM if message.voice_room else TEXT_ROOM,
                *await self.context.message_context(message)]

    def _answer_in(self, language: str, text: str) -> str:
        """The context line that names the answer's language.

        The household's language can answer a message that is not written in
        it. Any other language is the message's own (`language_of`).
        """
        if not language:
            return ANSWER_LANGUAGE
        name = LANGUAGE_NAMES.get(language, language)
        if language != self.language or self.detect(text) == language:
            return f"This message is written in {name}. Answer in {name}."
        return (f"The family speaks {name}. Answer in {name}, also when the message or the chat "
                f"before it is in another language.")


def _begin_thread(conversation: Conversation, message: Message) -> None:
    """The message the thread hangs off, as the model would have seen it: its own
    answer without its receipt, or what someone said."""
    root = message.thread_root
    if root.by_agent:
        conversation.append({"role": "assistant", "content": without_receipt(root.text)},
                            details={"provider": conversation.namespace, "model": "thread-root"})
    else:
        conversation.say(root.sender.split(":")[0].lstrip("@").capitalize(), root.text)
