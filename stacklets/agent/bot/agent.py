"""The family agent on its own runtime, as a MicroBot.

The Matrix framework reads the room timeline from a durable cursor. Messages
sent while the agent was down still get answered, and messages in one room
run in order. The `familiar` engine owns each room's conversation, the tool
loop and the `stack` CLI.

A turn is (room, person). A direct chat needs no name. In a room with more
people, the agent answers when it is addressed. A voice message reaches the
agent as its transcript and is answered in text with what was heard quoted
above the answer. In a voice room (`!config voice on`), every family message
is for the agent and every answer is spoken on the Mac.

    bot = AgentBot(homeserver=url, user_id="@stacky-bot:simpson", password=secret,
                   session_dir="/data/agent/bot")
    await bot.start()

The agent container's program (`bot.main`) builds it from the environment.
This module starts the agent and delegates the events, the ports and the
plugins to focused collaborators:

| Collaborator | Module | What it does |
|---|---|---|
| `MatrixEvents` | `bot.matrix_events` | translates Matrix events into `familiar.Message` and `Feedback` |
| `MatrixChannel` | `bot.matrix_channel` | posts answers, tracks sent events, resolves photos and thread roots |
| `MemoryContext` | `bot.memory_context` | reads shared facts, briefs, list titles and room topics from the cards API |
| `MacSpeaker` | `bot.mac_speaker` | speaks on the Mac speaker |
| `VoiceMessages` | `bot.voice_messages` | posts Matrix voice messages, synthesized by `bot.speech_server` |
| `TypingPlugin`, `StatusLineNotice` | `bot.room_plugins` | updates Matrix typing indicators and editable status notices |
| `build_runtime` | `bot.wiring` | constructs the OpenAI clients, ports, settings and `Agent` |
| `BotPaths` | `bot.layout` | where the profile and the records are |
| `log_to_loguru` | `bot.log_bridge` | puts the engine's log lines into the container's log |
| `OfferedCommands` | `bot.command_list` | reads the offered commands from the list `stack up agent` writes |
| `voice_message_fields` | `bot.voice_message` | reads Ogg Opus duration and Matrix voice message fields |
| `read` | `bot.read_feedback` | parses Matrix reaction, edit, redaction and reply events into `Feedback` |
"""

from __future__ import annotations

import asyncio
from typing import ClassVar

from stack.bot import MicroBot
from typing_extensions import override

from .layout import PROFILE, paths_for, profile_settings
from .log_bridge import log_to_loguru
from .matrix_channel import MatrixChannel, record_sent
from .matrix_events import MatrixEvents, slugs
from .wiring import build_runtime

__all__ = ["PROFILE", "AgentBot"]

# How often quiet conversations are compacted and warmed (`Agent.tidy`).
TIDY_SECONDS = 60
# Margin left below the handler timeout so delivery and recording finish.
DELIVERY_SECONDS = 120


class AgentBot(MicroBot):
    """Stacky's Matrix account: hands every message for the agent to `familiar.Agent`.

    `bot.main` starts it with the account login. Settings passed as keyword
    arguments override the profile's `settings.toml`. Each room sets its
    own `voice` mode with `!config`. `typed_tools` holds `TypedTool`s
    that add to the engine's own or replace them. Only code can give them, as
    the benchmark's design mode does.

        bot = AgentBot(homeserver="http://stack-matrix:8008", user_id="@stacky-bot:simpson",
                       password=secret, session_dir="/data/agent/bot", plugins=["aloud"])
        bot.agent        # the wired familiar.Agent
    """

    name = "agent-bot"
    HANDLER_TIMEOUT_SECONDS = 600
    CONFIG_OPTIONS: ClassVar[dict[str, dict]] = {
        "voice": {
            "default": "off",
            "describe": {
                "off": "answer when addressed, speak only when asked",
                "on": "a voice room: every message is for the agent, every answer is "
                      "spoken in the house",
            },
        },
    }

    def __init__(self, *args, **config):
        if user_id := config.get("user_id"):
            self.name = user_id.split(":")[0].removeprefix("@")
        log_to_loguru()
        config = {**profile_settings(), **config}
        super().__init__(*args, **config)
        # The records are inside the agent's data folder, because a snapshot
        # must hold them and `stack destroy agent` must remove them.
        self.records = self._session_dir.parent / PROFILE
        self.records.mkdir(parents=True, exist_ok=True)
        self.channel = MatrixChannel(self)
        self.events = MatrixEvents(self)
        paths = paths_for(self.records, session_dir=self._session_dir)
        runtime = build_runtime(
            self, config=config, plugin_names=_plugin_names(config), paths=paths,
            turn_seconds=self.HANDLER_TIMEOUT_SECONDS - DELIVERY_SECONDS,
            default_name=PROFILE.capitalize(),
        )
        self.model = runtime.models.model
        self._vision = runtime.models.vision
        self.api = runtime.api
        self.voice_messages = runtime.voice_messages
        self.settings = runtime.settings
        self.agent = runtime.agent

    async def start(self) -> None:
        """Calibrate and warm recent rooms in the background while Matrix starts.

        The background task ends when the bot returns: when the login
        fails, or when `stop()` ends the sync loop. An error in the start
        ends the container's program, and the task with it.
        """
        self._calibration = asyncio.create_task(self._prepare())
        await super().start()
        self._calibration.cancel()

    @override
    async def _sync_until_stopped(self, device) -> None:
        """Tell the rooms whose answer the last stop cut, then take messages.

        The framework calls it once the bot is logged in and knows its rooms.
        """
        await self.agent.tell_cut_answers()
        await super()._sync_until_stopped(device)

    @override
    async def _aclose(self) -> None:
        """End the background turns while they can still reach Matrix, then close the client."""
        await self.agent.stop()
        await super()._aclose()

    async def on_room_joined(self, room_id: str) -> None:
        """Greet a newly joined room once (`Agent.greet`)."""
        room = self.client.rooms.get(room_id)
        people = [m for m in self._room_context(room).members if not self.is_bot_user(m)] \
            if room else []
        await self.agent.greet(room_id, room_name=getattr(room, "display_name", "") or "",
                               audience=slugs(people))

    @override
    def register_callbacks(self, client) -> None:
        self.events.register()

    async def _prepare(self) -> None:
        """Start the agent, then tidy quiet conversations every minute."""
        await self.agent.start()
        while True:
            await asyncio.sleep(TIDY_SECONDS)
            await self.agent.tidy()

    async def _room_send(self, room_id: str, content: dict,
                         message_type: str = "m.room.message"):
        """Send a Matrix event and record message event ids for the active turn.

        Returns the homeserver's answer, as the framework's method does. A
        refusal is an error response and is not raised.
        """
        resp = await self.client.room_send(room_id=room_id, message_type=message_type,
                                           content=content)
        if message_type == "m.room.message":
            record_sent(getattr(resp, "event_id", None))
        return resp


# ── Helpers ───────────────────────────────────────────────────────────────


def _plugin_names(config: dict) -> list[str]:
    """Read the enabled plugin names from the `plugins` setting."""
    return list(config.get("plugins") or [])
