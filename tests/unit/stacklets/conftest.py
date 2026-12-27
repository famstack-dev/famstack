"""Shared fixtures for stacklet tests.

Memory's tests and theirs (`stack_cli`, `forgejo_accounts`) are in
`tests/memory/unit/`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

# Make the framework importable for in-process tests (CLI subprocess
# calls already set PYTHONPATH; this is for tests that import lib.py
# directly to exercise pure logic against pytest-httpserver).
_LIB_DIR = REPO_ROOT / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

# One stacklet reaches another by package (`memory.note_card`, `memory.lib`),
# as the bot runner allows by putting the stacklets directory on its path.
_STACKLETS_DIR = REPO_ROOT / "stacklets"
if str(_STACKLETS_DIR) not in sys.path:
    sys.path.append(str(_STACKLETS_DIR))


# ── Another server on the IPv6 loopback ───────────────────────────────────


@pytest.fixture
def other_server_on_ipv6(httpserver):
    """Another process on `[::1]` at the stand-in's port, answering 404 to everything.

    The stand-in listens on 127.0.0.1 only, so the same port number on ::1
    is free for any other process: OrbStack and Node dev servers listen
    there on this kind of Mac, and so do the other workers of a parallel
    run. A client that asks for `localhost` tries ::1 first and reaches it.
    A command that reaches the stack's own service through
    `stack.own_service` sends nothing here, which `other.log` shows.
    """
    from pytest_httpserver import HTTPServer
    other = HTTPServer(host="::1", port=httpserver.port)
    other.expect_request(re.compile(".*")).respond_with_data("not the stack's service", status=404)
    try:
        other.start()
    except OSError as e:
        pytest.skip(f"cannot listen on [::1]:{httpserver.port}: {e}")
    yield other
    other.stop()


# ── Stacky in a room ──────────────────────────────────────────────────────
#
# Stacky's commands as they reach the memory: the agent's own client and the
# host API's own checks (`stacky_in_a_room`). A test module gives the
# `memory` fixture its own seed.


@pytest.fixture(scope="module")
def api():
    """The host API module whose checks decide every command the agent runs."""
    from tests.unit.stacklets.host_api_on_a_memory import load_host_api
    return load_host_api()


@pytest.fixture
def stacky(memory, api):
    """Stacky, whose client talks to the host API's checks on `memory`."""
    from tests.unit.stacklets.stacky_in_a_room import stacky_serving
    with stacky_serving(memory, api) as stacky:
        yield stacky
