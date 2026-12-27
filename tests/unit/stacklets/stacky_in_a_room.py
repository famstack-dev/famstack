"""stacky_in_a_room: the commands Stacky runs in one room, for tests.

    stacky.in_room(Room("!homer-chat:simpson", ("homer",), "homer"))
    stacky.runs("memory find gift")          # what the model reads back
    stacky.exit_code("docs show 7")          # 126 when the API refuses it

Each line goes out through the agent's own client (`bot/stack_api.py`),
which signs the room's people. The host API's own checks decide it and it
runs on memory's test instance (`host_api_on_a_memory`). The fixtures `api` and `stacky`
(tests/unit/stacklets/conftest.py) build it. A test module gives the
`memory` fixture its own seed.

The tests of what Stacky may read in a room share it with the tests of the
dates a person keeps for themselves.
"""

from __future__ import annotations

import asyncio
import contextlib
import shlex
import socket
import time
from collections.abc import Iterator
from dataclasses import dataclass

from stack.agent_audience import sign
from stacklets.agent.bot.stack_api import StackAPI
from tests.loopback import serving
from tests.unit.stacklets.host_api_on_a_memory import RUNTIME_KEY, TOKEN, host_api

__all__ = ["Room", "Stacky", "stacky_serving"]


@dataclass(frozen=True)
class Room:
    """A room Stacky answers in: its key, who is in it, and who is asking."""

    key: str
    people: tuple[str, ...]
    asker: str
    label: str = ""


class Stacky:
    """Stacky in one room, running commands as its runtime does.

        stacky = Stacky(port, allow)
        stacky.in_room(BARTS_CHAT).runs("memory find gift")
    """

    def __init__(self, port: int, allow: list[list[str]]):
        self.port = port
        # The API's allowlist, which a test extends as the admin would.
        self.allow = allow
        self.people: tuple[str, ...] = ()
        self._client = StackAPI(
            host="127.0.0.1", port=port, token=TOKEN,
            sign=lambda people: sign(people, RUNTIME_KEY, now=time.time()))

    def in_room(self, room: Room | None) -> Stacky:
        """The next commands run in `room`. None is a command outside any turn."""
        self.people = room.people if room else ()
        return self

    def runs(self, line: str) -> str:
        """What the model reads back for `stack <line>`."""
        return self._run(line)[0]

    def exit_code(self, line: str) -> int:
        """The exit status of `stack <line>`."""
        return self._run(line)[1]

    def _run(self, line: str) -> tuple[str, int]:
        return asyncio.run(self._client.run(shlex.split(line), audience=self.people))

    def writes_line(self, line: str) -> str:
        """What the API answers to `line` after the agent's token.

        The line goes to the port as it is. It may name any audience or
        confirmation.
        """
        with socket.create_connection(("127.0.0.1", self.port), timeout=60) as conn:
            conn.sendall(f"token {TOKEN} {line}\n".encode())
            conn.shutdown(socket.SHUT_WR)
            return b"".join(iter(lambda: conn.recv(4096), b"")).decode()


@contextlib.contextmanager
def stacky_serving(memory, api) -> Iterator[Stacky]:
    """Stacky, whose client talks to `host_api` on a free local port."""
    allow = [list(row.words) for row in api.commands_for_agent(memory.stack)]
    with serving(host_api(memory, api, allow)) as port:
        yield Stacky(port, allow)
