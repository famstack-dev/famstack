"""The agent reaches famstack's host API with the agent's own token.

The host API answers only a caller that sends its own token
(`admit` in `stacklets/core/host_callers.py`). The agent's token opens the
plaintext surface. It goes first on the line, as the agent's client
sends it (`stacklets/agent/bot/stack_api.py`):
`token <value> memory list show groceries`.

familiar runs in the agent stacklet's own container. Compose gives it the
agent's token and audience key in its environment, and the bot reads
them there. When there is no token, the agent writes one line in its log
and runs no command. Without that, every command would fail with the
API's refusal.

The API reads who is in the room only from the line's `audience <signed>`
after the token (`lib/stack/agent_audience.py`). That is the room's
people, signed with the agent stacklet's audience key for each command.
famstack's own `signed_audience` checks each signature here, as the API
does.

The host API here is a stand-in on a free local port. Nothing reaches a
real one.
"""

from __future__ import annotations

import asyncio
import logging
import shlex
import socket
import socketserver
import struct
import threading
import time

import pytest
from .paths import FAMILIAR  # noqa: F401  (first: puts famstack and familiar on sys.path)
from .test_agent_own_runtime import TABLE, StackServer

from stack.agent_audience import sign, signed_audience

from stacklets.agent.bot.stack_api import NO_TOKEN, StackAPI
from stacklets.agent.familiar.kernel import Turn
from stacklets.agent.familiar.toolbox import Tools
from stacklets.agent.familiar.toolbox.skills import Skills

TOKEN = "agent-token-for-the-test"
KEY = "audience-key-for-the-test"


class HostAPI:
    """The plaintext surface as a stand-in: keeps each raw line it reads."""

    def __init__(self):
        self.lines: list[str] = []
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                outer.lines.append(self.rfile.readline().decode())
                self.wfile.write(b"Groceries: 2 open\n- [ ] Coffee\n- [ ] Milk\n")

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def host_api():
    server = HostAPI()
    yield server
    server.close()


def _tools(api: StackAPI) -> Tools:
    return Tools(api, commands=[("stack memory list show|add <list> <items>", "the lists")],
                 skills=Skills.discover([]), table=TABLE)


async def test_a_command_goes_out_with_the_agents_token_first_on_the_line(host_api):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN))
    turn = Turn(person="marge", room="!kitchen:simpson", language="de")

    result = await tools.call("stack", {"command": 'memory list add groceries "toilet paper"'}, turn)

    assert not result.error
    assert host_api.lines == [
        f"token {TOKEN} memory list add groceries 'toilet paper' --as marge\n"]



async def test_the_client_names_who_asked_with_the_commands_own_option(host_api):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN))
    turn = Turn(person="marge", room="!kitchen:simpson", language="en")

    await tools.call("stack", {"command": 'memory capture "Bart does not like peanuts"\n'
                                          "memory find peanuts"}, turn)

    assert host_api.lines == [
        f"token {TOKEN} memory capture 'Bart does not like peanuts' --by marge\n",
        f"token {TOKEN} memory find peanuts\n"]

# ── The room's people, signed for each command ───────────────────────────

def _signer(calls: list | None = None):
    """The bot's signer: famstack's `sign` with the agent's audience key."""
    def signed(people):
        if calls is not None:
            calls.append(tuple(people))
        return sign(people, KEY, now=time.time())
    return signed


def _audience_on(line: str) -> tuple[str, list[str]]:
    """(the audience the API reads from `line`'s signature, the command's words)."""
    words = shlex.split(line)
    assert words[:2] == ["token", TOKEN]
    if words[2:3] != ["audience"]:
        return "", words[2:]
    return signed_audience(words[3], KEY, now=time.time()), words[4:]


async def test_a_list_command_goes_out_with_the_rooms_people_signed(host_api):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN, sign=_signer()))
    turn = Turn(person="marge", room="!dm-marge:simpson", audience=("marge",), language="en")

    result = await tools.call("stack", {"command": "memory list add groceries 'oat milk'"}, turn)

    assert not result.error
    [line] = host_api.lines
    assert line.startswith(f"token {TOKEN} audience marge:")
    assert _audience_on(line) == ("marge", ["memory", "list", "add", "groceries", "oat milk",
                                            "--as", "marge"])


async def test_a_read_in_a_room_of_two_is_signed_for_both_and_names_no_audience(host_api):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN, sign=_signer()))
    turn = Turn(person="marge", room="!kitchen:simpson", audience=("marge", "bart"), language="en")

    await tools.call("stack", {"command": "memory find report card"}, turn)

    [line] = host_api.lines
    assert _audience_on(line) == ("bart,marge", ["memory", "find", "report", "card"])
    assert "--audience" not in line


async def test_each_command_is_signed_when_it_runs(host_api):
    calls: list = []
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN,
                            sign=_signer(calls)))
    turn = Turn(person="marge", room="!kitchen:simpson", audience=("marge", "bart"), language="en")

    await tools.call("stack", {"command": "memory list show groceries\nmemory list show market"},
                     turn)

    assert calls == [("marge", "bart"), ("marge", "bart")]
    assert [_audience_on(line)[0] for line in host_api.lines] == ["bart,marge", "bart,marge"]


@pytest.mark.parametrize("audience", [(), ("",)], ids=["no room", "nobody known"])
async def test_outside_a_room_no_one_is_signed(host_api, audience):
    calls: list = []
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN,
                            sign=_signer(calls)))
    turn = Turn(person="", room="", audience=audience, language="en")

    await tools.call("stack", {"command": "memory list show groceries"}, turn)

    assert calls == []
    assert host_api.lines == [f"token {TOKEN} memory list show groceries\n"]


@pytest.fixture
def tools_log(caplog):
    """The `agent.tools` log, also after a loaded bot stopped `agent` from
    passing its records on to the root logger (`bot/agent.py`)."""
    log = logging.getLogger("agent.tools")
    propagate = log.propagate
    log.addHandler(caplog.handler)
    log.propagate = False  # each record once, not again through the root
    yield caplog
    log.removeHandler(caplog.handler)
    log.propagate = propagate


async def test_without_an_audience_key_the_agent_says_so_once_and_signs_no_one(host_api, tools_log):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=TOKEN, sign=lambda p: ""))
    turn = Turn(person="marge", room="!kitchen:simpson", audience=("marge",), language="en")

    with tools_log.at_level(logging.WARNING, logger="agent.tools"):
        for _ in range(2):
            await tools.call("stack", {"command": "memory list show groceries"}, turn)

    assert host_api.lines == [f"token {TOKEN} memory list show groceries\n"] * 2
    warnings = [r.getMessage() for r in tools_log.records if r.name == "agent.tools"]
    assert len(warnings) == 1
    assert "STACK_AUDIENCE_KEY" in warnings[0] and "stack up agent" in warnings[0]


async def test_without_a_token_the_agent_says_so_once_and_sends_nothing(host_api, tools_log):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=None))
    turn = Turn(person="homer", room="!kitchen:simpson", language="en")

    with tools_log.at_level(logging.WARNING, logger="agent.tools"):
        first = await tools.call("stack", {"command": "memory list show groceries"}, turn)
        second = await tools.call("stack", {"command": "memory list show groceries"}, turn)

    assert host_api.lines == []
    assert first.error and second.error
    assert first.text.startswith("Error: ") and "stack up agent" in first.text
    assert first.text.count(".") <= 1  # one plain sentence
    warnings = [r for r in tools_log.records if r.name == "agent.tools"]
    assert len(warnings) == 1
    assert "STACK_API_TOKEN" in warnings[0].getMessage()
    assert "stack up agent" in warnings[0].getMessage()


async def test_a_token_made_after_start_is_sent_from_the_next_command(host_api):
    token: list[str] = []
    api = StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=lambda: token[0] if token else None)

    before = await api.run(["memory", "list", "show", "groceries"])
    token.append(TOKEN)  # `stack up agent` makes it
    after = await api.run(["memory", "list", "show", "groceries"])

    assert before == (NO_TOKEN, 126)
    assert after[1] == 0
    assert host_api.lines == [f"token {TOKEN} memory list show groceries\n"]


async def test_the_log_says_it_again_when_the_token_goes_missing_again(host_api, tools_log):
    token = [None]
    api = StackAPI(host="127.0.0.1", port=host_api.port, table=TABLE, token=lambda: token[0])

    with tools_log.at_level(logging.WARNING, logger="agent.tools"):
        for value in (None, None, TOKEN, None, None):
            token[0] = value
            await api.run(["memory", "list", "show", "groceries"])

    assert len([r for r in tools_log.records if r.name == "agent.tools"]) == 2


# ── The bot, as its container starts it ───────────────────────────────────

async def test_the_bot_sends_the_token_its_container_gets(bot, host_api):
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", host_api.port

    await bot.bot.api.run(["memory", "list", "show", "groceries"])

    assert host_api.lines == [f"token {StackServer.TOKEN} memory list show groceries\n"]


async def test_the_bot_signs_with_the_audience_key_its_container_gets(bot, host_api,
                                                                    monkeypatch):
    monkeypatch.setenv("STACK_API_TOKEN", TOKEN)
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", host_api.port
    await bot.bot.api.run(["memory", "list", "show", "groceries"], audience=("marge",))

    monkeypatch.setenv("STACK_AUDIENCE_KEY", KEY)
    await bot.bot.api.run(["memory", "list", "show", "groceries"], audience=("marge",))

    unsigned, signed = host_api.lines
    assert unsigned == f"token {TOKEN} memory list show groceries\n"
    assert _audience_on(signed) == ("marge", ["memory", "list", "show", "groceries"])


async def test_the_bot_runs_no_command_without_a_token(bot, host_api, monkeypatch):
    """Given a container started before `stack up agent` made the token,
    then no command goes out. The next `stack up agent` recreates the
    container with the token in its environment."""
    monkeypatch.delenv("STACK_API_TOKEN")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", host_api.port

    refused = await bot.bot.api.run(["memory", "list", "show", "groceries"])

    assert refused == (NO_TOKEN, 126)
    assert host_api.lines == []


# What the proxy in front of the host API passes before it resets the
# connection, when the client closed its sending side first. The test Mac's
# Docker (OrbStack, `host.docker.internal`) did so after 14,480 bytes.
PROXY_CUT = 14_480


class ProxyLikeHostAPI:
    """A stand-in that answers a long reply in full only to a client that
    keeps its sending side open, as the Mac's container proxy does."""

    def __init__(self, reply: bytes):
        self.half_closed: list[bool] = []
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.rfile.readline()
                sock = self.connection
                sock.settimeout(0.2)
                try:
                    closed = sock.recv(1, socket.MSG_PEEK) == b""
                except (TimeoutError, socket.timeout):
                    closed = False
                outer.half_closed.append(closed)
                if closed:
                    sock.sendall(reply[:PROXY_CUT])
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                else:
                    sock.sendall(reply)

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


async def test_a_reply_longer_than_the_proxy_passes_arrives_whole():
    entries = "".join(f"- 2026-12-{day:02d} homer changed the groceries list, entry {n}\n"
                      for n in range(400) for day in [1 + n % 28])
    reply = entries.encode()
    assert len(reply) > PROXY_CUT
    server = ProxyLikeHostAPI(reply)
    try:
        api = StackAPI(host="127.0.0.1", port=server.port, table=TABLE, token=TOKEN)
        text, code = await asyncio.to_thread(api._run, ["memory", "history", "--limit", "400"], TOKEN, "")
    finally:
        server.close()

    assert server.half_closed == [False]
    assert code == 0
    assert text == entries
