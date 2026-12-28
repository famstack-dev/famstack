"""The read phase of a host API connection, bounded in time, size and number.

Every container that reaches the Mac can connect to the host API
(`famstack-api.py`), and each connection has a thread of its own. A request
is one short message. A connection that sends nothing or never stops
sending is refused here before anything runs. The limits end with the
read. A reply or a stream afterwards takes as long as it needs.

    data = read_request(conn, refusal)      # "" when there is nothing to run
"""

from __future__ import annotations

import contextlib
import socket
import threading
import time
from collections.abc import Callable

__all__ = ["MAX_REQUEST_BYTES", "READ_SECS", "READ_SLOTS", "read_request"]

# How long a caller may take to send its whole request. One total for all
# reads, because a limit per read lets a caller that trickles bytes go on.
READ_SECS = 5
# The most a request may hold, the caller's token included.
MAX_REQUEST_BYTES = 64 * 1024
# How many requests are read at once. launchd gives a process 256 open files
# by default, and the commands that run need some of them.
READ_SLOTS = 32
# How long a caller without a place is heard before its connection closes.
# Callers send at once. A longer wait lets idle ones keep files open.
BUSY_SECS = 0.5

CHUNK_BYTES = 4096

# The exit codes of the refusals. 124 is what `timeout` reports, and 126 is
# the allowlist's. 75 is EX_TEMPFAIL: the same request can succeed later.
EXIT_TOO_SLOW, EXIT_TOO_LONG, EXIT_BUSY = 124, 126, 75

# `refusal(start, reason, code)`: the reply that says `reason` in the format
# of a request that begins with `start`.
Refusal = Callable[[str, str, int], str]

_slots = threading.BoundedSemaphore(READ_SLOTS)


def read_request(conn: socket.socket, refusal: Refusal, seconds: float = READ_SECS) -> str:
    """The request `conn` sends, up to a newline or the end of its sending.

    Returns "" when there is nothing to run. A port check hangs up
    without a word, and a refused caller already has its answer. A request
    over a limit is never returned in part, because its first words can be
    a whole command. `conn` has no timeout afterwards.
    """
    if not _slots.acquire(blocking=False):
        _turn_away(conn, refusal)
        return ""
    try:
        return _read(conn, refusal, seconds)
    finally:
        _slots.release()
        conn.settimeout(None)


def _turn_away(conn: socket.socket, refusal: Refusal) -> None:
    """Tell a caller without a place that the API is busy.

    Only the start of its request is looked at, for the format of the reply."""
    until = time.monotonic() + BUSY_SECS
    try:
        start = _receive(conn, until)
        if not start:
            return    # a port check that hung up
    except TimeoutError:
        start = b""
    reply = refusal(_first_character(start), "the host API is busy; ask again in a few seconds", EXIT_BUSY)
    _answer_and_drain(conn, reply, until)


def _read(conn: socket.socket, refusal: Refusal, seconds: float) -> str:
    until = time.monotonic() + seconds
    received = bytearray()

    def refuse(reason: str, code: int) -> str:
        _answer_and_drain(conn, refusal(_first_character(received), reason, code), until)
        return ""

    while b"\n" not in received:
        try:
            chunk = _receive(conn, until)
        except TimeoutError:
            return refuse(f"the request did not arrive within {seconds} s", EXIT_TOO_SLOW)
        if not chunk:
            break
        received += chunk
        if len(received) > MAX_REQUEST_BYTES:
            return refuse(f"the request is longer than {MAX_REQUEST_BYTES // 1024} KB; "
                          "send a shorter one", EXIT_TOO_LONG)
    return received.decode().strip()


def _first_character(received: bytes | bytearray) -> str:
    """What tells a JSON request from a plaintext one; "" when nothing came."""
    return received.lstrip()[:1].decode(errors="replace")


def _receive(conn: socket.socket, until: float) -> bytes:
    """The next bytes; TimeoutError when none came before `until`."""
    left = until - time.monotonic()
    # A timeout of 0 makes the socket non-blocking, and a negative one is an error.
    if left <= 0:
        raise TimeoutError
    conn.settimeout(left)
    return conn.recv(CHUNK_BYTES)


def _answer_and_drain(conn: socket.socket, reply: str, until: float) -> None:
    """Send `reply`, then discard what the caller still sends until `until`.

    Closing a socket with unread bytes resets the connection, and the caller
    then loses the reply. A caller that is gone needs none."""
    with contextlib.suppress(OSError):
        conn.settimeout(None)
        conn.sendall(reply.encode())
        conn.shutdown(socket.SHUT_WR)
        while _receive(conn, until):
            pass
