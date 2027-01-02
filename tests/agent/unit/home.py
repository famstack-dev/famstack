"""A family's home on localhost, with Stacky in it: seed it, say something, see what changed.

    files = {"family/people/homer.md": person_page("homer"),
             "family/lists/groceries.md": list_page("groceries", "Groceries", "Milch", "Brot")}
    async with running_home(tmp_path, files, model_url="http://127.0.0.1:8000/v1") as home:
        before, after, record = await home.turn("homer", DIRECT, "Milch gekauft")
        after["lists"]["groceries"]["Milch"]["ticked"]     # True
        record["answer"]                                   # what Homer read

The bot is loaded as the bot runner loads it. It reads the cards from the
curator of memory's test instance, and ticks list items there. Its commands go through the host API's
own checks and run on that memory. Only the homeserver, the chats of other
people (`home_commands`) and the speech server are stand-ins. The model server is the caller's. `person_page` and
`list_page` are in `home_seed`.

The surface tests and the benchmark (`bench/run`) share this home. A change
that breaks the home therefore fails a test, not only a benchmark run. It is
a context manager and not a fixture, because the benchmark runs without pytest.
"""

import contextlib
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from pytest_httpserver import HTTPServer

from tests.memory.unit.instance import AGENT_TOKEN, RunningMemory, running_memory

from .home_commands import commands_on
from .home_state import Design, TurnSeen, record_of, state_of
from .running_bot import FAMILY, Bot, running_bot, time_of_now
from .stand_ins import Homeserver, SpeechServer

__all__ = ["FAMILY", "Home", "direct_room", "running_home"]


# ── The home ──────────────────────────────────────────────────────────────

def direct_room(person: str) -> str:
    """The id of the direct chat that `person` has with Stacky."""
    return f"!{person}-dm:home.test"


class Home:
    """Stacky, the family's memory and the chat, as `running_home` connects them.

    For example:

        home.bot.types("Milch gekauft")    # a message, without a look at the state
        home.memory.new_commits()          # what the memory holds
        home.homeserver.sent               # what Stacky posted
        home.sent                          # its messages to other people: [["marge", "Von Homer: ..."]]
        home.said                          # what the house heard: ["--language de Milch und Brot."]
    """

    def __init__(self, bot: Bot, memory: RunningMemory, homeserver: Homeserver,
                 sent: list[list[str]], said: list[str], design: Design | None = None):
        self.bot, self.memory, self.homeserver = bot, memory, homeserver
        self.sent, self.said = sent, said
        self._design = design

    async def start(self) -> None:
        """Start the agent as its container does: the family's names go into the shared prompt.

        This sends the model server a few requests. A test that scripts the
        model's replies leaves it out.
        """
        await self.bot.bot.agent.start()

    async def turn(self, person: str, room: str, text: str) -> TurnSeen:
        """`person` writes `text` in `room`, and Stacky answers.

        The record also has the `answer` and the model's `tool_calls`. It is
        empty when the agent kept none for the message. A slow turn moves to
        the background, and the bot is then free before the answer is there.
        This waits for the answer, because the change can still be missing.
        """
        before = state_of(self.memory, self.sent, self._design)
        event = await self.bot.types(text, room=room, sender=f"@{person}:home.test")
        await self.bot.finishes()
        return TurnSeen(before, state_of(self.memory, self.sent, self._design),
                        record_of(event, self.bot, self.homeserver))


@contextlib.asynccontextmanager
async def running_home(root: Path, files: dict[str, str], *, model_url: str,
                       model_key: str = "", design: Design | None = None,
                       agent_token: str = AGENT_TOKEN) -> AsyncIterator[Home]:
    """The home whose memory holds `files` (path to text), under the empty folder `root`.

    Everyone with a card in `family/people/` lives in it. Each of them has a
    direct chat with Stacky (`direct_room`), and all are in the family room.
    Stacky asks the model server at `model_url`, an address that ends in
    `/v1`. The messages carry the household's time (`stack.clock`), because the prompt says which
    day it is. The household's zone is UTC, as in memory's test instance.

    `agent_token` is the token the agent sends to the memory.

    With a `design`, Stacky also gets its typed tools. The lists it holds are
    then read from the design. The memory holds them too, because the prompt
    names the family's lists.
    """
    people = [Path(path).stem for path in files if path.startswith("family/people/")]
    rooms = {direct_room(person): [person] for person in people} | {FAMILY: people}
    with (running_memory(root / "home", files) as memory,
          HTTPServer(host="127.0.0.1") as httpserver,
          pytest.MonkeyPatch.context() as env):
        homeserver = Homeserver(httpserver)
        env.setenv("MEMORY_AGENT_TOKEN", agent_token)
        async with running_bot(root, env, homeserver, SpeechServer(httpserver),
                               model_url=model_url, model_key=model_key,
                               memory_url=memory.curator, sent_at=time_of_now(), rooms=rooms,
                               typed_tools=design.typed_tools if design else ()) as bot:
            said: list[str] = []
            with commands_on(memory, bot, people, said) as sent:
                yield Home(bot, memory, homeserver, sent, said, design)
