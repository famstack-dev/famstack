"""A bot that starts a stacklet does not learn the admin's password.

`stack up` and `stack restart` of a stacklet with a `login_field` end with
the admin's login and stored password. That text is for the terminal. The
host API leaves it out of what it answers to the bot runner, because the
runner also runs the bots of extensions.

The chain is the real one, as in `test_server_room_setup.py`: the client of
the containers, the host API on loopback and `./stack` as its own process.
The checkout has one more stacklet, `kettle`, with a login.
"""

from __future__ import annotations

import json

import pytest

from stack.live import client
from stack.live.envelope import RESULT
from tests.host_api_tokens import CORE_TOKEN, TOKEN_NAME
from tests.springfield import USERS
from tests.unit.surface import test_server_room_setup as server_room

checkout = server_room.checkout
host_api = server_room.host_api
room = server_room.room

PASSWORD = "otter-maple-cloud-lamp"
# What the stacker bot reads of a start, a stop and a restart.
READ_BY_THE_STACKER = {"ok", "error", "running", "hints"}


@pytest.fixture
def kettle(checkout, host_api):
    """`kettle` is set up and shows a login, and Homer's password is stored."""
    folder = checkout / "stacklets" / "kettle"
    folder.mkdir()
    (folder / "stacklet.toml").write_text('id = "kettle"\nname = "Kettle"\nlogin_field = "username"\n')
    (folder / "docker-compose.yml").write_text("services:\n  kettle:\n    image: busybox\n")
    (checkout / "users.toml").write_text(USERS)
    with (checkout / ".stack" / "secrets.toml").open("a") as secrets:
        secrets.write(f'global__USER_HOMER_PASSWORD = "{PASSWORD}"\n')
    server_room.set_up(checkout, "kettle")


def ask(cmd: str) -> dict:
    return client.call({"cmd": cmd, "stacklet": "kettle"}, timeout=60)


@pytest.mark.parametrize("cmd", ["up", "restart", "down"])
def test_the_runners_answer_has_no_login(kettle, cmd):
    """Given a stacklet with a login. When the bot runner starts, restarts or
    stops it. Then the answer says that it worked, and holds no password."""
    reply = ask(cmd)

    assert reply["ok"] is True, reply
    assert PASSWORD not in json.dumps(reply)
    assert set(reply) <= READ_BY_THE_STACKER


def test_a_followed_start_has_no_login_either(kettle):
    """Given a stacklet with a login. When the bot runner follows its start
    as a stream. Then no event holds the password."""
    events = list(client.stream({"cmd": "up", "stacklet": "kettle"}, silence_secs=60))

    assert events[-1].type == RESULT and events[-1].data.get("ok") is True, events[-1]
    assert PASSWORD not in "".join(event.to_line() for event in events)


@pytest.mark.parametrize("cmd", ["up", "restart"])
def test_cores_tools_still_get_the_whole_answer(kettle, monkeypatch, cmd):
    """Given the full token. Then the command's text comes back as before,
    which also shows that the command prints the password at all."""
    monkeypatch.setenv(TOKEN_NAME, CORE_TOKEN)

    assert PASSWORD in ask(cmd)["output"]


@pytest.mark.asyncio
async def test_the_server_room_still_hears_that_the_start_worked(kettle, room):
    replies = await room.write("stack up kettle")

    assert replies[-1].startswith("✅"), replies
