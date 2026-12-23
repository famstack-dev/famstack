"""The agent's bot, loaded as famstack's bot runner loads it, for the adapter's tests.

`Bot` loads `bot/agent.py` with a secret store that holds the agent's
token. It gives the bot a Matrix client that knows Homer's direct chat and
the family room. A test then types or speaks as a family member, and the
bot handles the event as it handles one from Synapse.

    bot = Bot(load_bot(), homeserver, tmp_path, session_dir=session_dir)
    await bot.types("What's on the shopping list?")
    bot.turns()[-1]           # the turn record the agent wrote

The rooms' ids and the people in them are the constants below. Moe is in
the family room from another server. Because of this, he is not one of the family.
"""

from __future__ import annotations

import itertools
import json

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


class Bot:
    """The agent's account in Homer's direct chat and the family room."""

    def __init__(self, module, homeserver: Homeserver, tmp_path, *, session_dir=None,
                 **settings):
        # The instance's secret store, as the runner mounts it, with the agent's token.
        self.secrets = tmp_path / "setup-state" / "secrets.toml"
        self.secrets.parent.mkdir(parents=True, exist_ok=True)
        self.secrets.write_text(f'core__STACK_API_TOKEN = "cores-token"\n'
                                f'agent__STACK_API_TOKEN = "{StackServer.TOKEN}"\n')
        module.SECRETS = self.secrets
        # `settings` as the runner passes the declaring bot.toml's [settings].
        # The login folder, which holds the list file `stack up agent` wrote.
        session_dir = session_dir or tmp_path / "data" / "agent" / "bot"
        self.bot = module.AgentBot(homeserver=homeserver.url, user_id=AGENT, password="test",
                                   session_dir=str(session_dir), **settings)
        self.bot.display_name = "Stacky"  # bot.toml's name, as the runner sets it
        client = AsyncClient(homeserver.url, AGENT)
        client.access_token, client.user_id = "token", AGENT
        for room_id, people in ((DIRECT, (HOMER,)), (FAMILY, (HOMER, MARGE))):
            room = MatrixRoom(room_id, AGENT)
            for member in (AGENT, *people):
                room.add_member(member, member.split(":")[0].lstrip("@"), None)
            client.rooms[room_id] = room
        self.bot._client = client
        self.bot.register_callbacks(client)
        self._ts = itertools.count(1_760_000_000_000, 1000)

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

    async def types(self, text: str, *, room: str = DIRECT, sender: str = HOMER) -> None:
        ts = next(self._ts)
        await self.bot._dispatch(room, Event.parse_event({
            "type": "m.room.message", "sender": sender, "event_id": f"$typed-{ts}",
            "origin_server_ts": ts, "room_id": room,
            "content": {"msgtype": "m.text", "body": text}}))

    def sees_images(self, sees: bool = True) -> None:
        """What the bot's vision probe found for its model, as it keeps it on disk."""
        (self.bot.records / "model-capabilities.json").write_text(
            json.dumps({MODEL: {"vision": sees}}))

    def turns(self) -> list[dict]:
        path = self.bot.records / "turns.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    async def close(self):
        await self.bot._aclose()  # the Matrix client and the HTTP session
