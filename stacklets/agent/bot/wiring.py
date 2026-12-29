"""Adapter wiring: assemble the familiar `Agent` and its famstack collaborators.

`build_runtime` builds the model clients, ports, settings and `Agent` for an
`AgentBot` instance. Keeping wiring here separates dependency assembly from
Matrix event handling in `bot/agent.py`.

    runtime = build_runtime(bot, config=config, plugin_names=names, paths=paths,
                            turn_seconds=480, default_name="Stacky")
    await runtime.agent.start()

Each part is made by its own module:

| Part | Module |
|---|---|
| the model and the photo reader | `bot.model_clients` |
| the engine's settings | `bot.bot_settings` |
| the engine's ports | `bot.engine_ports` |
| the typing indicator and the status notice | `bot.room_plugins` |
| the `voice` command | `bot.voice_messages` |

This module exists because wiring ten ports and collaborators has a
different reason to change than translating Matrix room events.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..familiar import Agent, CommandRunner, Settings, build_agent
from .bot_settings import settings_for
from .command_list import OfferedCommands
from .engine_ports import ports_for
from .layout import BotPaths
from .model_clients import ModelClients
from .room_plugins import own_plugins
from .voice_messages import VoiceMessages

__all__ = ["BotRuntime", "build_runtime"]


@dataclass(frozen=True)
class BotRuntime:
    """The collaborators `build_runtime` constructs for an `AgentBot`.

    `api` is the host API the engine runs its commands through (`StackAPI`).

        runtime = build_runtime(bot, config=config, plugin_names=names, paths=paths,
                                turn_seconds=480, default_name="Stacky")
        runtime.agent   # the wired familiar.Agent
    """

    models: ModelClients
    api: CommandRunner
    voice_messages: VoiceMessages
    settings: Settings
    agent: Agent


def build_runtime(bot, *, config: dict, plugin_names: list[str], paths: BotPaths,
                  turn_seconds: float, default_name: str) -> BotRuntime:
    """Create the model clients, ports, plugins and `Agent` for `bot`.

    `config["typed_tools"]` are the engine's extra typed tools (`build_agent`).

        runtime = build_runtime(bot, config=config, plugin_names=["aloud"], paths=paths,
                                turn_seconds=480, default_name="Stacky")
    """
    models = ModelClients.from_env(paths.records)
    offered = OfferedCommands.read(paths.session_dir / "allowed-commands.json")
    settings = settings_for(config, plugin_names, offered, paths=paths,
                            name=bot.display_name or default_name, turn_seconds=turn_seconds)
    ports = ports_for(bot, models.model, paths, speaks=offered.speech)
    voice_messages = VoiceMessages(bot, has_aloud=settings.has_aloud(ports))
    agent = build_agent(settings, ports, plugins=own_plugins(bot, plugin_names, paths),
                        local_commands={"voice": voice_messages.command},
                        typed_tools=config.get("typed_tools", ()))
    return BotRuntime(models=models, api=ports.commands, voice_messages=voice_messages,
                      settings=settings, agent=agent)
