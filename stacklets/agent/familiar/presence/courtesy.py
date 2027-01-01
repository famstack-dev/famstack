"""The courtesy reply: a thank-you answered by the runtime, never by the model.

A thank-you needs no lookup and no thought, and on a local engine a model
call costs seconds. For that reason, in a voice room the runtime answers it
from the phrase book (`phrases/<language>.toml`, kind `thanks`):

    courtesy = Courtesy(PhraseBook.load())
    courtesy.reply("Thank you!", "en")              # "You're welcome."  the whole answer
    courtesy.reply("Thanks, and tomorrow?", "en")   # None: there is more to answer
    courtesy.preface("Thanks, and tomorrow?", "en") # "No problem."

- **A thank-you and nothing else** is the whole answer (`reply`). The
  bot's courtesy answerer sends it and the house hears it. The
  conversation records it as the runtime's, with no model call.
- **A thank-you with more in it** ("Thanks, and tomorrow?") gets its courtesy
  as the first sentence the runtime tells (`preface`). The runtime tells it
  as it tells a change: first in the answer, spoken at once. The model
  reads that it was told (`familiar.loop.already_told`) and answers the
  rest. Chat and house both get the sentence, because it is part of the
  answer. Because of that, the note to the model is true whatever the
  speaker is doing.

Which messages are a thank-you is decided by rules on their words
(`familiar.presence.fillers.kind_of`): no model call. Outside a voice
room (`Turn.voice_room` false) the courtesy stays out. There a thank-you
goes to the model, as any message does.
"""

from __future__ import annotations

from .fillers import (
    THANKS,
    THANKS_AND_MORE,
    PhraseBook,
    courtesy,
    kind_of,
    least_recent,
    thanks_language,
)

__all__ = ["Courtesy"]


class Courtesy:
    """Chooses the courtesy phrase for a thank-you, never the same twice in a row.

        courtesy = Courtesy(PhraseBook.load())
        courtesy.reply("Thanks a lot!", "en")    # "You're welcome."
        courtesy.reply("Thanks a lot!", "en")    # "No problem."
    """

    def __init__(self, book: PhraseBook | None = None):
        self.book = book or PhraseBook.load()
        self._recent: list[str] = []
        self.last: dict | None = None  # the last choice, for the turn record

    def reply(self, text: str, language: str) -> str | None:
        """The whole answer to a thank-you and nothing else, or None for any other message.

        It answers in `language`, the turn's. A turn without one takes the
        language of the thank-you ("Danke!" is German).
        """
        return self._choose(language or thanks_language(text)) if courtesy(text) else None

    def preface(self, text: str, language: str) -> str | None:
        """The courtesy the runtime tells first, for a thank-you with more in it.

        None for any other message."""
        if kind_of(text) != THANKS_AND_MORE:
            return None
        return self._choose(language or thanks_language(text))

    def _choose(self, language: str) -> str | None:
        candidates = self.book.matching(language, kind=THANKS)
        if not candidates:
            return None
        phrase = least_recent(candidates, self._recent)
        self._recent = [*self._recent, phrase.key][-8:]
        self.last = {"selector": "courtesy", "phrases": [phrase.key], "language": language}
        return phrase.text
