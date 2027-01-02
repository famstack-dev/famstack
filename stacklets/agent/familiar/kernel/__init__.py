"""Shared types, the six ports, plugins, language data and clock helpers.

Every engine package builds on this package. It holds the shared data types
(`Message`, `ThreadRoot`, `Turn`, `TurnResult`, `TurnFailed`, `Change`) and the
seven ports (`Model`, `CommandRunner`, `Lists`, `Speaker`, `ContextSource`,
`Channel`, `FindPeople`). It also holds `Ports`, the `Plugin` interface, language tables and
clock helpers.

    from familiar.kernel import LANGUAGES, Message, Plugin, Ports, Turn

    message = Message(room="!kitchen:simpson", sender="@marge:simpson",
                      text="add milk", audience=("marge", "homer"), named=True)
    LANGUAGES.format("and", "de")   # "und"

This package exists so every higher package can share contracts without
importing one another. It depends only on `familiar.model` for model event and
profile types. Other packages import only the names listed in `__all__`.
"""

from __future__ import annotations

from .clock import DAYS_AHEAD, days_ahead, sent_at, when_sent
from .language import FALLBACK, LANGUAGE_NAMES, LANGUAGES, PHRASES, Languages
from .pace import Pace
from .plugins import Plugin, Plugins
from .ports import Channel, CommandRunner, ContextSource, FindPeople, Lists, Model, Ports, Speaker
from .types import Change, Message, ThreadRoot, Turn, TurnFailed, TurnResult, without_receipt

__all__ = [
    "DAYS_AHEAD",
    "FALLBACK",
    "LANGUAGES",
    "LANGUAGE_NAMES",
    "PHRASES",
    "Change",
    "Channel",
    "CommandRunner",
    "ContextSource",
    "FindPeople",
    "Languages",
    "Lists",
    "Message",
    "Model",
    "Pace",
    "Plugin",
    "Plugins",
    "Ports",
    "Speaker",
    "ThreadRoot",
    "Turn",
    "TurnFailed",
    "TurnResult",
    "days_ahead",
    "sent_at",
    "when_sent",
    "without_receipt",
]
