"""The agent's answer spoken on the Mac, when someone asks to hear it.

When someone asks to hear the answer ("answer on the Mac"), the model
calls `stack aloud` and answers as usual. The family should hear the first
sentence as soon as it is made. They should hear every sentence once and in
order. They should get the answer in the chat even when the speaker fails. These tests drive the
module the way the loop does: the command, then the complete answer.
"""

from __future__ import annotations

import asyncio

from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, STACKY  # noqa: E402,F401

from stacklets.agent.familiar.kernel import Turn  # noqa: E402
from stacklets.agent.familiar.presence.aloud import Aloud  # noqa: E402


class Speaker:
    """Stands in for `stack ai say`: records what it was given, and plays
    each batch until the test lets it finish."""

    def __init__(self, *, fails: bool = False):
        self.said: list[str] = []
        self.languages: list[str] = []
        self.fails = fails
        self.playing = asyncio.Event()

    async def __call__(self, text: str, language: str) -> None:
        self.said.append(text)
        self.languages.append(language)
        if self.fails:
            raise RuntimeError("no speech server")
        await self.playing.wait()


async def _answer(aloud: Aloud, turn: Turn, reply: str) -> str:
    """The answer as the loop hands it over, complete; the chat's text."""
    answer = await aloud.message_end(reply, turn)
    return f"🔊 {answer}" if await aloud.answer_ready(answer, turn) else answer


async def _settle(speaker: Speaker) -> None:
    speaker.playing.set()
    for _ in range(5):
        await asyncio.sleep(0)


def _turn() -> Turn:
    return Turn(person="homer", room="!dm:simpson", language="en")


async def test_nothing_is_spoken_unless_someone_asked_to_hear_it():
    speaker = Speaker()
    aloud = Aloud(say=speaker)

    answer = await _answer(aloud, _turn(), "Poker night is on tonight. At nine.")
    await _settle(speaker)

    assert speaker.said == []
    assert answer == "Poker night is on tonight. At nine."


async def test_the_first_sentence_is_heard_alone_then_the_rest_in_order():
    """The first sentence starts playing while the rest is synthesized."""
    speaker, turn = Speaker(), _turn()
    aloud = Aloud(say=speaker)
    await aloud.command[2]("", turn)

    answer = await _answer(aloud, turn, "Poker night is on tonight. Moe is coming. Barney too.")
    await asyncio.sleep(0)
    first = list(speaker.said)
    await _settle(speaker)

    assert first == ["Poker night is on tonight."]
    assert answer == "🔊 Poker night is on tonight. Moe is coming. Barney too."
    assert speaker.said == ["Poker night is on tonight.", "Moe is coming. Barney too."]


async def test_what_the_runtime_told_is_heard_first_then_the_answer():
    speaker, turn = Speaker(), _turn()
    aloud = Aloud(say=speaker)
    await aloud.command[2]("", turn)

    await aloud.told("Coffee is on the Shopping list.", turn)
    await _answer(aloud, turn, "Anything else?")
    await _settle(speaker)

    assert speaker.said == ["Coffee is on the Shopping list.", "Anything else?"]


async def test_a_time_or_an_abbreviation_does_not_end_a_sentence():
    speaker, turn = Speaker(), _turn()
    aloud = Aloud(say=speaker)
    await aloud.command[2]("", turn)

    await _answer(aloud, turn, "At 21.00, e.g. with Moe.")
    await _settle(speaker)

    assert speaker.said == ["At 21.00, e.g. with Moe."]


async def test_the_chat_gets_the_answer_when_the_speaker_fails():
    speaker, turn = Speaker(fails=True), _turn()
    aloud = Aloud(say=speaker)
    await aloud.command[2]("", turn)

    answer = await _answer(aloud, turn, "Poker night is on tonight. At nine.")
    await aloud.agent_end(None, turn)
    await _settle(speaker)

    assert answer.endswith("Poker night is on tonight. At nine.")
