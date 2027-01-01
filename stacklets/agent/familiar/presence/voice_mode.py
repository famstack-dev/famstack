"""Voice mode: a room whose conversation is heard as well as read.

Voice mode speaks the turns of a voice room (`Message.voice_room`) in the
house. It speaks the answers to typed messages too. It fills the wait the
way a person fills it. First comes a short phrase at once ("I'll check the
shopping list"). Next comes what a change did, as soon as it is done
("Milk is on the Shopping list"). Then comes what a long command is
doing ("Looking through the documents"), and then the answer.

The chat still gets the text, marked as spoken by the bot. Every other
room is left alone. There, `aloud` speaks an answer when someone asks to
hear it (`familiar.presence.aloud`).

    voice = VoiceMode(say=speak, lines=StatusLines.discover([stacklets], own, tool="stack"))
    plugins = Plugins([voice])
    await run_turn(model, tools, prompt, talk, turn, plugins=plugins)

Voice mode is a room mode, not a bot setting. The people in a room set it
in the room's own config (the Matrix bot: `!config voice on`). The adapter
puts it on the message, and the turn carries it (`Turn.voice_room`). A bot
with a speaker always has voice mode. It acts on voice room turns and on
nothing else.

`voice` is no plugin: a settings file that lists it gets
one warning (`familiar.agent.capabilities`).

| The turn | Voice mode | `aloud` |
|---|---|---|
| Marge in the living room, a voice room: "What's on the shopping list?" | the filler, then the answer | declines: "Not needed" |
| Marge in the kitchen: "Stacky, read me the shopping list." | nothing | speaks the answer once |
| Marge in the kitchen: "Stacky, what's on the shopping list?" | nothing | nothing |

One flag decides. Each plugin takes one side of it. Because of that, no
turn is ever spoken twice.

The plugin knows no channel. What it says goes to a `Say`, one call per
utterance. Each call returns once the utterance starts playing. The Matrix
bot gives it `stack ai say --no-wait`, the Mac's speaker. Another channel
(a browser, a speaker in another room) gives it its own.

When what is said
-----------------

```text
0.3 s   "Will do."                             the filler (`familiar.presence.fillers`)
0.4 s   memory list add groceries Milk         the command runs, 0.4 s
2.5 s   "Milk is on the list now."             the model's answer (`answer_ready`)
```

- **The filler** fits the message and the expected wait. It is the phrase
  for the kind of message. Before it comes "One moment." when the turn's
  uncached prompt is long (`Turn.uncached_tokens`). A thank-you gets none: the
  runtime answers it (`familiar.presence.courtesy`). Each turn's choice goes on its
  record, in `TurnResult.notes["filler"]`.
- **A status line** is said only for a long command in a long turn. The
  turn has waited `STATUS_AFTER_TURN` for its answer, and the command has
  run `STATUS_AFTER_COMMAND`. On the test machine a status line that had started
  delayed a ready answer by 3 s. A quick add is confirmed by the answer a
  moment later anyway. The chat shows every status line.

| The turn | Status line |
|---|---|
| warm, a quick add, answer at 2.5 s | none |
| a document search from 3 s, running 15 s | at 10 s, "Looking through the documents." |
| cold, the add runs at 31 s for 0.4 s | none: "One moment.", "Will do.", then the answer |
| cold, a search runs at 31 s for 8 s | at 33 s |

- **A change that failed** is told by the turn loop, not the model
  (`familiar.toolbox.changes`). This module says it (`told`). A change that
  worked is the model's to confirm, in the answer.
- **The answer** is spoken once its reply is complete and asks for no tool.
  It is spoken only when no failure stands after every rewrite
  (`familiar.loop`). Nothing heard
  can be taken back.
- **How an answer is written to be heard** is the plugin's section of the
  shared prompt (`HEARD`). The shared prompt is the same for every room.
  For that reason, the section says when it applies: to a message whose
  context says it comes from a voice room (`familiar.loop.turns.VOICE_ROOM`).

Why it works this way (a dry run and trials on the test machine):

- An utterance is heard 1.3 to 1.6 s after it is asked for, because
  `./stack` must start and German speech must be synthesized. For that
  reason, the filler is asked for at once.
- The house has one speaker: what was to fill the wait and has not started
  is dropped once the answer starts (`familiar.presence.speaking`).
- Two `ai say` calls at once play in the order their speech is ready.
  That is not the order in which they were asked. For that reason, the
  speaker gets one utterance at a time.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from typing_extensions import override

from ..kernel import Plugin
from .aloud import Say, Speech
from .fillers import FillerChoices, PhraseBook, Selector
from .speaking import Speaker, TurnVoice, Utterance, keep
from .status_lines import StatusLines

__all__ = ["FILLER_AFTER", "HEARD", "STATUS_AFTER_COMMAND", "STATUS_AFTER_TURN", "Say",
           "VoiceMode"]

# How soon after the message the filler is asked for: it is heard about 1.5 s later.
FILLER_AFTER = 0.3
# A status line waits until the turn has waited this long for its answer.
STATUS_AFTER_TURN = 10.0
# ... and until its command has run this long: a quick command is told by its outcome.
STATUS_AFTER_COMMAND = 2.0

# How an answer in a voice room is written to be heard: the rules that listeners
# and voice vendors agree on, with example answers. The examples are there
# because a rule alone still left lists in one answer in seven
# ("Speechworthy instruction-tuned language models", 2024). Numbers keep
# today's rule until a test on a local engine decides between spoken form and a
# normalizer before the speech. The model does not take the examples for
# facts, because they use no family's data.
#
# A change is confirmed without a closing question. With "Sonst noch was"
# ("anything else") in the example, the model closed every change with it. It did so in
# every room.
# That happened in 8 of 10 adds in a text room and 7 of 10 in a voice room.
# Without it, the count was 0 of 10 each (A/B on the family's model).
HEARD = """\
## Answers in a voice room

A message whose context says "This room is a voice room" is answered for the ear: your answer is heard in the house and shown in the chat. Write that answer this way:

- Start with the answer, in a short sentence. Details come after it.
- Say one to three sentences. Say more only when someone asks for more.
- Put one idea in each sentence, the subject first, in everyday words.
- Use no lists, markdown, parentheses, symbols, links or emoji.
- When there are several items, name two or three, then ask whether to read the rest.
- Ask at most one question in an answer.
- Before you delete something or send something in someone's name, ask.
- When you are not sure which name or thing is meant, ask a short either-or question. Do not guess.
- Answer in the language the <context> names. Use simpler words with a child.
- Say numbers as people say them.
- Vary your wording. The examples show the style: do not copy their words.

Examples of the final answer, written after the commands ran. Look things up and make changes with the commands, as always:

> Was steht auf der Einkaufsliste?
> Neun Sachen, zuerst Milch, Brot und Äpfel. Soll ich den Rest vorlesen?

> Setz Kaffee und Milch auf die Liste.
> Kaffee und Milch stehen jetzt auf der Einkaufsliste.

> Setz Käse auf die Liste.
> Auf die Einkaufsliste oder auf die Grillliste?

> What's on tomorrow?
> Two things: the dentist at nine, and football practice at four.
"""


class VoiceMode(Plugin):
    """Speaks each turn of a voice room, from the first filler to the answer.

    A turn hears a filler at once and then what a change did. A long command
    in a long turn also gets a status line. Then the answer is spoken.

    A turn of any other room (`Turn.voice_room` false) hears nothing from
    it and gets no filler on its record.

    `clock` and `sleep` are the plugin's sense of time. A test passes a
    scripted clock. `line_of` gives the command line a tool call runs
    (`Tools.line`). A list is named by its title, from the turn (`Turn.list_titles`).

    `detect_language` tells an answer's language (`Ports.detect_language`).
    Every utterance goes with a language: the answer's own when it can be
    told, else the turn's. The reason is that `ai say` cannot tell the
    language of a short sentence.

        voice = VoiceMode(say=speak, lines=lines, line_of=tools.line)
    """

    name = "voice"

    def __init__(self, say: Say, lines: StatusLines, *,
                 line_of: Callable[[str, dict], str | None] | None = None,
                 filler_after: float = FILLER_AFTER,
                 status_after_turn: float = STATUS_AFTER_TURN,
                 status_after_command: float = STATUS_AFTER_COMMAND,
                 book: PhraseBook | None = None, selector: Selector | None = None,
                 detect_language: Callable[[str], str] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[object]] = asyncio.sleep):
        self._speaker = Speaker(say)
        self._detect = detect_language or (lambda text: "")
        self._lines, self._line_of = lines, line_of
        self._filler_after = filler_after
        self._after_turn, self._after_command = status_after_turn, status_after_command
        self._fillers = FillerChoices(book, selector)
        self._clock, self._sleep = clock, sleep
        self._turns: dict[int, TurnVoice] = {}

    @override
    def system_section(self) -> str:
        return HEARD

    @override
    async def agent_start(self, turn) -> None:
        if not turn.voice_room:  # a room mode: every other hook finds no `TurnVoice` for the turn
            return
        key = id(turn)
        voice = TurnVoice(turn.language or _FALLBACK_LANGUAGE, started=turn.started)
        # The answer's sentences keep their turn's `TurnVoice`, because they
        # are spoken after the turn ended (`agent_end` follows at once).
        voice.speech = Speech(lambda text: self._say_answer(key, voice, text))
        self._turns[key] = voice
        said = self._fillers.choose(turn, voice.language)
        if self._fillers.long_wait(turn) and said:
            # The opener at once, the phrase for the message after it: a long wait.
            for text in said:
                self._utter(key, voice, text)
        elif said:
            voice.filler = keep(asyncio.create_task(self._fill(key, said)))

    @override
    async def told(self, sentence: str, turn) -> None:
        if voice := self._turns.get(id(turn)):
            voice.told = True
            self._utter(id(turn), voice, sentence, answer=True, language=voice.language)

    @override
    async def tool_execution_start(self, reply, turn) -> None:
        voice = self._turns.get(id(turn))
        if voice is None or voice.background or not reply.tool_calls:
            return
        voice.round += 1
        voice.running = True
        line = self._status(reply.tool_calls[-1], voice.language, turn.list_titles)
        voice.waits.append(keep(asyncio.create_task(
            self._status_when_due(id(turn), voice, voice.round, line, self._clock()))))

    @override
    async def moved_to_background(self, line: str, turn) -> bool:
        """Say the line, and no status line after it. The chat gets it from someone else."""
        voice = self._turns.get(id(turn))
        if voice and not voice.answered:
            voice.background = True
            self._utter(id(turn), voice, line)
        return False

    @override
    def tool_result(self, name: str, text: str, turn) -> str:
        if voice := self._turns.get(id(turn)):
            voice.running = False  # the round's commands ran
        return text

    @override
    async def answer_ready(self, answer: str, turn) -> bool:
        voice = self._turns.get(id(turn))
        if voice is None:
            return False
        voice.answered = True
        voice.speech.answer(answer)
        return voice.speech.spoke or voice.told

    @override
    async def agent_end(self, result, turn) -> None:
        if voice := self._turns.pop(id(turn), None):
            for task in [voice.filler, *voice.waits]:
                if task:
                    task.cancel()
        if (chosen := self._fillers.record(turn)) and result is not None:
            result.notes["filler"] = chosen

    # ── What is said, and when ────────────────────────────────────────────

    async def _fill(self, key: int, said: list[str]) -> None:
        """The phrase for the message, unless something was said first."""
        await self._sleep(self._filler_after)
        voice = self._turns.get(key)
        if voice is not None and voice.asked_at is None:
            for text in said:
                self._utter(key, voice, text)

    async def _status_when_due(self, key: int, voice: TurnVoice, round_: int, line: str,
                               began: float) -> None:
        """The round's status line, once the turn and the command have waited long
        enough, if the round still runs and no answer came."""
        due = max(voice.started + self._after_turn, began + self._after_command)
        await self._sleep(max(0.0, due - self._clock()))
        if (self._turns.get(key) is not voice or voice.round != round_ or not voice.running
                or voice.answered or voice.background or not line or line in voice.said):
            return
        # The general line ("One moment") only fills a wait nothing filled yet.
        if voice.asked_at is None or not self._general(line):
            self._utter(key, voice, line)

    async def _say_answer(self, key: int, voice: TurnVoice, text: str) -> None:
        """Sentences of the answer, as `Speech` hands them over, to the speaker."""
        self._utter(key, voice, text, answer=True)

    def _status(self, call, language: str, names: dict[str, str]) -> str:
        """A tool call's status line, as said: no quotation marks, no trailing dots."""
        arguments = call.arguments or {}
        if self._line_of and (line := self._line_of(call.name, arguments)):
            name, arguments = self._lines.table.tool, {"command": line}
        else:
            name = call.name
        return _spoken(self._lines.line(name, arguments, language, names))

    def _general(self, line: str) -> bool:
        return line in {_spoken(t) for t in self._lines.general()}

    def _utter(self, key: int, voice: TurnVoice, text: str, *, answer: bool = False,
               language: str | None = None) -> None:
        voice.asked_at = self._clock()
        voice.said.add(text)
        # The answer is read in its own language, which may not be the question's.
        # An answer too short to tell ("Gern geschehen.") is read in the turn's.
        if language is None:
            language = (self._detect(text) if answer else "") or voice.language
        self._speaker.add(Utterance(text, language, key, answer))




# ── Saying a status line ──

# The language of a turn that does not know its own: phrases are chosen in it.
_FALLBACK_LANGUAGE = "en"
# A status line is written for the chat: "Suche nach „zelt“…". Said, its
# quotation marks and trailing dots are no part of it.
_QUOTES = str.maketrans("", "", "„“”‚‘’\"")


def _spoken(line: str) -> str:
    return line.translate(_QUOTES).rstrip(" .…")
