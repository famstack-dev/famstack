"""What the agent says before its answer: a phrase that fits the message and the wait.

A filler that fits sounds like someone listening. The same "One moment"
for "Thanks!" and for "What's on tomorrow?" sounds like a machine. For that
reason, the phrase follows the kind of message:

- a question that needs a lookup: "One moment, I'll look.", or the topic
  when the message names one the agent has a tool for: "I'll check the
  shopping list."
- a request to do something: "Will do."
- an open question: "Hmm, let me think."
- a greeting or small talk: nothing, because the answer comes quickly
- a thank-you: nothing from here. The runtime answers it with "You're
  welcome" (`familiar.presence.courtesy`), as the whole answer or its first sentence.

A turn can have a long uncached prompt (`LONG_WAIT_TOKENS`, about 4 s of
reading on the test machine). Such a turn starts with "One moment." and
then the phrase for its kind. A greeting gets only "One moment.". Nothing else is said
while the agent works: "still working" phrases and longer phrases for a
slow turn sounded scripted, and the warm-up makes slow turns rare.

**The phrases are data, the choice is one function.** The phrases live in
`phrases/<language>.toml`, each with an id and its tags (kind, wait,
topic). `RuleSelector.choose` takes the turn's `Features` and returns the
phrase ids to say. Choosing costs no model call: rules on the message's
words, the list names the agent knows, the cache estimate. A decision
tree or a small model can replace the selector later without touching
the phrases or voice mode. Every `Choice` keeps its features, the
ids and the selector's name for the turn record.

    book = PhraseBook.load(Path("phrases"))
    features = Features("What's on the shopping list?", "en", uncached_tokens=40)
    choice = RuleSelector().choose(features, book)
    book.texts(choice)      # ["I'll check the shopping list."]
    choice.derived          # {"kind": "lookup", "topic": ["list", "shopping list"], "wait": "short"}

The selector gets the raw inputs, not a rule's reading of them. It gets
the message as written and its language. It also gets the cache estimate
and the family's list names. Because of that, a learned selector can do better than the
rules where the rules err.
The words the rules read live with the phrases, per language
(`familiar.kernel.language`).

`FillerChoices` applies this to one turn for voice mode. It builds the
turn's features, keeps the choice and gives it to the turn's record.
"""

from __future__ import annotations

import logging
import re
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from ..kernel import LANGUAGES, PHRASES

__all__ = ["ACTION", "LONG", "LONG_WAIT_TOKENS", "LOOKUP", "OPEN", "SHORT", "SOCIAL", "THANKS",
           "THANKS_AND_MORE", "Choice", "Features", "FillerChoices", "Phrase", "PhraseBook", "RuleSelector",
           "Selector", "courtesy", "kind_of", "least_recent", "thanks_language", "topic_of"]

# The log lines keep voice mode's name, because voice mode chooses the fillers.
_log = logging.getLogger("agent.voice")

# The kinds of message the rules tell apart.
LOOKUP = "lookup"
ACTION = "action"
OPEN = "open"
SOCIAL = "social"
THANKS = "thanks"
THANKS_AND_MORE = "thanks and more"
# How long a turn waits for its first token: a long wait opens with "One moment.".
SHORT = "short"
LONG = "long"
# A turn whose uncached part is longer than this waits long for its first
# token. That is about 4 s of reading on the test machine (oMLX: 3,017
# tokens in 6 s).
LONG_WAIT_TOKENS = 2_000
# The words the rules read, from every language's file (`familiar.kernel.language`).
_THANKS, _POLITE = LANGUAGES.words("thanks"), LANGUAGES.words("polite")
_BARE_THANKS = re.compile(rf"^\W*(?:(?:{_POLITE})\W+)*(?:{_THANKS})(?:\W+(?:{_POLITE}))*\W*$",
                          re.I)
_STARTS_THANKS = re.compile(rf"^\W*(?:(?:{_POLITE})\W+)*(?:{_THANKS})\b[\s,.!]*(?=\w)", re.I)
_SOCIAL, _ACTION, _OPEN, _LOOKUP, _CALENDAR, _DOCUMENT = (
    re.compile(LANGUAGES.words(name), re.I)
    for name in ("social", "action", "open", "lookup", "calendar", "document"))
# Two phrases said in a row share no word this long: not "One moment. One moment, I'll look".
_SHARED_WORD = 5


def courtesy(text: str) -> bool:
    """Whether `text` is a thank-you and nothing else.

    >>> courtesy("Great, thanks!"), courtesy("Thanks, and tomorrow?")
    (True, False)
    """
    return bool(_BARE_THANKS.match(text.strip()))


def thanks_language(text: str) -> str:
    """The language whose thank-you the message says, or "" when it says none.

    A thank-you is often too short to tell its language ("Danke!"). The
    household's language may also be another. On the test machine, a German
    "danke!" got the answer "You're welcome".

    >>> thanks_language("Stacky, danke!"), thanks_language("Thanks a lot!")
    ('de', 'en')
    """
    for code in LANGUAGES.codes:
        thanks = "|".join(f"(?:{p})" for p in LANGUAGES.words_of("thanks", code))
        if thanks and re.search(rf"\b(?:{thanks})\b", text, re.I):
            return code
    return ""


def kind_of(text: str, topics: Iterable[str] = ()) -> str:
    """The kind of message, by rules on its words: no model call.

    `topics` are the names the agent knows for its lists. A message that
    names one of them is a lookup.

        >>> kind_of("Please put donuts on the shopping list."), kind_of("And tomorrow?")
        ('action', 'lookup')
        >>> kind_of("Thanks, and tomorrow?"), kind_of("Hi Stacky!")
        ('thanks and more', 'social')
    """
    text = text.strip()
    if courtesy(text):
        return THANKS
    if _STARTS_THANKS.match(text):
        return THANKS_AND_MORE
    if _ACTION.search(text):
        return ACTION
    if _SOCIAL.search(text):
        return SOCIAL
    if _OPEN.search(text):
        return OPEN
    if "?" in text or _LOOKUP.search(text) or topic_of(text, "de", topics):
        return LOOKUP
    return OPEN


def topic_of(text: str, language: str, topics: Iterable[str] = ()) -> tuple[str, str] | None:
    """(topic, the name a phrase says) when the message names something the agent
    has a tool for: a list, the calendar, a document.

        >>> topic_of("Was steht auf der Einkaufsliste?", "de")   # the list word ends the noun
        ('list', 'Einkaufsliste')
        >>> topic_of("What is on the groceries list?", "en", ["groceries"])
        ('list', 'groceries list')
    """
    if _CALENDAR.search(text):
        return "calendar", ""
    for name in topics:
        if name and (found := re.search(rf"\b{re.escape(name)}\b", text, re.I)):
            # As the person said it, in the language's way of naming a list.
            return "list", LANGUAGES.format("list", language).format(name=found.group(0))
    if word := _list_word(text, language):
        return "list", word
    if _DOCUMENT.search(text):
        return "document", ""
    return None


@dataclass(frozen=True)
class Phrase:
    """One thing the agent may say before its answer, with the tags it is chosen by.

    >>> Phrase("list-check", "en", "I'll check the {name}.", "lookup", topic="list").key
    'en/list-check'
    """

    id: str
    language: str
    text: str
    kind: str
    wait: str = "any"
    topic: str = ""

    @property
    def key(self) -> str:
        """The id across languages, as the record keeps it: `en/lookup-check`."""
        return f"{self.language}/{self.id}"


class PhraseBook:
    """Every phrase of every language, by key.

        book = PhraseBook.load()
        [p.text for p in book.matching("en", kind="action")][:2]    # ["Will do.", "Sure, on it."]
    """

    def __init__(self, phrases: Iterable[Phrase]):
        self.phrases: dict[str, Phrase] = {}
        for phrase in phrases:
            if phrase.key in self.phrases:
                raise ValueError(f"two phrases are {phrase.key}")
            self.phrases[phrase.key] = phrase

    @classmethod
    def load(cls, folder: Path = PHRASES) -> PhraseBook:
        """The `[[phrase]]` entries of every `<language>.toml` in `folder`.

        Raises ValueError for a phrase whose language is not its file's, or
        two phrases with one key.
        """
        phrases = []
        for path in sorted(Path(folder).glob("*.toml")):
            for entry in tomllib.loads(path.read_text(encoding="utf-8")).get("phrase", []):
                phrase = Phrase(**entry)
                if phrase.language != path.stem:
                    raise ValueError(f"{path.name}: {phrase.id} is in {phrase.language}")
                phrases.append(phrase)
        return cls(phrases)

    def matching(self, language: str, *, kind: str, wait: str = "any",
                 topic: str = "") -> list[Phrase]:
        """The phrases with these tags, in file order.

        When the language has none, the English phrases."""
        for lang in (language, "en"):
            found = [p for p in self.phrases.values()
                     if p.language == lang and p.kind == kind and p.wait == wait
                     and p.topic == topic]
            if found:
                return found
        return []

    def texts(self, choice: Choice) -> list[str]:
        """What the choice says, the name of a list the message named put in."""
        name = (choice.derived.get("topic") or ("", ""))[1]
        return [self.phrases[key].text.format(name=name) for key in choice.phrases]


@dataclass(frozen=True)
class Features:
    """What a selector knows about a turn, and no rule's reading of it.

    It holds the message as written and its language. It also holds how much
    of the prompt the engine reads fresh, the family's list names and what
    was said lately. A learned selector starts from the same features.

        Features("What's on the shopping list?", "en", uncached_tokens=40,
                 names=("groceries", "Shopping"))
    """

    text: str
    language: str
    uncached_tokens: int = 0
    names: tuple[str, ...] = ()
    # The keys of the phrases chosen last, the latest last, across turns.
    recent: tuple[str, ...] = ()


@dataclass(frozen=True)
class Choice:
    """The phrases a selector chose for a turn, in the order they are said.

    `derived` is what the selector read the turn as. For the rules, that is
    the kind, the topic and the wait.

        choice = RuleSelector().choose(Features("Hello!", "en", uncached_tokens=9_000), book)
        choice.phrases, choice.derived["kind"]     # (("en/opener",), "social")
    """

    phrases: tuple[str, ...]
    selector: str
    features: Features = field(repr=False)
    derived: dict = field(default_factory=dict)

    def record(self) -> dict:
        """For the turn record: what the selector saw, what it read, what it chose."""
        features = asdict(self.features)
        features["names"] = list(self.features.names)
        features["recent"] = list(self.features.recent)
        return {"selector": self.selector, "phrases": list(self.phrases), "features": features,
                "derived": dict(self.derived)}


class Selector(Protocol):
    """What chooses the phrases for a turn.

    The rules choose today. A decision tree or a small model can choose later,
    over the same recorded features (familiar's `AGENTS.md`, principle 7).

        class Selector(Protocol):
            name: str      # on the turn record: which selector chose
            def choose(self, features: Features, book: PhraseBook) -> Choice: ...
    """

    name: str

    def choose(self, features: Features, book: PhraseBook) -> Choice:
        """The phrases to say for the turn, in order.

        An empty choice says none."""
        ...


class RuleSelector:
    """The first selector: rules on the message's words, the list names and the wait.

        choice = RuleSelector().choose(Features("Put donuts on the list.", "en"), book)
        book.texts(choice)     # ["Will do."]
    """

    name = "rules-1"

    def choose(self, features: Features, book: PhraseBook) -> Choice:
        """The phrases for this turn: the opener for a long wait, then the kind's."""
        kind = kind_of(features.text, features.names) if features.text else LOOKUP
        topic = topic_of(features.text, features.language, features.names)
        wait = LONG if features.uncached_tokens >= LONG_WAIT_TOKENS else SHORT
        derived = {"kind": kind, "topic": list(topic) if topic else None, "wait": wait}
        if kind in (THANKS, THANKS_AND_MORE):  # the runtime answers it (`familiar.presence.courtesy`)
            return Choice((), self.name, features, derived)
        recent, chosen = list(features.recent), []
        if wait == LONG:
            chosen += _take(book.matching(features.language, kind="any", wait=LONG), recent)
        if kind in (LOOKUP, ACTION, OPEN):
            topic_kind = topic[0] if topic and kind == LOOKUP else ""
            candidates = (book.matching(features.language, kind=kind, topic=topic_kind)
                          or book.matching(features.language, kind=kind))
            said = [book.phrases[key].text for key in chosen]
            chosen += _take([p for p in candidates if not _shares_a_word(p.text, said)]
                            or candidates, recent)
        return Choice(tuple(chosen), self.name, features, derived)


class FillerChoices:
    """Voice mode's filler choice for each turn: the phrases, and the record of why.

    It builds each turn's `Features` and asks the selector. It keeps the
    choice until the turn's record takes it. The phrase ids chosen in the
    last turns go into the next features, because then the phrases vary. A failing
    selector or list-name source costs the turn its filler, never the turn.

        fillers = FillerChoices(names=lambda: {"groceries": "Shopping"})
        fillers.choose(turn, "en")     # ["I'll check the shopping list."]
        fillers.long_wait(turn)        # False: a warm prompt
        fillers.record(turn)           # {"phrases": [...], "selector": "rules", ...}, then None
    """

    def __init__(self, book: PhraseBook | None = None, selector: Selector | None = None, *,
                 names: Callable[[], dict[str, str]] | None = None):
        self._book = book or PhraseBook.load()
        self._selector: Selector = selector or RuleSelector()
        self._names = names
        self._recent: list[str] = []  # phrase keys chosen, across turns
        self._choices: dict[int, Choice] = {}  # each turn's filler choice, for its record

    def choose(self, turn, language: str) -> list[str]:
        """The texts of the phrases chosen for `turn`, in `language`. The choice is kept."""
        features = Features(turn.message, language, uncached_tokens=turn.uncached_tokens,
                            names=tuple(self._topic_names()), recent=tuple(self._recent))
        try:
            chosen = self._selector.choose(features, self._book)
        except Exception as e:  # a turn without a filler is still answered
            _log.warning("no filler chosen: %s", e)
            chosen = Choice((), "none", features)
        self._choices[id(turn)] = chosen
        self._recent = [*self._recent, *chosen.phrases][-64:]
        return self._book.texts(chosen)

    def long_wait(self, turn) -> bool:
        """Whether the choice for `turn` expects a long wait (`LONG`)."""
        return self._choices[id(turn)].derived.get("wait") == LONG

    def record(self, turn) -> dict | None:
        """The record of the choice for `turn`, taken once. None when it had none."""
        chosen = self._choices.pop(id(turn), None)
        return chosen.record() if chosen else None

    def _topic_names(self) -> list[str]:
        """The names and titles of the family's lists, so a message naming one is a lookup."""
        if not self._names:
            return []
        try:
            titles = self._names()
        except Exception as e:  # a filler without the topic is still a filler
            _log.warning("list names not read: %s", e)
            return []
        return [*titles.keys(), *titles.values()]


def least_recent(candidates: Sequence[Phrase], recent: Sequence[str]) -> Phrase:
    """The candidates in turn: the first one not chosen since the group was last
    gone through. Because of this, none comes twice in a row while another fits.

        >>> a, b = Phrase("a", "en", "Will do.", "action"), Phrase("b", "en", "Got it.", "action")
        >>> least_recent([a, b], ["en/a"]).text
        'Got it.'
    """
    keys = {p.key for p in candidates}
    mine = [key for key in recent if key in keys]
    window = mine[-(len(candidates) - 1):] if len(candidates) > 1 else []
    for phrase in candidates:
        if phrase.key not in window:
            return phrase
    return candidates[0]


def _shares_a_word(text: str, said: Sequence[str]) -> bool:
    """Whether `text` repeats a long word of what was just said."""
    long_words = {w for t in said for w in re.findall(r"\w+", t.lower()) if len(w) >= _SHARED_WORD}
    return any(w in long_words for w in re.findall(r"\w+", text.lower()))


def _list_word(text: str, language: str) -> str:
    """A list the message names by its word ("the todo list", German "Einkaufsliste"), as a
    phrase says it in `language`; the turn's language is tried first."""
    for code in sorted(LANGUAGES.codes, key=lambda c: c != language):
        for pattern in LANGUAGES.words_of("list", code):
            if found := re.search(pattern, text, re.I):
                word = found.group(1)
                return LANGUAGES.format("list_word", language).format(
                    word=word, Word=word[:1].upper() + word[1:])
    return ""


def _take(candidates: Sequence[Phrase], recent: list[str]) -> list[str]:
    """The next candidate in turn, noted as said; [] when there is none."""
    if not candidates:
        return []
    key = least_recent(candidates, recent).key
    recent.append(key)
    return [key]
