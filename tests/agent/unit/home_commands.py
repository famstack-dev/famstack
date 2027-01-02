"""The agent's commands in a home: checked by the host API, run on the home's memory.

    with commands_on(memory, bot, ["homer", "marge"], said=[]) as sent:
        await bot.types("Sag Marge, dass das Essen fertig ist")
    sent                    # [["marge", "Von Homer: Das Essen ist fertig"]]

The bot's client of the host API gets the address and the two secrets that
`stack up agent` gives it.

A message to a person is kept in `sent` and does not run. `stack messages
send` would talk to the Matrix server of this Mac, and a home has none.
What a voice room hears is kept in `said` the same way, because `stack ai say`
would sound in the room where the tests run.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Sequence

import pytest

from stacklets.messages.cli.send import parse_request
from tests.loopback import serving
from tests.memory.unit.instance import RunningMemory
from tests.unit.stacklets.host_api_on_a_memory import (
    RUNTIME_KEY,
    TOKEN,
    host_api,
    load_host_api,
    run_command,
)

from .matrix_bot import Bot

__all__ = ["commands_on"]


@contextlib.contextmanager
def commands_on(memory: RunningMemory, bot: Bot, people: Sequence[str],
                said: list[str]) -> Iterator[list[list[str]]]:
    """The bot's commands pass the host API's checks and run on `memory`.

    Yields the messages it sent to a person so far, as `[person, text]`.
    Each of `people` has a private chat with the bot, and nobody else has one.
    `said` gets the words of each `ai say`, its options included.
    """
    sent: list[list[str]] = []

    def run(on: RunningMemory, args: list[str]) -> tuple[int, str]:
        if args[:2] == ["ai", "say"]:
            said.append(" ".join(args[2:]))
            return 0, "Said it"
        if args[:2] != ["messages", "send"]:
            return run_command(on, args)
        request, error = parse_request(args[2:])
        if request is None:
            return 1, f"✗ {error}"
        if request.to not in people:
            return 1, f"✗ {request.to} has no private chat with Stacky yet."
        sent.append([request.to, request.message])
        return 0, f"Sent to {request.to}"

    api = load_host_api()
    allow = [list(row.words) for row in api.commands_for_agent(memory.stack)]
    # A context of its own, because the bot sets a token too and takes it back
    # when it closes. This one has to be gone before that.
    with pytest.MonkeyPatch.context() as env, serving(host_api(memory, api, allow, run)) as port:
        env.setenv("STACK_API_TOKEN", TOKEN)
        env.setenv("STACK_AUDIENCE_KEY", RUNTIME_KEY)
        bot.bot.api.host, bot.bot.api.port = "127.0.0.1", port
        yield sent
