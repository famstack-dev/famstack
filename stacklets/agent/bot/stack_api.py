"""The host API plaintext client: how familiar runs `stack` commands.

`StackAPI` implements `familiar.CommandRunner` over famstack's host API TCP
socket. Each request sends the agent token and command argv. It also sends a
signed audience header when room members are present. Failed commands end with
a `stack-exit: N` marker line that `split_exit_code` peels off.

    api = StackAPI(token=secrets.token, sign=secrets.signed_audience)
    output, code = await api.run(["memory", "list", "show", "groceries"],
                                 audience=("marge", "bart"))

This module exists because host API transport, token checks and audience
signing are separate from tool dispatch in `familiar.toolbox.tools`.
"""

from __future__ import annotations

import asyncio
import logging
import shlex
import socket
from collections.abc import Callable, Sequence

__all__ = ["AUDIENCE_WORD", "EXIT_MARKER", "NO_TOKEN", "NO_TOKEN_EXIT",
           "StackAPI", "split_exit_code"]

EXIT_MARKER = "stack-exit:"
# The word before the signed people on the API's line, after the token.
AUDIENCE_WORD = "audience"
# What a command gets back when the agent has no token: nothing ran.
NO_TOKEN = "Error: no command can run until `stack up agent` makes the agent's token."
NO_TOKEN_EXIT = 126

_log = logging.getLogger("agent.tools")


class StackAPI:
    """The core API's plaintext surface, the agent's only way into the stack.

    The token is read before each command because `stack up agent` can write
    a new token while the agent runs. Without a token, no command goes out
    and each call returns `(NO_TOKEN, NO_TOKEN_EXIT)`. Audience names are
    signed fresh per command because signatures expire after two minutes.

        api = StackAPI(token=secrets.token, sign=secrets.signed_audience)
        await api.run(["memory", "list", "show", "groceries"], audience=("marge", "bart"))
        # ("Groceries (family/lists/groceries.md): 14 open, 0 done\\n- [ ] toilet paper ...", 0)
    """

    def __init__(self, host: str = "host.docker.internal", port: int = 42001,
                 timeout: float = 125.0, *, token: str | Callable[[], str | None] | None = None,
                 sign: Callable[[Sequence[str]], str] | None = None):
        self.host, self.port, self.timeout = host, port, timeout
        self._token = token if callable(token) else (lambda: token)
        self._sign = sign or (lambda people: "")
        self._missing = self._unsigned = False

    async def run(self, argv: list[str], *, audience: Sequence[str] = ()) -> tuple[str, int]:
        """Run one command for `audience` and return `(output, exit_code)`."""
        token = self._token()
        if not token:
            if not self._missing:
                _log.warning("no stack command can run: the agent has no STACK_API_TOKEN "
                             "for the host API. Run `stack up agent` to make it.")
            self._missing = True
            return NO_TOKEN, NO_TOKEN_EXIT
        self._missing = False
        return await asyncio.to_thread(self._run, argv, token, self._signed(audience))

    def _signed(self, audience: Sequence[str]) -> str:
        people = [p for p in audience if p]
        if not people:
            return ""
        signed = self._sign(people)
        if not signed and not self._unsigned:
            _log.warning("the memory is read for no one: the agent has no STACK_AUDIENCE_KEY "
                         "to sign the room's people with. Run `stack up agent` to make it.")
        self._unsigned = not signed
        return signed

    def _run(self, argv: list[str], token: str, signed: str) -> tuple[str, int]:
        audience = f"{AUDIENCE_WORD} {shlex.quote(signed)} " if signed else ""
        line = f"token {token} {audience}{shlex.join(argv)}\n"
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.sendall(line.encode())
            sock.shutdown(socket.SHUT_WR)
            chunks = []
            while chunk := sock.recv(65536):
                chunks.append(chunk)
        return split_exit_code(b"".join(chunks).decode(errors="replace"))


def split_exit_code(output: str) -> tuple[str, int]:
    """Return `(text, exit_code)` by peeling a trailing `stack-exit: N` line.

    >>> split_exit_code("no list 'shopping'\\nstack-exit: 1\\n")
    ("no list 'shopping'\\n", 1)
    >>> split_exit_code("added Donuts to Groceries\\n")
    ('added Donuts to Groceries\\n', 0)
    """
    body, sep, last = output.rstrip("\n").rpartition("\n")
    candidate = last if sep else body or last
    if candidate.startswith(EXIT_MARKER):
        try:
            return (body + "\n" if sep and body else ""), int(candidate[len(EXIT_MARKER):])
        except ValueError:
            pass
    return output, 0
