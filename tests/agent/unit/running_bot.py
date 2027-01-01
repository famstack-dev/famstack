"""The agent's bot in the environment that the stack renders for it.

    async with running_bot(tmp_path, monkeypatch, homeserver, speech_server,
                           model_url=model_server.url, memory_url=cards.url) as bot:
        await bot.types("What's on tomorrow?")

The `bot` fixture runs it against stand-ins only (`matrix_harness`). The
home runs it on a real memory (`home`). Both start it here, because two
copies of the bot's environment would drift apart.
"""

import contextlib
import json
import logging
from collections.abc import AsyncIterator, Iterator

import pytest

from stack import clock

from .command_list import start_agent
from .matrix_bot import FAMILY, Bot
from .paths import load_bot
from .stand_ins import SPEECH_KEY, VOICES, Homeserver, SpeechServer

__all__ = ["FAMILY", "Bot", "running_bot", "time_of_now"]


@contextlib.asynccontextmanager
async def running_bot(root, env: pytest.MonkeyPatch, homeserver: Homeserver,
                      speech_server: SpeechServer, *, model_url: str, memory_url: str, model_key: str = "",
                      language: str = "de", speech: bool = True,
                      sent_at: Iterator[int] | None = None, **settings) -> AsyncIterator[Bot]:
    """The bot in the environment that core's stacklet.toml renders for it, closed at the end.

    The bot reads its addresses once, when it is built. The caller owns
    `env` and undoes it after the block. `speech=False` is an instance
    with `[ai] speech = false`.
    """
    agent_log = logging.getLogger("agent")
    handlers, propagate = list(agent_log.handlers), agent_log.propagate
    env.setenv("OPENAI_URL", model_url)
    env.setenv("OPENAI_KEY", model_key)
    env.setenv("SPEECH_URL", speech_server.url)
    env.setenv("SPEECH_KEY", SPEECH_KEY)
    env.setenv("SPEECH_VOICES_JSON", json.dumps(VOICES))
    env.setenv("MEMORY_API_URL", memory_url)
    env.setenv("LANGUAGE", language)
    session_dir = start_agent(root, speech=speech)
    bot = Bot(load_bot(), homeserver, root, session_dir=session_dir, sent_at=sent_at, **settings)
    try:
        yield bot
    finally:
        await bot.close()
        agent_log.handlers[:] = handlers
        agent_log.propagate = propagate


def time_of_now() -> Iterator[int]:
    """The household's time in milliseconds, for `sent_at`.

    Each time is later than the one before, because a message's id is made from it
    and `STACK_NOW` stops the household's clock.
    """
    ts = 0
    while True:
        ts = max(ts + 1, round(clock.now().timestamp() * 1000))
        yield ts
