"""The house's speaking: one voice for every utterance, and what one turn says.

The house has one speaker. Voice mode asks it for fillers, status lines
and the answer's sentences (`familiar.presence.voice_mode`). Two `ai say`
calls at once play in the order their speech is ready, not in the order
they were asked. Therefore `Speaker` sends one utterance at a time, in the
order asked. What was to fill the wait and has not started is dropped once
the answer starts.

    speaker = Speaker(say)
    speaker.add(Utterance("Will do.", "en", turn=1))                          # the filler
    speaker.add(Utterance("Milk is on the Shopping list.", "en", 1, answer=True))

`TurnVoice` is one turn's speaking: its language, its answer's sentences
and what was said. The speaking outlives its turn, because the answer's
sentences play after the turn ended. `keep` holds such a task until it is
done, because the event loop holds tasks only weakly.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from .aloud import Say, Speech

__all__ = ["Speaker", "TurnVoice", "Utterance", "keep"]

# The log lines keep voice mode's name, which the operators know.
_log = logging.getLogger("agent.voice")

# The speaking outlives its turn, and the event loop holds tasks only weakly.
_TASKS: set[asyncio.Task] = set()


@dataclass
class Utterance:
    """One thing to say: a filler or status line, or a part of the answer.

        Utterance("Will do.", "en", turn=id(turn))                      # a filler
        Utterance("Anything else?", "en", turn=id(turn), answer=True)   # a part of the answer
    """

    text: str
    language: str
    turn: int
    answer: bool = False


class Speaker:
    """The house's one voice: utterances in the order asked, one at a time.

    The speaker makes a whole call before any of it plays. Because of this,
    a turn's first answer utterance goes alone: it is heard as soon as it is
    made. The answer sentences that wait together after it go as one call.
    `ai say` speaks that call sentence by sentence and synthesizes the next
    one while one plays.

        speaker = Speaker(say)
        speaker.add(Utterance("Will do.", "en", turn=1))
        speaker.add(Utterance("Milk is on the Shopping list.", "en", 1, answer=True))
    """

    def __init__(self, say: Say):
        self._say = say
        self._queue: list[Utterance] = []
        self._worker: asyncio.Task | None = None
        self._answering: int | None = None  # the turn whose answer started playing

    def add(self, utterance: Utterance) -> None:
        """Queue `utterance`. An answer drops the turn's fillers that have not started."""
        if utterance.answer:
            # The wait is over: what was to fill it and has not started goes.
            self._queue = [u for u in self._queue if u.answer or u.turn != utterance.turn]
        self._queue.append(utterance)
        if self._worker is None or self._worker.done():
            self._worker = keep(asyncio.create_task(self._drain()))

    async def _drain(self) -> None:
        while self._queue:
            first = self._queue.pop(0)
            text = first.text
            if first.answer and first.turn != self._answering:
                self._answering = first.turn  # its first answer utterance goes alone
            else:
                while (first.answer and self._queue and self._queue[0].answer
                       and self._queue[0].turn == first.turn):
                    text += " " + self._queue.pop(0).text
            try:
                await self._say(text, first.language)
            except Exception as e:  # the chat has the answer, and the speaker is extra
                _log.warning("speaking failed: %s", e)


@dataclass
class TurnVoice:
    """One turn's speaking: its language, its answer's sentences, what was said.

    Voice mode keeps one for each turn of a voice room, from `agent_start`
    until the turn ends. Its tasks are the filler and the status lines not
    yet due. The turn's end cancels them.

        voice = TurnVoice("en", started=clock())
        voice.said.add("Will do.")
    """

    language: str
    speech: Speech | None = None
    started: float = 0.0  # when the turn began, on the plugin's clock
    asked_at: float | None = None
    said: set[str] = field(default_factory=set)
    filler: asyncio.Task | None = None
    waits: list[asyncio.Task] = field(default_factory=list)  # status lines not yet due
    round: int = 0  # the tool round running now
    running: bool = False
    answered: bool = False
    background: bool = False  # the house heard that the answer comes later
    told: bool = False  # the runtime told what a change did


def keep(task: asyncio.Task) -> asyncio.Task:
    """Hold `task` until it is done, and return it.

        voice.filler = keep(asyncio.create_task(fill()))
    """
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return task
