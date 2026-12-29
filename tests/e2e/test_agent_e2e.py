"""The family agent answers in Matrix, with a scripted model.

These tests pin the wiring between the containers: Synapse, the agent, the
core API and the memory. The OpenAI stub plays the model. What a
real model answers is not tested here.
"""

from __future__ import annotations


async def test_the_agent_answers_a_message_in_a_direct_room(agent_room, openai):
    """Given the agent in Homer's direct room.
    When Homer writes to it.
    Then the model's answer arrives there from the agent's account."""
    openai.agent_says("Hallo Homer.")

    await agent_room.homer_writes("Stacky, hallo")

    await agent_room.agent_answers("Hallo Homer.")


async def test_the_agent_runs_the_command_its_model_calls(agent_room, openai, test_stack, scope):
    """Given a list in the family's memory.
    When the model calls `stack` with `memory list show`.
    Then its next request holds the command's output as the call's result."""
    slug, title = scope.tag("camping"), f"Camping {scope.uid}"
    created = test_stack.run("memory", "list", "create", slug, "--title", title, "--as", "homer")
    assert "error" not in created and created.get("ok", True), created
    scope.on_cleanup.append(lambda _: test_stack.run(
        "memory", "list", "delete", slug, "--yes", "--as", "homer"))
    openai.agent_calls(("stack", {"command": "memory list show"}))
    openai.agent_says("Eine Liste: Camping.")

    await agent_room.homer_writes("Stacky, welche Listen haben wir?")
    await agent_room.agent_answers("Eine Liste: Camping.")

    _, after_the_call = openai.agent_requests
    call, result = after_the_call["messages"][-2:]
    assert result["role"] == "tool"
    assert result["tool_call_id"] == call["tool_calls"][0]["id"]
    assert f"{slug}: {title}" in result["content"]
