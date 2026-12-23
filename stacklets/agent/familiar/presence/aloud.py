"""The aloud plugin: the answer spoken on the Mac, when someone asks to hear it.

A request to hear the answer used to go through `stack ai say "<answer>"`.
The model wrote the whole answer into the call. The call returned only
once the Mac had finished speaking. Then the model wrote the answer once
more for the chat. On the test machine the chat got its answer after 16.5 s.
11 s of that was in `ai say`, most of it playback.

Here the model only says that the answer is to be heard (`stack aloud`)
and then answers as usual. The answer goes to `ai say` sentence by
sentence once its reply is complete and asks for no tool (`familiar.loop`).
The reason: text written next to a command could claim what the command
then failed to do. The next sentence is synthesized while one plays.

The chat gets the answer when the model is done, not when the speaker is.
The turn's result says that it was spoken (`TurnResult.spoken`). The bot
marks it 🔊.

Every batch goes with a language: its own when `detect_language` can tell
it, else the turn's. `ai say` cannot tell the language of a short
sentence and would read it in the house's voice.

In a voice room (`Turn.voice_room`), voice mode speaks every answer
already (`familiar.presence.voice_mode`). Because of that, `stack aloud`
declines there with `IN_A_VOICE_ROOM` and nothing more is spoken. No
turn is heard twice.

    await aloud.command[2]("", kitchen_turn)       # ACCEPTED: the answer will be heard
    await aloud.command[2]("", living_room_turn)   # IN_A_VOICE_ROOM: voice mode speaks it

    aloud = Aloud(say=speaker.say, detect_language=written_in)
    tools = Tools(api, commands, local={"aloud": aloud.command}, skills=skills, table=table)
    plugins = Plugins([aloud])
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Awaitable, Callable

from typing_extensions import override

from ..kernel import Plugin

_log = logging.getLogger("agent.aloud")

__all__ = ["ACCEPTED", "HELP", "IN_A_VOICE_ROOM", "TO_BE_HEARD", "USAGE", "Aloud", "Say", "Speak",
           "Speech"]

USAGE = "aloud"
HELP = ("When they want to hear your answer (aloud, on the Mac, read out to them): call "
        "this instead of `ai say`, then answer as usual; your answer is spoken once written")
# How an answer that is heard is written, wherever it is heard.
TO_BE_HEARD = ("Write it to be heard: short plain sentences, no markdown, lists, links or "
               "emoji, numbers as people say them.")
# What the model reads back. The answer it writes next is the one that is heard.
ACCEPTED = "Your answer is spoken on the Mac once you have written it. " + TO_BE_HEARD
# What a request to speak reads back in a voice room, where every answer is spoken.
IN_A_VOICE_ROOM = ("Not needed: this is a voice room, so every answer is spoken in the house as "
                   "you write it. Write it as your answer.")

# A sentence ends at . ! ? or … followed by a space and no lowercase
# letter, or at a line break. "21.00" has no space. "z.B." and "d.h." end
# in a dotted abbreviation and are left whole.
_END = re.compile(r"(?<=[.!?…])[ \t]+(?![a-zäöüß])|\n+")
_ABBREVIATION = re.compile(r"(?:^|\s)(?:\w\.){2,}$")

Speak = Callable[[str], Awaitable[object]]
# (text, language code) -> back once it plays: the `Speaker` port's `say`.
Say = Callable[[str, str], Awaitable[object]]
# The speaking outlives its turn, and the loop holds tasks only weakly.
_SPEAKING: set[asyncio.Task] = set()


class Aloud(Plugin):
    """Speaks a turn's answer sentence by sentence, outside a voice room.

    It speaks only after the model asked for it.

        aloud = Aloud(say=speaker.say, detect_language=written_in)
        usage, help_, handler = aloud.command     # the `stack aloud` local command
        await handler("", turn)                   # the model asked: this turn's answer is heard
    """

    name = "aloud"

    def __init__(self, say: Say, *, detect_language: Callable[[str], str] | None = None):
        self._say = say
        self._detect = detect_language or (lambda text: "")
        self._speeches: dict[int, Speech] = {}

    @property
    def command(self) -> tuple[str, str, Callable]:
        """The `stack aloud` entry for the agent's local commands."""
        return USAGE, HELP, self._start

    async def _start(self, _args: str, turn) -> str:
        if turn.voice_room:  # voice mode speaks it, and no turn is heard twice
            return IN_A_VOICE_ROOM
        language = turn.language
        self._speeches.setdefault(id(turn), Speech(
            lambda text: self._say(text, self._detect(text) or language)))
        return ACCEPTED

    @override
    async def told(self, sentence: str, turn) -> None:
        if speech := self._speeches.get(id(turn)):
            speech.say(sentence)

    @override
    async def answer_ready(self, answer: str, turn) -> bool:
        speech = self._speeches.get(id(turn))
        if speech is None:
            return False
        speech.answer(answer)
        return speech.spoke

    @override
    async def agent_end(self, result, turn) -> None:
        # The speaking goes on, but the turn no longer needs to find it.
        self._speeches.pop(id(turn), None)


class Speech:
    """One turn's speaking: what the runtime tells, then the answer, sentence by
    sentence, each sentence once.

        speech = Speech(speak)
        speech.say("Milk is on the Shopping list.")
        speech.answer("Milk is on the Shopping list. Anything else?")
        # spoken: "Milk is on the Shopping list.", then "Anything else?"
    """

    def __init__(self, speak: Speak):
        self._speak = speak
        self._said: set[str] = set()
        self._queue: list[str] = []
        self._started = False  # the first sentence went to the speaker
        self._worker: asyncio.Task | None = None

    @property
    def spoke(self) -> bool:
        """Whether any of this turn's text went to the speaker."""
        return self._started or bool(self._queue)

    def say(self, sentence: str) -> None:
        """A sentence that is not the model's (what the runtime tells), queued now."""
        self._queue.append(sentence.strip())
        self._drain_soon()

    def answer(self, text: str) -> None:
        """The answer, complete: its sentences queued in order, none said twice."""
        for sentence in (s.strip() for s in _sentences(text)):
            if sentence and sentence not in self._said:
                self._said.add(sentence)
                self._queue.append(sentence)
        self._drain_soon()

    def _drain_soon(self) -> None:
        if self._queue and (self._worker is None or self._worker.done()):
            self._worker = asyncio.create_task(self._drain())
            _SPEAKING.add(self._worker)
            self._worker.add_done_callback(_SPEAKING.discard)

    async def _drain(self) -> None:
        while self._queue:
            # The first sentence goes alone, because then it is heard as soon
            # as it is made. The rest goes as one batch, made while the first plays.
            first = not self._started
            self._started = True
            batch = self._queue.pop(0) if first else " ".join(self._queue)
            self._queue = self._queue if first else []
            try:
                await self._speak(batch)
            except Exception as e:  # the chat has the answer, the speaker is extra
                _log.warning("speaking failed: %s", e)
                return


# ── Cutting sentences ───────────────────────────────────────────────────────

def _sentences(text: str) -> list[str]:
    """`text` cut at every sentence end."""
    parts, start = [], 0
    for end in _END.finditer(text):
        if _ABBREVIATION.search(text[start:end.start()]):
            continue
        parts.append(text[start:end.start()])
        start = end.end()
    return parts + [text[start:]]
