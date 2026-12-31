"""How a turn is answered: the turns that read each message, and the answerers that answer it.

`Turns` makes a `Turn` from a message: its context, its language, its
date (`familiar.loop.turns`). The answerers then answer it, the first one
that takes it wins (`familiar.answering.answerers`). Both share the
courtesy, which answers a thank-you in a voice room. The turn puts it
first in a longer answer. The courtesy answerer answers a bare thank-you
on its own.

    turns = turns_for(settings, ports)
    answerers = answerers_for(settings, ports, offer, plugins, turns)

| Answerer | When it is there |
|---|---|
| courtesy | always, for voice rooms, which need no setting |
| direct commands | `Settings.direct_commands`: a "!" message runs its command |
| the model turn | always, last |
"""

from __future__ import annotations

from ..answering import (
    Answerers,
    CourtesyAnswerer,
    DirectCommands,
    DirectCommandsAnswerer,
    ModelTurn,
    help_for,
    tools_runner,
)
from ..household import LIST_HELP, LIST_USAGE, REMIND_HELP, REMIND_USAGE, reminders_asked
from ..kernel import Plugins, Ports
from ..loop import Turns
from ..presence import Courtesy
from ..toolbox import Reporter
from .capabilities import Capabilities
from .settings import Settings

__all__ = ["answerers_for", "turns_for"]


def turns_for(settings: Settings, ports: Ports) -> Turns:
    """The turns, with the settings' timezone and language.

    They also get a courtesy for voice rooms, and the reminders for a message about one.

        turns_for(Settings(..., timezone="Europe/Berlin", language="de"), ports).courtesy
        # a Courtesy: voice rooms need no setting
    """
    return Turns(ports.context, timezone=settings.timezone, language=settings.language,
                 detect_language=ports.detect_language, courtesy=Courtesy(),
                 reminders=reminders_asked(ports.commands))


def answerers_for(settings: Settings, ports: Ports, offer: Capabilities, plugins: Plugins,
                  turns: Turns) -> Answerers:
    """The answerers the settings switch on, the model turn last.

    `turns` comes from `turns_for`: the courtesy answerer shares its
    courtesy. The help
    of the direct commands lists the offer's commands, the item commands of
    `memory list` and `remind`.

        answerers_for(Settings(..., direct_commands=False), ports, offer, plugins, turns)
        # Answerers([CourtesyAnswerer, ModelTurn])
    """
    courtesy = turns.courtesy
    assert courtesy is not None, "turns_for gives the turns a courtesy"
    tools = offer.tools
    help_text = help_for(tools, also=[(LIST_USAGE, LIST_HELP), (REMIND_USAGE, REMIND_HELP)])
    direct = DirectCommands(tools_runner(tools), help_text=help_text) \
        if settings.direct_commands else None
    return Answerers([
        CourtesyAnswerer(courtesy, plugins),
        *([DirectCommandsAnswerer(direct)] if direct else []),
        ModelTurn(ports.model, tools, plugins=plugins, reporter=Reporter(offer.table),
                  timeout=settings.model_timeout_seconds, turn_seconds=settings.turn_seconds)])
