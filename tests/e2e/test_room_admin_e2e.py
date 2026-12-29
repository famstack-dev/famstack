"""The Server room restarts a stacklet only for an admin, across the containers.

Homer writes in the real Server room. The stacker bot reads the admins that
core's start rendered from `users.toml`, and runs the command through the
host API. Each test reads the bot's reply and looks at the containers.

The tests restart `memory`, because no other stacklet requires it.
"""

from __future__ import annotations

import asyncio
import subprocess
import time

import pytest

from tests.e2e.conftest import INSTANCE_DIR
from tests.e2e.matrix import (
    ensure_joined,
    matrix_call,
    mxid,
    resolve_room,
    room_alias,
    wait_for_room_event,
)

SERVER_ROOM = "famstack"
STACKLET, CONTAINER = "memory", "stack-memory-curator"


@pytest.fixture
def no_admin(test_stack, matrix, memory_repo):
    """The test instance with nobody in `users.toml` as admin.

    Core starts again on both sides, because it reads the admins when it
    starts. The original file comes back also when the test fails."""
    users = INSTANCE_DIR / "users.toml"
    original = users.read_text(encoding="utf-8")
    users.write_text(original.replace('"admin"', '"member"'), encoding="utf-8")
    try:
        _up(test_stack, "core")
        yield
    finally:
        users.write_text(original, encoding="utf-8")
        _up(test_stack, "core")


def _up(test_stack, stacklet: str) -> None:
    answer = test_stack.run("up", stacklet)
    assert answer.get("ok"), answer


def _started_at() -> dict[str, str]:
    """When each running container of the stack started, by name."""
    ids = _docker("ps", "--quiet", "--filter", "name=^stack-").split()
    lines = _docker("inspect", "--format", "{{.Name}} {{.State.StartedAt}}", *ids).splitlines()
    return dict(line.removeprefix("/").split() for line in lines)


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True,
                          timeout=30).stdout


async def _reply_to(homer, text: str) -> str:
    """Homer writes `text` in the Server room. Returns the bot's first reply to it."""
    room_id = await resolve_room(homer, room_alias(SERVER_ROOM))
    await ensure_joined(homer, room_id)
    sent = await matrix_call("write in the Server room", homer.room_send(
        room_id, "m.room.message", {"msgtype": "m.text", "body": text}))

    def answers_it(event) -> bool:
        relation = event.source.get("content", {}).get("m.relates_to", {})
        return (event.sender == mxid("stacker-bot")
                and relation.get("m.in_reply_to", {}).get("event_id") == sent.event_id)

    # After a start of core, the bot still logs in and syncs.
    reply = await wait_for_room_event(homer, room_id, answers_it, timeout=90)
    assert reply, f"the bot did not reply to {text!r}"
    return reply.body


async def _restarted(before: str) -> bool:
    """Whether the stacklet's container runs again with a start later than `before`."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if _started_at().get(CONTAINER, before) != before:
            return True
        await asyncio.sleep(2)
    return False


async def test_without_an_admin_the_room_refuses_a_restart(no_admin, homer):
    """Given nobody in `users.toml` is an admin.
    When Homer writes `stack restart memory` in the Server room.
    Then the reply says how to name an admin, and no container restarts."""
    before = _started_at()
    assert CONTAINER in before

    reply = await _reply_to(homer, f"stack restart {STACKLET}")

    assert "users.toml" in reply and 'role = "admin"' in reply and "stack up core" in reply
    assert _started_at() == before


async def test_an_admin_restarts_a_stacklet_from_the_room(test_stack, memory_repo, homer):
    """Given Homer is an admin in `users.toml`, as the test instance has him.
    When he writes `stack restart memory` in the Server room.
    Then the reply names the stacklet, and its container starts again."""
    before = _started_at()[CONTAINER]

    reply = await _reply_to(homer, f"stack restart {STACKLET}")

    assert STACKLET in reply
    assert await _restarted(before), f"{CONTAINER} did not restart after {reply!r}"
    # A start of another stacklet waits until the room's run is over. The next
    # test then finds a stack at rest.
    _up(test_stack, "core")
