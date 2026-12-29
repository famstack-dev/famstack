"""The agent's bot, loaded as famstack's bot runner loads it, for the adapter's tests.

`Bot` loads `bot/agent.py` with the agent's token in the environment, as
compose gives it to the agent's container. It gives the bot a Matrix client that knows Homer's direct chat and
the family room. A test then types or speaks as a family member, and the
bot handles the event as it handles one from Synapse.

    bot = Bot(load_bot(), homeserver, tmp_path, session_dir=session_dir)
    await bot.types("What's on the shopping list?")
    bot.turns()[-1]           # the turn record the agent wrote

`running_bot` builds the bot in the environment that the stack renders for
it. The `bot` fixture and the home (`home`) get it from there.

The rooms' ids and the people in them are the constants below. Moe is in
the family room from another server. Because of this, he is not one of the family.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator, Mapping, Sequence

import pytest

from nio import AsyncClient, Event, MatrixRoom
from .paths import MODEL
from stack.bot.voice import transcribed_source
from .stand_ins import Homeserver
from .test_agent_own_runtime import StackServer

__all__ = ["AGENT", "DIRECT", "FAMILY", "HOMER", "MARGE", "MOE", "Bot"]

AGENT = "@stacky-bot:home.test"
HOMER = "@homer:home.test"
MARGE = "@marge:home.test"
# Someone in the family room from another server: not one of the family.
MOE = "@moe:springfield.test"
DIRECT = "!homer-dm:home.test"
FAMILY = "!family:home.test"
# The people of each room, unless a caller gives the bot other rooms.
ROOMS = {DIRECT: ("homer",), FAMILY: ("homer", "marge")}


class Bot:
    """The agent's account in its rooms: Homer's direct chat and the family room by default."""

    def __init__(self, module, homeserver: Homeserver, tmp_path, *, session_dir=None,
                 sent_at: Iterator[int] | None = None,
                 rooms: Mapping[str, Sequence[str]] = ROOMS, **settings):
        # `settings` override the profile's settings. `sent_at` gives each message its
        # time in milliseconds. Without it, every test's messages have the same fixed times.
        # `rooms` names the people of each room.
        # The login folder, which holds the list file `stack up agent` wrote.
        session_dir = session_dir or tmp_path / "data" / "agent" / "bot"
        self.bot = module.AgentBot(homeserver=homeserver.url, user_id=AGENT, password="test",
                                   session_dir=str(session_dir), **settings)
        # The program sets the display name from `[agent] name`.
        self.bot.display_name = "Stacky"
        # The agent's token, as compose puts it into the container's environment.
        self._env = pytest.MonkeyPatch()
        self._env.setenv("STACK_API_TOKEN", StackServer.TOKEN)
        client = AsyncClient(homeserver.url, AGENT)
        client.access_token, client.user_id = "token", AGENT
        for room_id, people in rooms.items():
            room = MatrixRoom(room_id, AGENT)
            for member in (AGENT, *(f"@{person}:home.test" for person in people)):
                room.add_member(member, member.split(":")[0].lstrip("@"), None)
            client.rooms[room_id] = room
        self.bot._client = client
        self.bot.register_callbacks(client)
        self._ts = sent_at or _fixed_times()

    async def speaks(self, words: str, *, room: str = DIRECT) -> None:
        """A voice message, as the framework hands it on once whisper heard `words`."""
        ts = next(self._ts)
        audio = {"type": "m.room.message", "sender": HOMER, "event_id": f"$voice-{ts}",
                 "origin_server_ts": ts, "room_id": room,
                 "content": {"msgtype": "m.audio", "body": "Voice message",
                             "url": "mxc://home.test/memo",
                             "info": {"mimetype": "audio/ogg", "duration": 2400},
                             "org.matrix.msc3245.voice": {}}}
        await self.bot._dispatch(room, Event.parse_event(transcribed_source(audio, words)))

    async def types(self, text: str, *, room: str = DIRECT, sender: str = HOMER) -> str:
        """A text message by `sender`, answered. Returns its event id."""
        ts = next(self._ts)
        await self.bot._dispatch(room, Event.parse_event({
            "type": "m.room.message", "sender": sender, "event_id": f"$typed-{ts}",
            "origin_server_ts": ts, "room_id": room,
            "content": {"msgtype": "m.text", "body": text}}))
        return f"$typed-{ts}"

    async def finishes(self) -> None:
        """Wait for the turns that moved to the background, because `types` does not."""
        while self.bot.agent.conversations.promoted:
            await asyncio.sleep(0.05)

    def sees_images(self, sees: bool = True) -> None:
        """What the bot's vision probe found for its model, as it keeps it on disk."""
        (self.bot.records / "model-capabilities.json").write_text(
            json.dumps({MODEL: {"vision": sees}}))

    def turns(self) -> list[dict]:
        path = self.bot.records / "turns.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    async def close(self):
        self._env.undo()
        await self.bot._aclose()  # the Matrix client and the HTTP session


def _fixed_times() -> Iterator[int]:
    """The same times in milliseconds for every test, one second apart."""
    ts = 1_760_000_000_000
    while True:
        yield ts
        ts += 1000
