"""How the agent sounds and shows up: voice mode, fillers, courtesy, status lines and personality.

A voice room speaks every answer on a speaker and plays a short filler while
the model works. Ordinary rooms stay quiet unless someone asks to hear an
answer (`aloud`). Courtesy replies answer thank-yous without a model call.
Status lines describe slow commands in the room's language, and `Personality`
adds a persona section.

    from familiar.presence import Aloud, Courtesy, Personality, StatusLines, VoiceMode

    voice_mode = VoiceMode(say=speaker.say, lines=StatusLines(table),
                           line_of=tools.line, names=titles)
    courtesy = Courtesy()

This package exists because these components all shape how the agent presents
itself to the household. It depends only on `familiar.kernel` and
`familiar.toolbox`. Other packages import only the names listed in `__all__`.
"""

from __future__ import annotations

from .aloud import ACCEPTED, HELP, IN_A_VOICE_ROOM, TO_BE_HEARD, USAGE, Aloud, Say, Speak, Speech
from .courtesy import Courtesy
from .fillers import (
    ACTION,
    LONG,
    LONG_WAIT_TOKENS,
    LOOKUP,
    OPEN,
    SHORT,
    SOCIAL,
    THANKS,
    THANKS_AND_MORE,
    Choice,
    Features,
    FillerChoices,
    Phrase,
    PhraseBook,
    RuleSelector,
    Selector,
    courtesy,
    kind_of,
    least_recent,
    thanks_language,
    topic_of,
)
from .personality import Personality
from .speaking import Speaker, TurnVoice, Utterance, keep
from .status_lines import SHOW_AFTER, SHOW_FROM_ROUND, Show, StatusLine, StatusLines
from .voice_mode import (
    FILLER_AFTER,
    HEARD,
    STATUS_AFTER_COMMAND,
    STATUS_AFTER_TURN,
    VoiceMode,
)

__all__ = [
    "ACCEPTED",
    "ACTION",
    "FILLER_AFTER",
    "HEARD",
    "HELP",
    "IN_A_VOICE_ROOM",
    "LONG",
    "LONG_WAIT_TOKENS",
    "LOOKUP",
    "OPEN",
    "SHORT",
    "SHOW_AFTER",
    "SHOW_FROM_ROUND",
    "SOCIAL",
    "STATUS_AFTER_COMMAND",
    "STATUS_AFTER_TURN",
    "THANKS",
    "THANKS_AND_MORE",
    "TO_BE_HEARD",
    "USAGE",
    "Aloud",
    "Choice",
    "Courtesy",
    "Features",
    "FillerChoices",
    "Personality",
    "Phrase",
    "PhraseBook",
    "RuleSelector",
    "Say",
    "Selector",
    "Show",
    "Speak",
    "Speaker",
    "Speech",
    "StatusLine",
    "StatusLines",
    "TurnVoice",
    "Utterance",
    "VoiceMode",
    "courtesy",
    "keep",
    "kind_of",
    "least_recent",
    "thanks_language",
    "topic_of",
]
