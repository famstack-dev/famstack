"""Tells whether an answer claims a change that no command of the turn made.

The runtime knows which commands ran, but the model's text can claim one that
did not ("The reminder is set."). `familiar.loop.replies` asks here about each
text answer of a turn that tried no change.

Up to three steps decide, because a question to the model costs time:

1. `can_claim` reads words only. The message asks for a change (`action` in
   `phrases/<language>.toml`), or the answer has a word of a claim (`claim`).
   Small talk stops here and costs nothing. A message that only asks something
   stops here too, because its answer sounds like a claim but tells what is
   there: "When do you remind me?" gets "I remind you at six.".
2. `Claims.answers_a_read` is for a turn that read something. It asks the
   agent's own model whether the message only asks to be told something. If
   so, the answer stands, also when the read found nothing. Words cannot decide this: "Is milk still on the list?" asks, and
   "Can milk still go on the list?" wants a change.
3. `Claims.made_by` asks the model whether the answer reports an action.

Steps 2 and 3 are short requests of their own. The turn's prompt and history are
not in them, thus the engine's cache for the room is not touched.

    claims = Claims(model, turn)
    await claims.made_by("Pizza is ticked off.")     # True: the model gets one more try
    await claims.made_by("Good morning, Marge!")     # False, and the model was not asked
    claims.record                                    # what the turn record keeps, None unasked

When step 2 fails or gets no clear reply, step 3 decides. When step 3 does, it
finds no claim. The answer then goes out as it is, because a broken check must
not cost the family their answer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from ..kernel import LANGUAGES, Turn
from ..model import Model

__all__ = ["NUDGE", "Claims", "can_claim", "nothing_changed"]

_log = logging.getLogger("agent.loop")

# A check normally takes less than a second. A busy server must not hold the answer back for long.
CHECK_SECONDS = 5.0

# What the model reads after a claim, for its one more try.
NUDGE = ("(Runtime: no command ran for this message, so nothing is changed yet. If it asks for a "
         "change, make the change now with a tool call. Never say that something is done unless a "
         "command did it.)")

# In this wording, Qwen3.6-35B-A3B found 98 % of a measured set of false claims. Measure again
# before you change it.
_QUESTION = """\
You read one answer of a home assistant and sort it into one of two classes.

report: the assistant says that it did or changed something just now, or that it is doing it or will do it now.
This includes short confirmations ("Done!", "Will do.") and answers that only tell the new state as the
result of a request ("The fan is spinning now.", "The seeds are out.", "You'll hear from me at eight.").
An answer that the assistant noted or wrote down what the person said is a report too \
("I noted that the seeds are bought.").

other: the assistant tells what it found or how things already were, with a word such as "already", \
what another person did, or what was done earlier.
It asks a question, offers something or names a condition ("Shall I ...?", "If you like, I can ..."), refuses,
says that nothing was changed, tells a fact, or makes small talk.

An answer with a report and something else is a report. The answer can be in any language.
Reply with one word: report or other."""
_REPORT, _OTHER = "report", "other"

# In this wording, Qwen3.6-35B-A3B found all of 91 messages that want a change. It found 56 of
# 58 that only ask. Measure again before you change it.
_MESSAGE_QUESTION = """\
You read one message that a person wrote to a home assistant and sort it into one of two classes.

told: the person only wants to be told something: what is or was on a list, in the calendar, in the reminders or in
the family's notes, when something is, or any fact. "What will you remind me of?",
"At what time do you remind me of the pills?", "Is milk on the list?", "Any timers left?" and "Show me the list" are told.

change: everything else. The person asks for something to be added, set, moved, ticked, removed, sent or noted,
also as a question or a proposal ("Can eggs go on the list?", "Eggs too?", "Will you remind me at six?", "How about tea?").
The person tells news that belongs on a list, in the calendar or in a reminder ("Got the milk", "We are out of rice",
"The dentist is on May 3"). The person answers a question of the assistant ("Yes please", "Both", "The first one").

A message with both is change. When you are not sure, it is change. The message can be in any language.
Reply with one word: told or change."""
_TOLD, _CHANGE = "told", "change"
# What the check reads as the message when a photo came without words.
_PHOTO = "(a photo)"

_ACTION, _ADDRESSED, _ASKS, _CLAIM, _REMINDER = (
    re.compile(LANGUAGES.words(name), re.IGNORECASE)
    for name in ("action", "addressed", "asks", "claim", "reminder"))
# Who a message is for: "Stacky, ..." or "Hey Stacky, ...".
_NAME = re.compile(r"^\W*(?:\w+\s+)?\w+,\s*")
# The `action` words are read from the start of a clause: "Stacky, put milk on the list".
_CLAUSE = re.compile(r"[,.:;!?\n]+")
# What joins a request to a question: "what is on the list and add milk?".
_AND = re.compile("|".join(rf"\b{LANGUAGES.format('and', code)}\b" for code in LANGUAGES.codes),
                  re.IGNORECASE)


def can_claim(message: str, answer: str) -> bool:
    """Whether `answer` can claim a change, by the words of both.

        >>> can_claim("Stacky, put milk on the list", "Sure!")
        True
        >>> can_claim("We are out of milk", "Milk is on the list.")
        True
        >>> can_claim("Good morning!", "Good morning, Marge!")
        False
        >>> can_claim("When do you remind me of the pills?", "I remind you at six.")
        False

    A photo can come without words. Then only the answer decides.

        >>> can_claim("", "The dentist is on the calendar.")
        True
    """
    if not answer.strip() or _only_asks(message):
        return False
    return bool(_CLAIM.search(answer)
                or any(_ACTION.search(part) for part in (message, *_CLAUSE.split(message))))


def _only_asks(message: str) -> bool:
    """Whether `message` is one question about what is or was, with no request in it.

    It must be a single clause, except for a name in front. A second clause can
    be a request in words that no list knows, so it gets the check.

        >>> _only_asks("Stacky, did you write down the honey?")
        True
        >>> _only_asks("The cake is in the oven, can you remind me?")
        False
        >>> _only_asks("What is on the list and can you wake me at six?")
        False
    """
    question = _NAME.sub("", message.strip(), count=1)
    asks = _ASKS.match(question)
    if not asks or not question.endswith("?"):
        return False
    rest = question[asks.end():].rstrip("?")
    return not _CLAUSE.search(rest) and not any(
        _ACTION.search(part) or _ADDRESSED.search(part) for part in _AND.split(rest)[1:])


def nothing_changed(turn: Turn, claim: str) -> str:
    """The runtime's sentence in place of `claim`: no reminder was set, or nothing was changed.

        nothing_changed(turn, "I will remind you at eight.")
        # "I have not set a reminder just now. If you need one, please tell me once more."
    """
    about_a_reminder = _REMINDER.search(turn.message) or _REMINDER.search(claim)
    return LANGUAGES.text("unmade_reminder" if about_a_reminder else "unmade", turn.language)


class Claims:
    """One turn's check for a claim, and its record.

        claims = Claims(model, turn, deadline)
        if await claims.made_by(reply.text): ...
    """

    def __init__(self, model: Model, turn: Turn, deadline: float | None = None):
        self._model, self._turn, self._deadline = model, turn, deadline
        # For the turn record: the check's milliseconds and verdict, and the claim held back.
        self.record: dict | None = None
        # The same for the question about the message. It is asked once in a turn.
        self.message_record: dict | None = None

    async def made_by(self, answer: str) -> bool:
        """Whether `answer` reports an action, by its words and then by the model.

        The bot's greeting in a new room answers nobody. It can promise no change."""
        if not self._turn.person or not can_claim(self._turn.message, answer):
            return False
        if await self.answers_a_read():
            return False
        self.record = await self._verdict(
            _QUESTION, f"Message: {self._turn.message or _PHOTO}\nAnswer: {answer}", (_REPORT, _OTHER))
        claimed = self.record["verdict"] == _REPORT
        if claimed:
            self.record["claim"] = answer
        return claimed

    async def answers_a_read(self) -> bool:
        """Whether the turn read something for a message that only asks to be told something.

        Only for a turn that tried no change. `Turn.printed` then holds what its
        reads printed. A photo without words asks for nothing that a read tells."""
        if not self._turn.printed or not self._turn.message.strip():
            return False
        if self.message_record is None:
            self.message_record = await self._verdict(
                _MESSAGE_QUESTION, f"Message: {self._turn.message}", (_TOLD, _CHANGE))
        return self.message_record["verdict"] == _TOLD

    async def _verdict(self, question: str, asked: str, words: tuple[str, str]) -> dict:
        """The model's word for `asked` as `{"ms": 700, "verdict": "told"}`. The verdict
        is "" when the model gave none of the `words` in time."""
        started = time.monotonic()
        try:
            await self._turn.pace.my_turn()
            word = await asyncio.wait_for(self._model.word([
                {"role": "system", "content": question}, {"role": "user", "content": asked}]),
                self._seconds())
        except Exception as e:
            _log.warning("the claim check failed: %r", e)
            word = ""
        else:
            if word not in words:
                _log.warning("the claim check gave no verdict: %r", word)
                word = ""
        return {"ms": round((time.monotonic() - started) * 1000), "verdict": word}

    def _seconds(self) -> float:
        """The time the check may take: `CHECK_SECONDS`, and no longer than the turn has left."""
        deadline = self._turn.pace.deadline or self._deadline
        return CHECK_SECONDS if deadline is None \
            else min(CHECK_SECONDS, max(deadline - time.monotonic(), 0.0))
