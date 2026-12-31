"""The agent's token for the family's lists, as `stack up` renders it.

The memory declares the secret and checks it. The agent sends it. Either
one can start first, on a fresh install and after an update.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from stack.stack import Stack
from stack.stacklet_code import load

REPO = Path(__file__).resolve().parents[3]
AGENT = REPO / "stacklets" / "agent"


@pytest.fixture
def stack(tmp_path) -> Stack:
    (tmp_path / "stack.toml").write_text(f'[core]\ndata_dir = "{tmp_path / "data"}"\n')
    return Stack(REPO, tmp_path / "data", instance_dir=tmp_path)


@pytest.mark.parametrize("first, second", [("agent", "memory"), ("memory", "agent")])
def test_the_agent_and_the_memory_hold_one_token_in_any_order_of_start(stack, first, second):
    token = stack.env(first)["LISTS_AGENT_TOKEN"]

    assert token and stack.env(second)["LISTS_AGENT_TOKEN"] == token
    assert stack.env(first)["LISTS_AGENT_TOKEN"] == token


def test_the_agent_never_gets_the_write_token(stack):
    stack.env("memory")
    write_token = stack.secrets.get("memory", "CARDS_WRITE_TOKEN")

    assert write_token and write_token not in stack.env("agent").values()


def test_an_agent_that_may_not_run_the_list_command_gets_no_token():
    """Its commands are then `memory find` alone, and nothing else in its settings changes."""
    render = load(AGENT, AGENT / "env.py").render
    env = {"LISTS_AGENT_TOKEN": "t", "AGENT_NAME": "Stacky"}

    assert render({}, env, granted=[("memory", "find")]) == {"LISTS_AGENT_TOKEN": "", "AGENT_NAME": "Stacky"}
    assert render({}, env, granted=[("memory", "list")]) == env
