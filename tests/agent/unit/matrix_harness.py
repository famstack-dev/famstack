"""Pytest fixtures for the adapter's surface tests: the bot and the stand-ins it talks to.

The fixtures run `bot/agent.py` as famstack's bot runner loads it
(`matrix_bot.Bot`). The bot talks to four local HTTP stand-ins
(`stand_ins`): Synapse, the AI server, the speech server and the cards API. `conftest.py` makes the fixtures available to every
test here.

    async def test_homer_is_answered(bot, homeserver, model_server):
        await bot.types("What's on tomorrow?")
        assert homeserver.sent

A test sets the bot's settings with `@pytest.mark.parametrize("bot", [{...}],
indirect=True)`: `language` and `speech` are the instance's, the rest is
the bot.toml's `[settings]`.
"""

from __future__ import annotations

import json
import logging

import pytest
from .command_list import start_agent
from .matrix_bot import Bot
from .paths import load_bot
from .stand_ins import SPEECH_KEY, VOICES, Homeserver, MemoryCards, SpeechServer
from .test_agent_own_runtime import ModelServer

__all__ = ["bot", "cards", "homeserver", "model_server", "speech_server", "vault"]


@pytest.fixture
def homeserver(httpserver):
    return Homeserver(httpserver)


@pytest.fixture
def model_server(httpserver):
    return ModelServer(httpserver)


@pytest.fixture
def speech_server(httpserver):
    return SpeechServer(httpserver)


@pytest.fixture
def cards(httpserver):
    return MemoryCards(httpserver)


@pytest.fixture
def vault(tmp_path):
    """The family memory on disk, as the bot runner mounts it: empty at first."""
    folder = tmp_path / "vault"
    folder.mkdir()
    return folder


@pytest.fixture
async def bot(homeserver, model_server, speech_server, cards, vault, tmp_path, monkeypatch,
              request):
    agent_log = logging.getLogger("agent")
    handlers, propagate = list(agent_log.handlers), agent_log.propagate
    # As core's stacklet.toml renders them for every bot.
    monkeypatch.setenv("OPENAI_URL", model_server.url)
    monkeypatch.setenv("SPEECH_URL", speech_server.url)
    monkeypatch.setenv("SPEECH_KEY", SPEECH_KEY)
    monkeypatch.setenv("SPEECH_VOICES_JSON", json.dumps(VOICES))
    monkeypatch.setenv("MEMORY_API_URL", cards.url)
    monkeypatch.setenv("AGENT_VAULT_DIR", str(vault))
    # `language` is the house's (`[core] language`). The rest is the bot.toml's [settings].
    # `speech` is the instance's: `[ai] speech = false` when it is False.
    settings = dict(getattr(request, "param", {}))
    monkeypatch.setenv("LANGUAGE", settings.pop("language", "de"))
    session_dir = start_agent(tmp_path, speech=settings.pop("speech", True))
    bot = Bot(load_bot(), homeserver, tmp_path, session_dir=session_dir, **settings)
    try:
        yield bot
    finally:
        await bot.close()
        agent_log.handlers[:] = handlers
        agent_log.propagate = propagate
