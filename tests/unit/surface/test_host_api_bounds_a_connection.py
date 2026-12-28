"""The host API gives a caller limited time and room to send its request.

Every container that reaches the Mac reaches the host API. A connection
that sends nothing or never ends its line is closed with a short error.
Other callers are served meanwhile. What the API sends afterwards has no
such limit.

Driven through the API's own connection handler behind a loopback listener,
one thread per connection as its `main` does. The requests here run no
`./stack`: `discover` and `runs` answer from the API itself. A `stack up`
that outlives the limit is in `test_host_api_stream.py`. The handler takes
the time limit as an argument. The tests pass a fraction of the real one.
"""

from __future__ import annotations

import contextlib
import functools
import json
import select
import socket
import struct
import time

import pytest

from stack import runs
from stack.live import client
from stack.stacklet_code import load
from stacklets.core.host_request import MAX_REQUEST_BYTES, READ_SLOTS
from tests.host_api_tokens import AGENT_TOKEN, CORE_TOKEN, give_tokens
from tests.loopback import serving

from .conftest import STACKLETS

LIMIT = 0.4
# Several calls, because a lost reply depends on who is faster.
BUSY_CALLS = 20
DISCOVER = json.dumps({"cmd": "discover", "token": CORE_TOKEN}).encode()
# A plaintext request the API refuses by itself, with exit 126.
NOT_ALLOWED = f"token {AGENT_TOKEN} up photos".encode()


@pytest.fixture
def instance(tmp_path, monkeypatch):
    (tmp_path / ".stack").mkdir()
    (tmp_path / "stack.toml").write_text(f'[core]\ndata_dir = "{tmp_path / "data"}"\n')
    give_tokens(tmp_path)
    monkeypatch.setenv("STACK_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def serve(instance):
    """`with serve() as port`: the API on loopback, with `LIMIT` to send a request."""
    api = load(STACKLETS / "core", STACKLETS / "core" / "famstack-api.py")

    def start(limit=LIMIT):
        return serving(functools.partial(api.handle_client, read_secs=limit))
    return start


def connect(port):
    return socket.create_connection(("127.0.0.1", port), timeout=5)


def reply_of(conn) -> str:
    """Everything the API sends until it closes the connection."""
    with conn, conn.makefile("r", encoding="utf-8") as reply:
        return reply.read()


def answer(port, request: bytes) -> str:
    conn = connect(port)
    conn.sendall(request)
    return reply_of(conn)


def failed_with(reply: str) -> int:
    """The exit code a plaintext refusal carries, as the agent reads it."""
    return int(reply.rstrip("\n").rpartition("stack-exit: ")[2])


# ── Time ─────────────────────────────────────────────────────────────────

def test_an_idle_connection_is_closed_and_others_are_served_meanwhile(serve):
    """Another caller is answered at once while a connection sends nothing.
    After the limit, the idle connection is closed with an error."""
    limit = 1    # room for the other caller's answer on a loaded machine
    with serve(limit) as port:
        idle = connect(port)
        started = time.monotonic()
        assert "commands" in json.loads(answer(port, DISCOVER + b"\n"))
        assert time.monotonic() - started < limit

        assert failed_with(reply_of(idle)) == 124
        assert time.monotonic() - started >= limit * 0.9


def test_a_caller_that_trickles_bytes_gets_no_more_time(serve):
    """Given a caller that sends one byte at a time, then the limit still
    ends its request. The error has the format of what it sent."""
    with serve() as port, connect(port) as conn:
        started = time.monotonic()
        with contextlib.suppress(OSError):
            while time.monotonic() - started < LIMIT * 3:
                conn.sendall(b"{")
                time.sleep(LIMIT / 10)
        reply = conn.makefile().readline()

    assert "error" in json.loads(reply)


@pytest.mark.parametrize("request_so_far", [DISCOVER, NOT_ALLOWED])
def test_a_request_cut_off_by_the_limit_runs_nothing(serve, request_so_far):
    """A whole command without a newline gets the refusal after the limit.
    The command does not run, because more words could have followed."""
    with serve() as port:
        reply = answer(port, request_so_far)

    if request_so_far is DISCOVER:
        assert set(json.loads(reply)) == {"error"}
    else:
        assert failed_with(reply) == 124
    assert CORE_TOKEN not in reply and AGENT_TOKEN not in reply


# ── Size ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("end", [b"", b"\n"])
@pytest.mark.parametrize("size", [MAX_REQUEST_BYTES + 1, 1024 * 1024])
def test_a_request_over_the_size_limit_is_refused(serve, size, end):
    """Given a line over the limit, then the caller reads the refusal. This
    holds with and without a newline, and while the caller still sends."""
    line = (NOT_ALLOWED + b" ").ljust(size - len(end), b"x") + end

    with serve(limit=5) as port:
        reply = answer(port, line)

    assert failed_with(reply) == 126
    assert "KB" in reply
    assert "xxx" not in reply and AGENT_TOKEN not in reply


def test_a_request_of_exactly_the_size_limit_is_served(serve):
    with serve(limit=5) as port:
        reply = answer(port, DISCOVER.ljust(MAX_REQUEST_BYTES - 1) + b"\n")

    assert "commands" in json.loads(reply)


# ── How a request ends ───────────────────────────────────────────────────

def test_a_request_ends_when_its_caller_stops_sending(serve):
    """A request without a newline is served when the caller closes its
    sending side."""
    with serve() as port:
        conn = connect(port)
        conn.sendall(DISCOVER)
        conn.shutdown(socket.SHUT_WR)

        assert "commands" in json.loads(reply_of(conn))


def test_a_connection_that_hangs_up_without_a_word_gets_no_reply(serve):
    """Core's start checks the port this way."""
    with serve() as port:
        conn = connect(port)
        conn.shutdown(socket.SHUT_WR)

        assert reply_of(conn) == ""


# ── Number ───────────────────────────────────────────────────────────────

def test_idle_connections_can_hold_only_so_many_reads(serve):
    """Given one idle connection more than the API reads at once, then one
    is refused before the limit. Callers are served again when the others are gone.
    Callers that reset their connection give their place back too."""
    with serve() as port:
        for _ in range(READ_SLOTS):
            gone = connect(port)
            gone.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            gone.close()
        assert "commands" in json.loads(eventually_served(port))

    with serve(limit=5) as port:
        with every_read_taken(port) as refused:
            assert failed_with(refused) == 75
        assert "commands" in json.loads(eventually_served(port))


def test_a_caller_that_already_sent_its_request_reads_that_the_api_is_busy(serve):
    """The agent sends its line at once. It still reads the whole refusal
    with its exit code, because the connection is not reset."""
    with serve(limit=5) as port, every_read_taken(port):
        for _ in range(BUSY_CALLS):
            conn = connect(port)
            conn.sendall(NOT_ALLOWED + b"\n")
            conn.shutdown(socket.SHUT_WR)
            assert failed_with(reply_of(conn)) == 75


def test_a_json_caller_reads_the_busy_refusal_as_json(serve, monkeypatch):
    """Core's tools ask through `client.call`. It returns the refusal as the
    API's own error."""
    with serve(limit=5) as port, every_read_taken(port):
        monkeypatch.setenv("STACK_API_HOST", "127.0.0.1")
        monkeypatch.setenv("STACK_API_PORT", str(port))
        for _ in range(BUSY_CALLS):
            assert "busy" in client.call({"cmd": "discover"}, timeout=5)["error"]


@contextlib.contextmanager
def every_read_taken(port):
    """Idle connections hold every read. Yields the reply to the one too many."""
    # Any of them can be the one without a place: each has its own thread.
    idle = [connect(port) for _ in range(READ_SLOTS + 1)]
    try:
        [refused], _, _ = select.select(idle, [], [], 4)
        yield reply_of(refused)
    finally:
        for conn in idle:
            conn.close()


def eventually_served(port) -> str:
    """The answer to `discover`, asked again while the API says it is busy."""
    until = time.monotonic() + 5
    while time.monotonic() < until:
        reply = answer(port, DISCOVER + b"\n")
        if "commands" in reply:
            return reply
        time.sleep(0.02)
    raise AssertionError("the API stayed busy")


# ── Streams ──────────────────────────────────────────────────────────────

def test_the_runs_feed_goes_on_after_the_limit_and_holds_no_read(serve, instance):
    """Given more `runs` feeds than the API reads at once, then every feed
    reports a run that starts after the limit."""
    request = json.dumps({"cmd": "runs", "stream": True, "token": CORE_TOKEN}).encode() + b"\n"
    with serve() as port, contextlib.ExitStack() as stack:
        feeds = []
        for _ in range(READ_SLOTS + 1):
            feed = stack.enter_context(connect(port))
            feed.sendall(request)
            feeds.append(feed)
            time.sleep(0.005)
        time.sleep(LIMIT * 2)

        with runs.hold(instance, ["photos"]):
            events = [json.loads(feed.makefile().readline()) for feed in feeds]

    assert {event["type"] for event in events} == {"run"}
