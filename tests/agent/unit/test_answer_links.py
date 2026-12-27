"""A link in the posted answer is the link that a command printed in the turn.

The model copies an address from a command's output into its answer, and
sometimes mistypes the host. The output and the answers below are shortened
from real turns of Qwen3.6-35B-A3B, with a documentation address as the
host. The bot runs as famstack's bot runner loads it. The model server and
the stack's API answer over the network.
"""

from __future__ import annotations

import asyncio

import pytest

from .matrix_bot import FAMILY
from .test_agent_own_runtime import StackServer

PRINTED = "http://192.168.1.20:42020/documents/74/details"
MISTYPED = "http://192.192.1.20:42020/documents/74/details"
SOURCE = f"""Nein, nur bis zu einer Segelfläche von 15 qm versichert.

VHV Private Liability Info Sheet, 82 pages
  page 10  "– eigene Segelboote bis zu einer Segelfläche von 15 qm"  checked
  {PRINTED}
Other pages that fit: 57
"""
ANSWER = ("Nein, Dein Segelboot ist nicht versichert.\n\n"
          "Sources: VHV Private Liability Info Sheet, page 10: {}")
ASK = ("stack", {"command": "memory source ask document-a0ffccc1f9 'Ist mein Segelboot versichert?'"})


@pytest.fixture
def stack_api(bot):
    """The stack's API, which answers every command with `SOURCE`."""
    server = StackServer(SOURCE)
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


async def _posted(bot, homeserver, model_server, answer: str) -> str:
    """What the chat shows after a turn that ran `ASK` and answered `answer`."""
    model_server.calls(ASK).answers(answer)
    await bot.types("Ist mein Segelboot versichert?")
    return [m["body"] for m in homeserver.sent if "body" in m][-1]


async def test_a_mistyped_host_becomes_the_printed_link(bot, homeserver, model_server, stack_api):
    """Given an answer with the printed path on another host, then the chat shows the
    printed link. The next request repeats the model's message unchanged, because
    the engine's cache needs the same bytes."""
    sent = ANSWER.format(MISTYPED)

    assert await _posted(bot, homeserver, model_server, sent) == ANSWER.format(PRINTED)

    model_server.answers("Gern.")
    await bot.types("Danke")
    assert sent in [m["content"] for m in model_server.requests[-1]["messages"]
                    if m["role"] == "assistant"]


@pytest.mark.parametrize("written, shown", [
    (f"[page 10]({MISTYPED}).", f"[page 10]({PRINTED})."),
    (f"**{MISTYPED}**, <{MISTYPED}>", f"**{PRINTED}**, <{PRINTED}>"),
    (f"{MISTYPED}#page=10", PRINTED),
    (f"{PRINTED} and {MISTYPED}", f"{PRINTED} and {PRINTED}"),
], ids=["markdown link", "marks around it", "an added page", "right and wrong"])
async def test_the_text_around_the_link_stays(bot, homeserver, model_server, stack_api,
                                              written, shown):
    assert await _posted(bot, homeserver, model_server, written) == shown


@pytest.mark.parametrize("answer", [
    ANSWER.format(PRINTED),
    "Nein,  nur bis 15 qm.\n\n- Segelfläche: 20 qm",
    "See https://www.example.org/boats and http://192.192.1.20:42020/documents/75/details.",
    "See https://www.example.org/ or https://www.example.org.",
    f"See {MISTYPED}?page=10.",
], ids=["already right", "no link", "a path no command printed", "no path", "another query"])
async def test_any_other_answer_stays_as_written(bot, homeserver, model_server, stack_api, answer):
    assert await _posted(bot, homeserver, model_server, answer) == answer


@pytest.mark.parametrize("printed", [
    "https://a.example.org/ and https://b.example.org",
    "http://192.168.1.20:42020/documents/74/details http://192.168.1.21:42020/documents/74/details",
], ids=["only hosts", "one path on two hosts"])
async def test_a_link_is_never_guessed(bot, homeserver, model_server, stack_api, printed):
    """Given printed links that do not say which one was meant, then the answer keeps its link."""
    stack_api.reply = printed + "\n"
    answer = f"See https://www.example.org/ and {MISTYPED}"

    assert await _posted(bot, homeserver, model_server, answer) == answer


async def test_a_link_of_an_earlier_turn_is_not_put_in(bot, homeserver, model_server, stack_api):
    await _posted(bot, homeserver, model_server, ANSWER.format(PRINTED))
    model_server.answers(MISTYPED)

    await bot.types("Und der Link?")

    assert homeserver.sent[-1]["body"] == MISTYPED


async def test_a_voice_room_hears_the_answer_as_the_model_wrote_it(bot, homeserver, model_server,
                                                                   stack_api):
    """Given a voice room, then the chat shows the printed link and speech gets the
    model's text."""
    homeserver.config[FAMILY] = {"voice": "on"}
    model_server.calls(ASK).answers(ANSWER.format(MISTYPED))

    await bot.types("Ist mein Segelboot versichert?", room=FAMILY)
    async with asyncio.timeout(5):
        while not any(MISTYPED in line[-1] for line in stack_api.lines):  # it speaks in its own task
            await asyncio.sleep(0.01)

    assert homeserver.sent[-1]["body"].endswith(ANSWER.format(PRINTED))
    assert not any(PRINTED in line[-1] for line in stack_api.lines)
