"""A slow answer of the agent moves to the background, across the containers.

The scripted model holds its answer back until the test releases it. The
agent waits its real 15 seconds, and then tells the room that the answer
comes later. Each test reads what Homer's direct room gets, and in which
order. How long a real model takes is not tested here.
"""

from __future__ import annotations

import subprocess
import tomllib

from tests.e2e.conftest import GREETING, REPO_ROOT

# The agent's own lines, from the file it reads them from. A new wording thus
# breaks no test.
LINES = tomllib.loads(
    (REPO_ROOT / "stacklets/agent/phrases/en.toml").read_text(encoding="utf-8"))["text"]
QUESTION = "Which insurance pays for a broken phone?"


async def test_a_slow_answer_is_announced_and_comes_later(agent_room, openai):
    """Given a model that takes longer than the agent waits.
    When Homer asks.
    Then the room reads that the answer comes later, and then the answer."""
    release = openai.agent_says_later("The household insurance.")

    await agent_room.homer_writes(QUESTION)
    await agent_room.agent_notes(LINES["background"])
    release.set()
    await agent_room.agent_answers("The household insurance.")

    assert await agent_room.posted() == [GREETING, LINES["background"], "The household insurance."]


async def test_a_second_message_is_answered_after_the_slow_one(agent_room, openai):
    """Given an answer in the background.
    When Homer writes again in the same room.
    Then the room reads that his message waits, and both answers come in order."""
    release = openai.agent_says_later("The household insurance.")
    openai.agent_says("Nothing is planned today.")

    await agent_room.homer_writes(QUESTION)
    await agent_room.agent_notes(LINES["background"])
    await agent_room.homer_writes("And what is planned for today?")
    await agent_room.agent_notes(LINES["still_busy"])
    release.set()
    await agent_room.agent_answers("Nothing is planned today.")

    assert await agent_room.posted() == [
        GREETING, LINES["background"], LINES["still_busy"],
        "The household insurance.", "Nothing is planned today."]
    # The order alone does not show that the agent waited, because the stub
    # serves one request at a time. The second request has the first answer
    # only when the second turn began after it.
    _, second = openai.agent_requests
    assert "The household insurance." in [
        m["content"] for m in second["messages"] if m["role"] == "assistant"]


async def test_a_restart_during_a_slow_answer_asks_for_the_question_again(agent_room, openai):
    """Given an answer in the background.
    When the agent's container restarts.
    Then the room reads that Homer should ask again. The cut answer never comes."""
    release = openai.agent_says_later("The household insurance.")

    await agent_room.homer_writes(QUESTION)
    await agent_room.agent_notes(LINES["background"])
    subprocess.run(["docker", "restart", "stack-agent"], check=True, capture_output=True, timeout=60)
    release.set()
    # The agent logs in and syncs again before it tells the room.
    await agent_room.agent_notes(LINES["restarted"], timeout=130)

    assert await agent_room.posted() == [GREETING, LINES["background"], LINES["restarted"]]
