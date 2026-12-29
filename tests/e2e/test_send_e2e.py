"""The agent sends a note to a family member, across the containers.

The scripted model calls the `send` tool in Homer's direct room. The core API
runs `stack messages send` as the agent, and Synapse delivers the note to
Marge's direct room. Each test reads what the agent posted in her room. Whom
a real model writes to is not tested here.
"""

from __future__ import annotations

import subprocess

import pytest

from tests.e2e.conftest import (
    FORGEJO_DOCS_OWNER,
    FORGEJO_DOCS_REPO,
    GREETING,
    AgentRoom,
    matrix_client,
    open_agent_room,
)
from tests.e2e.matrix import matrix_call

MARGES_CARD = "family/people/marge.md"

# Runs its arguments as one command line of the agent, from the agent's
# container and with the token that the API knows it by.
AS_THE_AGENT = """
import asyncio, sys
from stacklets.agent.bot.stack_api import StackAPI, container_token
output, code = asyncio.run(StackAPI(token=container_token).run(sys.argv[1:]))
print(output)
sys.exit(code)
"""


@pytest.fixture
async def marges_room(agent, openai, matrix):
    """Marge's new direct room with the agent. A note to her goes to the room used last."""
    async with matrix_client(matrix["marge"]) as marge:
        yield await open_agent_room(marge, agent, openai)


@pytest.fixture
def shared_name(agent, test_stack, code, scope, tmp_path) -> tuple[str, str]:
    """A name that fits Marge and a second person, and that person's first name.

    The name holds the test's id. If a cleanup fails, "Marge" thus still
    means one person for the other tests."""
    name, other = f"Mama-{scope.uid}", f"Jacqueline-{scope.uid}"
    added = _memory(test_stack, "person", "add", f"{other} Bouvier", "--id", scope.tag("jacqueline"),
                    "--alias", name, "--as", "homer")
    scope.on_cleanup.append(lambda _: _remove_file(code, test_stack, added["path"]))

    before = code.get_file(FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO, MARGES_CARD)["content"]
    _write_marges_card(test_stack, tmp_path, before.replace(
        "account: marge\n", f"account: marge\naliases: [{name}]\n", 1))
    scope.on_cleanup.append(lambda _: _write_marges_card(test_stack, tmp_path, before))
    return name, other


def _write_marges_card(test_stack, tmp_path, text: str) -> None:
    file = tmp_path / "marge.md"
    file.write_text(text, encoding="utf-8")
    _memory(test_stack, "write", MARGES_CARD, "--by", "homer", "--from", str(file))


def _memory(test_stack, *args: str) -> dict:
    """The answer of `./stack memory <args>`, which must work."""
    answer = test_stack.run("memory", *args, "--json")
    assert "error" not in answer and answer.get("ok", True), answer
    return answer


def _remove_file(code, test_stack, path: str) -> None:
    """Delete a file of the memory in Forgejo, and have the curator read that at once."""
    code.delete_file(FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO, path, f"chore: test cleanup {path}")
    _memory(test_stack, "pull")


async def _posted_by_the_agent(room: AgentRoom) -> list[str]:
    """Every message of the agent in `room`, the oldest first."""
    page = await matrix_call("read the room", room.person.room_messages(room.room_id, limit=50))
    return [event.body for event in reversed(page.chunk)
            if event.sender == room.agent and hasattr(event, "body")]


async def test_a_note_with_a_link_reaches_marges_room_and_names_homer(
        agent_room, marges_room, openai, test_stack):
    """Given Homer and Marge, each with a direct room with the agent.
    When Homer asks, and the model opens a card and sends its link to Marge.
    Then her room gets the text and the link from the agent, with Homer's name."""
    card = "person-homer"
    shown = test_stack.run("memory", "card", card)["_stdout"]
    link = next(line.removeprefix("open: ") for line in shown.splitlines() if line.startswith("open: "))
    text = f"Dinner is at seven, see {link}"
    openai.agent_calls(("stack", {"command": f"memory card {card}"}))
    openai.agent_calls(("send", {"to": "marge", "text": text}))
    openai.agent_says("I told Marge.")

    await agent_room.homer_writes("Please tell Marge that dinner is at seven, with the link to my card")

    note = await marges_room.agent_answers_with("Homer", text)
    await agent_room.agent_answers_with("I told Marge.")
    assert await _posted_by_the_agent(marges_room) == [GREETING, note]


async def test_a_name_of_two_people_sends_nothing_and_asks_who_is_meant(
        agent_room, marges_room, openai, shared_name):
    """Given a name that Marge shares with a second person.
    When the model sends a note to that name.
    Then Homer's room reads a question with both names, and Marge gets no note."""
    name, other = shared_name
    openai.agent_calls(("send", {"to": name, "text": "Dinner is ready"}))

    await agent_room.homer_writes(f"Please tell {name} that dinner is ready")

    question = await agent_room.agent_answers_with("Marge", other)
    assert question.endswith("?")
    assert await _posted_by_the_agent(marges_room) == [GREETING]


async def test_the_api_refuses_a_note_that_does_not_name_the_agent(marges_room):
    """Given the agent's own access to the core API.
    When a `messages send --to marge` line comes without `--as agent`.
    Then the API refuses it and says what is missing, and Marge gets no note.

    The test asks the API from the agent's container, because its
    `stack` tool refuses each `--to` line of a chat before the API sees it."""
    asked = subprocess.run(
        ["docker", "exec", "stack-agent", "python", "-c", AS_THE_AGENT,
         "messages", "send", "--to", "marge", "Dinner is ready"],
        capture_output=True, text=True, timeout=60)

    assert asked.returncode == 126, asked
    assert "--as agent" in asked.stdout, asked
    assert await _posted_by_the_agent(marges_room) == [GREETING]
