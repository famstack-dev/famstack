"""The family never sees or hears the model's markup or a piece of the prompt.

A reply can hold tokens of the chat template, a `<tool_code>` block or the
turn's own `<context>` block as normal text. The texts below are from real
replies of Qwen3.6-35B-A3B, two of them shortened. The bot runs as
famstack's bot runner loads it. The model server sends the texts over HTTP.
"""

from __future__ import annotations

import asyncio

import pytest

from stacklets.agent.familiar.sessions import Conversation

from .matrix_bot import FAMILY
from .test_agent_own_runtime import StackServer

QUESTION = "Wann soll ich dich erinnern? Jeden Morgen um eine bestimmte Uhrzeit?"
RAN_ON = QUESTION + "<|endoftext|><|im_start|><|im_start|>user\nHomer:"
MORNING = "Guten Morgen, Marge! Heute steht nichts im Kalender."
EMPTY_BLOCK = "<tool_code>\n</tool_code>\n\n" + MORNING
CALL_AS_TEXT = (
    "<tool_code>\nprint(remind(action='add', text='Lisa vom Saxofon abholen', "
    "at='2026-12-28T17:00', for='homer'))\n</tool_code>\n<response>\n"
    "Ich habe Homer einen Reminder gesetzt: Lisa vom Saxofon abholen.\n</response>")
CONTEXT_TAIL = (
    "\n\n:56 (CET).\nDays: Mon 2026-12-28 (today), Tue 2026-12-29 (tomorrow), Wed 2026-12-30, "
    "Thu 2026-12-31, Fri 2027-01-01, Sat 2027-01-02, Sun 2027-01-03, Mon 2027-01-04.\n"
    "This message is written in German. Answer in German.\n"
    "This room is a text room. When they ask what is on a list, show it whole, one item per line "
    "under its sections, as the list writes them.\n"
    "You are speaking with Marge Simpson (@marge).\n</context>")

ANSWERED = [
    pytest.param(RAN_ON, QUESTION, id="template-tokens"),
    pytest.param(EMPTY_BLOCK, MORNING, id="empty-tool-code"),
    pytest.param("Milk is on the list.<|im_end|>", "Milk is on the list.", id="end-token"),
    # The model ran on into a made-up next turn, which has a reasoning tag of its own.
    pytest.param("Milk is on the list.<|im_end|>\n<|im_start|>user\nHomer: Eggs?<|im_end|>\n"
                 "<|im_start|>assistant\n<think>\n\n</think>\n\nEggs too.",
                 "Milk is on the list.", id="made-up-next-turn"),
    # The reasoning may name a mark. Only the answer after it counts.
    pytest.param("The <context> says today is Monday.\n</think>\n\nMilk is on the list.",
                 "Milk is on the list.", id="mark-in-the-reasoning"),
    pytest.param("Milk is on the list.", "Milk is on the list.", id="ordinary"),
]
UNANSWERED = [
    pytest.param(CALL_AS_TEXT, id="call-as-text"),
    pytest.param(CONTEXT_TAIL, id="context-tail"),
    pytest.param("<context>\nSent Monday, 2026-12-28 10:55 (CET).", id="context-start"),
    pytest.param("<tool_code>\nprint(remind(action='add'))", id="unclosed-call"),
    pytest.param("<tool_code>\n</tool_code>", id="empty-tool-code-only"),
    pytest.param("<|im_end|>", id="token-only"),
]


def _posted(homeserver) -> list[str]:
    return [m["body"] for m in homeserver.sent if "body" in m]


def _heard(stack_api: StackServer) -> str:
    """The words the house heard, in order."""
    return " ".join(line[-1] for line in stack_api.lines if line[:2] == ["ai", "say"])


@pytest.fixture
def stack_api(bot):
    """The stack's API, which gets each line the bot runs or has spoken."""
    server = StackServer()
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


# ── In the chat ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("sent, answer", ANSWERED)
async def test_the_chat_shows_the_answer_without_marks(bot, homeserver, model_server, sent, answer):
    """Given a reply with an answer and marks around it, then the chat shows
    only the answer. A reply without marks is posted unchanged."""
    model_server.answers(sent)

    await bot.types("Guten Morgen")

    assert _posted(homeserver) == [answer]


@pytest.mark.parametrize("sent", UNANSWERED)
async def test_a_reply_without_an_answer_ends_in_the_failure_line(bot, homeserver, model_server,
                                                                  stack_api, sent):
    """Given a reply that is a call written as text or a piece of the prompt,
    then the chat shows only the failure line. The text's claim is not
    posted, because the call never ran."""
    model_server.answers(sent)

    await bot.types("Erinnere mich an Lisa")

    assert _posted(homeserver) == [bot.bot._said("failed")]
    assert bot.turns()[0]["failed"] is True
    assert len(model_server.requests) == 1
    assert not [line for line in stack_api.lines if "remind" in line]


# ── Aloud ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sent, answer", ANSWERED[:2])
async def test_a_voice_room_hears_the_answer_without_marks(bot, homeserver, model_server, stack_api,
                                                           sent, answer):
    """Given a voice room, then the house hears the answer and no mark."""
    homeserver.config[FAMILY] = {"voice": "on"}
    model_server.answers(sent)

    await bot.types("Guten Morgen", room=FAMILY)
    async with asyncio.timeout(5):
        while answer.split()[-1] not in _heard(stack_api):  # it speaks in tasks of its own
            await asyncio.sleep(0.01)

    assert _heard(stack_api).endswith(answer)
    assert "<" not in _heard(stack_api)
    assert _posted(homeserver)[-1].endswith(answer)


@pytest.mark.parametrize("sent", UNANSWERED[:2])
async def test_a_voice_room_hears_nothing_of_a_reply_without_an_answer(
        bot, homeserver, model_server, stack_api, sent):
    """Given a voice room and a reply without an answer, then the house hears
    no word of it. The ordinary reply after it is heard."""
    homeserver.config[FAMILY] = {"voice": "on"}
    model_server.answers(sent).answers("Gern geschehen.")

    await bot.types("Erinnere mich an Lisa", room=FAMILY)
    await bot.types("Und sonst?", room=FAMILY)
    async with asyncio.timeout(5):
        while "geschehen" not in _heard(stack_api):  # it speaks in tasks of its own
            await asyncio.sleep(0.01)

    heard = _heard(stack_api)
    assert not [word for word in ("<", "Saxofon", "Marge Simpson", "Days") if word in heard]
    assert bot.bot._said("failed") in " ".join(_posted(homeserver))


# ── In a compacted conversation ───────────────────────────────────────────

def test_a_compacted_conversation_keeps_no_marks(tmp_path):
    """Given stored replies with marks, then the digest quotes only answers.
    Otherwise the model would read the marks as what it said."""
    talk = Conversation.open(tmp_path, "!family:home.test", "famstack")
    for question, sent in (("Remind me", RAN_ON), ("Enter the dates", CONTEXT_TAIL),
                           ("Hello", "Hi.")):
        talk.say("Homer", question)
        talk.append({"role": "assistant", "content": sent})

    assert talk.compact(budget_tokens=1, tool="stack", keep_turns=1)

    digest = talk.messages[0]["content"]
    assert [ln.strip() for ln in digest.splitlines()[1:]] == [
        "- Homer asked: Remind me", f"I answered: {QUESTION}", "- Homer asked: Enter the dates"]
