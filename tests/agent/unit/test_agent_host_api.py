"""The agent reaches famstack's host API with the agent's own token.

The host API answers only a caller that sends its own token
(`stacklets/core/famstack-api.py`, `admit`). The agent's token opens the
plaintext surface. It goes first on the line, as the agent stacklet's
shim sends it (`stacklets/agent/client/stack`, `with_token`):
`token <value> memory list show groceries`.

familiar runs in core's bot runner. The runner's `STACK_API_TOKEN` is
core's, and it opens only the JSON surface. Because of that, the bot
reads the agent's token from the secret store the runner mounts. When
there is no token, the agent writes one line in its log and runs no
command. Without that, every command would fail with the API's refusal.

The API reads who is in the room only from the line's `audience <signed>`
after the token (`lib/stack/agent_audience.py`). That is the room's
people, signed with the agent stacklet's audience key for each command.
famstack's own `signed_audience` checks each signature here, as the API
does.

The host API here is a stand-in on a free local port. Nothing reaches a
real one.
"""

from __future__ import annotations

import logging
import shlex
import socketserver
import threading
import time

import pytest
from .paths import FAMILIAR  # noqa: F401  (first: puts famstack and familiar on sys.path)
from .test_agent_own_runtime import StackServer

from stack.agent_audience import sign, signed_audience

from stacklets.agent.bot.agent_secrets import AgentSecrets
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
                 skills=Skills.discover([]))


async def test_a_command_goes_out_with_the_agents_token_first_on_the_line(host_api):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=TOKEN))
    turn = Turn(person="marge", room="!kitchen:simpson", language="de")

    result = await tools.call("stack", {"command": 'memory list add groceries "toilet paper"'}, turn)

    assert not result.error
    assert host_api.lines == [
        f"token {TOKEN} memory list add groceries 'toilet paper' --as marge\n"]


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
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=TOKEN, sign=_signer()))
    turn = Turn(person="marge", room="!dm-marge:simpson", audience=("marge",), language="en")

    result = await tools.call("stack", {"command": "memory list add groceries 'oat milk'"}, turn)

    assert not result.error
    [line] = host_api.lines
    assert line.startswith(f"token {TOKEN} audience marge:")
    assert _audience_on(line) == ("marge", ["memory", "list", "add", "groceries", "oat milk",
                                            "--as", "marge"])


async def test_a_read_in_a_room_of_two_is_signed_for_both_and_names_no_audience(host_api):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=TOKEN, sign=_signer()))
    turn = Turn(person="marge", room="!kitchen:simpson", audience=("marge", "bart"), language="en")

    await tools.call("stack", {"command": "memory find report card"}, turn)

    [line] = host_api.lines
    assert _audience_on(line) == ("bart,marge", ["memory", "find", "report", "card"])
    assert "--audience" not in line


async def test_each_command_is_signed_when_it_runs(host_api):
    calls: list = []
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=TOKEN,
                            sign=_signer(calls)))
    turn = Turn(person="marge", room="!kitchen:simpson", audience=("marge", "bart"), language="en")

    await tools.call("stack", {"command": "memory list show groceries\nmemory list show market"},
                     turn)

    assert calls == [("marge", "bart"), ("marge", "bart")]
    assert [_audience_on(line)[0] for line in host_api.lines] == ["bart,marge", "bart,marge"]


@pytest.mark.parametrize("audience", [(), ("",)], ids=["no room", "nobody known"])
async def test_outside_a_room_no_one_is_signed(host_api, audience):
    calls: list = []
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=TOKEN,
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
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=TOKEN, sign=lambda p: ""))
    turn = Turn(person="marge", room="!kitchen:simpson", audience=("marge",), language="en")

    with tools_log.at_level(logging.WARNING, logger="agent.tools"):
        for _ in range(2):
            await tools.call("stack", {"command": "memory list show groceries"}, turn)

    assert host_api.lines == [f"token {TOKEN} memory list show groceries\n"] * 2
    warnings = [r.getMessage() for r in tools_log.records if r.name == "agent.tools"]
    assert len(warnings) == 1
    assert "STACK_AUDIENCE_KEY" in warnings[0] and "stack up agent" in warnings[0]


async def test_without_a_token_the_agent_says_so_once_and_sends_nothing(host_api, tools_log):
    tools = _tools(StackAPI(host="127.0.0.1", port=host_api.port, token=None))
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
    api = StackAPI(host="127.0.0.1", port=host_api.port, token=lambda: token[0] if token else None)

    before = await api.run(["memory", "list", "show", "groceries"])
    token.append(TOKEN)  # `stack up agent` makes it
    after = await api.run(["memory", "list", "show", "groceries"])

    assert before == (NO_TOKEN, 126)
    assert after[1] == 0
    assert host_api.lines == [f"token {TOKEN} memory list show groceries\n"]


async def test_the_log_says_it_again_when_the_token_goes_missing_again(host_api, tools_log):
    token = [None]
    api = StackAPI(host="127.0.0.1", port=host_api.port, token=lambda: token[0])

    with tools_log.at_level(logging.WARNING, logger="agent.tools"):
        for value in (None, None, TOKEN, None, None):
            token[0] = value
            await api.run(["memory", "list", "show", "groceries"])

    assert len([r for r in tools_log.records if r.name == "agent.tools"]) == 2


# ── The bot, as the bot runner starts it ──────────────────────────────────

async def test_the_bot_sends_the_agent_stacklets_token_not_cores(bot, host_api, monkeypatch):
    # The bot runner's environment is core's: its STACK_API_TOKEN opens only the JSON surface.
    monkeypatch.setenv("STACK_API_TOKEN", "cores-token")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", host_api.port

    await bot.bot.api.run(["memory", "list", "show", "groceries"])

    assert host_api.lines == [f"token {StackServer.TOKEN} memory list show groceries\n"]


async def test_the_bot_sends_a_token_stack_up_agent_made_after_it_started(bot, host_api):
    bot.secrets.write_text('core__STACK_API_TOKEN = "cores-token"\n')
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", host_api.port
    refused = await bot.bot.api.run(["memory", "list", "show", "groceries"])

    bot.secrets.write_text('core__STACK_API_TOKEN = "cores-token"\n'
                           'agent__STACK_API_TOKEN = "made-later"\n')
    await bot.bot.api.run(["memory", "list", "show", "groceries"])

    assert refused == (NO_TOKEN, 126)
    assert host_api.lines == ["token made-later memory list show groceries\n"]


async def test_the_bot_signs_with_the_agent_stacklets_audience_key(bot, host_api):
    # `stack up agent` writes the key into the secret store, which the bot reads for each command.
    bot.secrets.write_text(f'agent__STACK_API_TOKEN = "{TOKEN}"\n')
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", host_api.port
    await bot.bot.api.run(["memory", "list", "show", "groceries"], audience=("marge",))

    bot.secrets.write_text(f'agent__STACK_API_TOKEN = "{TOKEN}"\n'
                           f'agent__STACK_AUDIENCE_KEY = "{KEY}"\n')
    await bot.bot.api.run(["memory", "list", "show", "groceries"], audience=("marge",))

    unsigned, signed = host_api.lines
    assert unsigned == f"token {TOKEN} memory list show groceries\n"
    assert _audience_on(signed) == ("marge", ["memory", "list", "show", "groceries"])


def test_the_bot_has_no_token_before_the_agent_stacklet_was_set_up(tmp_path, monkeypatch):
    monkeypatch.setenv("STACK_API_TOKEN", "cores-token")
    secrets = tmp_path / "secrets.toml"
    secrets.write_text('core__STACK_API_TOKEN = "cores-token"\n')
    assert AgentSecrets(secrets).token() is None
    assert AgentSecrets(tmp_path / "missing.toml").token() is None
    assert AgentSecrets(secrets).signed_audience(["marge"]) == ""
