"""The family sees and hears the model's answer, never its reasoning.

The engine can send the model's reasoning as normal text, ended by a
closing `</think>` or `</thinking>` tag without an opening one. The texts
below are shortened from real replies of Qwen3.6-35B-A3B. The bot runs as
famstack's bot runner loads it. The model server sends the texts over HTTP.
"""

from __future__ import annotations

import asyncio

import pytest
from openai import AsyncOpenAI

from stacklets.agent.familiar.model import Done, Model, TextDelta
from stacklets.agent.familiar.sessions import Conversation

from .matrix_bot import FAMILY
from .paths import MODEL
from .test_agent_own_runtime import StackServer

BAHNCARD = "Die My BahnCard 50 in der 2. Klasse kostet 2.520 Euro."
BAHNCARD_REPLY = (
    "Stacky, I'm the family's helper, not a service desk: warm, brief and a little cheerful.\n\n"
    "The user is asking for the price of the \"My BahnCard 50\" in 2nd class.\n"
    "According to the rules:\n- I need to answer in German.\n"
    f"Output: {BAHNCARD}\n</think>\n\n{BAHNCARD}")
REMINDER = ("Ich habe Marge einen Reminder für Montag, den 28. Dezember, um 8 Uhr gesetzt, "
            "damit sie das Paket zur Post bringt.")
REMINDER_REPLY = ("Homer asked me to remind Marge on Monday at 8 to bring the package to the post "
                  "office. I need to confirm this to Homer in German.\n</thinking>\n\n" + REMINDER)
ONLY_REASONING = "The user wants to remove a memory. I should inform Homer.\n</thinking>\n"

LEAKED = [pytest.param(BAHNCARD_REPLY, BAHNCARD, id="think"),
          pytest.param(REMINDER_REPLY, REMINDER, id="thinking"),
          pytest.param("One.</think>Two.</thinking>\nMilk.", "Milk.", id="two-tags")]


def _assistant_messages(request: dict) -> list[str]:
    return [m["content"] for m in request["messages"] if m["role"] == "assistant"]


def _heard(stack_api: StackServer) -> str:
    """The words the house heard, in order."""
    return " ".join(line[-1] for line in stack_api.lines if line[:2] == ["ai", "say"])


@pytest.fixture
def stack_api(bot):
    """The stack's API, which gets each `ai say` line the house would hear."""
    server = StackServer()
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


# ── In the chat and aloud ─────────────────────────────────────────────────

@pytest.mark.parametrize("sent, answer", LEAKED)
async def test_the_chat_shows_only_the_answer(bot, homeserver, model_server, sent, answer):
    """Given a reply with reasoning before a closing tag, then the chat shows
    the text after it. The next request repeats the server's message
    unchanged, because the engine's cache needs the same bytes."""
    model_server.answers(sent).answers("Gern.")

    await bot.types("Was kostet die My BahnCard 50?")
    await bot.types("Und in der ersten Klasse?")

    assert homeserver.sent[0]["body"] == answer
    assert _assistant_messages(model_server.requests[1]) == [sent]


@pytest.mark.parametrize("sent, answer", LEAKED[:2])
async def test_a_voice_room_hears_only_the_answer(bot, homeserver, model_server, stack_api,
                                                  sent, answer):
    """Given a voice room and a reply with reasoning, then the house hears no
    word of the reasoning."""
    homeserver.config[FAMILY] = {"voice": "on"}
    model_server.answers(sent)

    await bot.types("Was kostet die My BahnCard 50?", room=FAMILY)
    last_word = answer.split()[-1]
    async with asyncio.timeout(5):
        while last_word not in _heard(stack_api):  # it speaks in tasks of its own
            await asyncio.sleep(0.01)

    assert _heard(stack_api).endswith(answer)
    assert "Homer asked" not in _heard(stack_api) and "The user" not in _heard(stack_api)
    assert homeserver.sent[-1]["body"].endswith(answer)


async def test_reasoning_without_an_answer_ends_in_the_failure_line(bot, homeserver, model_server):
    """Given a reply with nothing after the closing tag, then the chat shows
    the fixed failure line. The model is not asked again for it, and its
    message stays in the history as sent."""
    model_server.answers(ONLY_REASONING).answers("Gern.")

    await bot.types("Vergiss die Mülltonne")
    await bot.types("Danke dir, was steht heute an?")

    posted = [m["body"] for m in homeserver.sent if "body" in m]
    assert posted == [bot.bot._said("failed"), "Gern."]
    assert _assistant_messages(model_server.requests[1]) == [ONLY_REASONING]
    assert bot.turns()[0]["failed"] is True


# ── In a compacted conversation ───────────────────────────────────────────

def test_a_compacted_conversation_keeps_answers_without_reasoning(tmp_path):
    """Given a compacted conversation, then its digest quotes only answers. A reply of only
    reasoning counts as no answer, because the family got none. Otherwise the
    model would read the reasoning as what it said."""
    talk = Conversation.open(tmp_path, "!family:home.test", "famstack")
    for question, sent in (("Remind Marge", REMINDER_REPLY), ("Forget the bin", ONLY_REASONING),
                           ("Hello", "Hi.")):
        talk.say("Homer", question)
        talk.append({"role": "assistant", "content": sent})

    assert talk.compact(budget_tokens=1, tool="stack", keep_turns=1)

    digest = talk.messages[0]["content"]
    assert [ln.strip() for ln in digest.splitlines()[1:]] == [
        "- Homer asked: Remind Marge", f"I answered: {REMINDER}", "- Homer asked: Forget the bin"]


# ── The model's stream ────────────────────────────────────────────────────

@pytest.mark.parametrize("sent, answer", [*LEAKED, pytest.param(ONLY_REASONING, "", id="nothing"),
                                          pytest.param("Milk and eggs.", "Milk and eggs.",
                                                       id="no-tag")])
async def test_a_stream_gives_no_reasoning_to_speak(model_server, sent, answer):
    """Given a reply streamed in pieces, then its text events hold only the
    answer. The message for the history is the server's."""
    model_server.answers(sent)
    model = Model(AsyncOpenAI(base_url=model_server.url, api_key="none"), MODEL)

    events = [e async for e in model.stream([{"role": "user", "content": "Hello"}], [])]

    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == answer
    assert isinstance(events[-1], Done)
    assert events[-1].reply.text == answer
    assert events[-1].reply.message["content"] == sent


async def test_a_plain_reply_has_no_reasoning_either(model_server):
    """Given the plain request the loop sends after a broken stream, then the
    same rule applies."""
    model_server.answers(REMINDER_REPLY)
    model = Model(AsyncOpenAI(base_url=model_server.url, api_key="none"), MODEL)

    reply = await model.reply([{"role": "user", "content": "Hello"}], [])

    assert reply.text == REMINDER
    assert reply.message["content"] == REMINDER_REPLY
