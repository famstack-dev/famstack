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

import pytest
from .running_bot import running_bot
from .stand_ins import Homeserver, MemoryCards, SpeechServer
from .test_agent_own_runtime import ModelServer

__all__ = ["bot", "cards", "homeserver", "model_server", "speech_server"]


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
async def bot(homeserver, model_server, speech_server, cards, tmp_path, monkeypatch,
              request):
    # `language` and `speech` are the instance's. The rest is the bot.toml's [settings].
    async with running_bot(tmp_path, monkeypatch, homeserver, speech_server,
                           model_url=model_server.url, memory_url=cards.url,
                           **getattr(request, "param", {})) as bot:
        yield bot
