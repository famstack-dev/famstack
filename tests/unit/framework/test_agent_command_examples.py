"""The agent's prompt teaches each built-in command with a worked example.

An example is what a person writes and the calls that answer it. The host
writes it into the agent's list file. The adapter puts it into the shared
prompt, in place of the command's documentation. A command the admin allowed
has no example, therefore the prompt keeps its documentation.

The list file is written by `write_command_list` on a throwaway instance with
the extension stacklet `kettle`. The prompt is the one the engine builds from
that file and Stacky's profile.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import shlex
import time
from pathlib import Path

import pytest

from stack.agent.commands import commands_for_agent, write_command_list
from stack.agent_audience import sign
from stack.plugins import plugin_help
from stack.stack import Stack
from stacklets.agent.bot.command_list import OfferedCommands
from stacklets.agent.familiar import Settings
from stacklets.agent.familiar.agent.shared_prompt import rules_of
from stacklets.agent.familiar.toolbox import CommandTable, Skills, command_argv

REPO_ROOT = Path(__file__).resolve().parents[3]
STACKLETS = REPO_ROOT / "stacklets"
STACKY = STACKLETS / "agent" / "profiles" / "stacky"
KEY = "command-examples-key-51c0"
KETTLE_DOC = "stack kettle status: whether the kettle is on."


@pytest.fixture
def stack_with(tmp_path):
    """Returns a function that gives the stack for an `[ai]` section and an `[agent] allow`."""
    kettle = tmp_path / "ext" / "kettle"
    (kettle / "cli").mkdir(parents=True)
    (kettle / "stacklet.toml").write_text(
        'id = "kettle"\nname = "Kettle"\ndescription = "The kitchen kettle"\n'
        'version = "0.1.0"\ncategory = "automation"\ntype = "host"\n')
    (kettle / "cli" / "status.py").write_text(
        f'"""{KETTLE_DOC}"""\nHELP = "Show whether the kettle is on"\n\n\n'
        'def run(args, stacklet, config):\n    return {"on": False}\n')

    def configure(*, ai: str = "", allow: str = "") -> Stack:
        (tmp_path / "stack.toml").write_text(
            f'[core]\ndata_dir = "{tmp_path / "data"}"\nextension_dirs = ["{tmp_path / "ext"}"]\n\n'
            f'[ai]\n{ai}\n\n[agent]\nallow = [{allow}]\n')
        return Stack(REPO_ROOT, tmp_path / "data", instance_dir=tmp_path)

    return configure


@pytest.fixture
def listed(tmp_path):
    """Returns a function that writes a stack's list file and gives its path."""
    def write(stack: Stack) -> Path:
        path = tmp_path / "bot" / "allowed-commands.json"
        write_command_list(stack, path)
        return path
    return write


def prompt_of(path: Path, records: Path) -> str:
    """The rules the engine sends to the model, from the list file at `path`."""
    settings = Settings(records=records, profile=STACKY, name="Stacky", tool="stack",
                        namespace="famstack", command_docs=OfferedCommands.read(path).docs)
    return rules_of(settings, Skills.discover([]))


def calls_in(example: str) -> list[list[str]]:
    """The argument lists an example gives, as the model would send them."""
    return [json.loads(found) for found in re.findall(r'\["[^\]]*\]', example)]


def test_every_offered_built_in_command_has_an_example_in_the_list(stack_with, listed):
    """Given a stack that speaks, then each entry carries an example and no documentation."""
    stack = stack_with()

    entries = json.loads(listed(stack).read_text())

    assert [e["usage"] for e in entries] == [r.usage for r in commands_for_agent(stack) if r.usage]
    assert [e["usage"] for e in entries if not calls_in(e["example"]) or e["doc"]] == []


def test_an_example_calls_its_own_command_and_no_gate_refuses_it(stack_with):
    """Given a row's example, then its calls start with the row's words and run as written.

    A call passes two gates: the engine's `command_argv`, then the host API.
    Homer asks, because no example names him. The engine drops an option that
    names the person who asks, and refuses one that names anyone else.
    `ai say` is the exception. Its example calls the engine's own `aloud`,
    because the engine refuses `ai say` and points to `aloud`.
    """
    path = REPO_ROOT / "stacklets" / "core" / "famstack-api.py"
    loader = importlib.machinery.SourceFileLoader("famstack_api_examples", str(path))
    spec = importlib.util.spec_from_file_location(loader.name, path, loader=loader)
    api = importlib.util.module_from_spec(spec)
    loader.exec_module(api)
    rows = commands_for_agent(stack_with())
    allowed = [list(row.words) for row in rows]
    table = CommandTable.discover([STACKLETS], STACKLETS / "agent" / "status", tool="stack")

    for row in rows:
        calls = calls_in(row.example)
        if row.words == ("ai", "say"):
            assert calls == [["aloud"]]
            continue
        for call in calls:
            line = shlex.join(call)
            assert command_argv(table.parse(line), person="homer",
                                actors=table.actor_options()) == call
            people = sign(["homer"], KEY, now=time.time())
            args, refusal = api.agent_command(f"audience {people} {line}", allowed, KEY)
            assert refusal is None, (call, refusal)
        assert not calls or tuple(calls[0][:len(row.words)]) == row.words


def test_the_prompt_shows_the_examples_and_no_built_in_documentation(stack_with, listed, tmp_path):
    """Given the built-in commands only, then the prompt has every example and no docstring."""
    stack = stack_with()

    prompt = prompt_of(listed(stack), tmp_path)

    for row in (row for row in commands_for_agent(stack) if row.usage):
        assert row.example in prompt
        _help, documentation = plugin_help(row.module)
        assert documentation.strip().splitlines()[0] not in prompt


def test_a_command_the_admin_allowed_keeps_its_documentation(stack_with, listed, tmp_path):
    """Given `[agent] allow = ["kettle"]`, then the prompt documents it, next to the examples."""
    stack = stack_with(allow='"kettle"')
    path = listed(stack)

    assert json.loads(path.read_text())[-1] == {
        "usage": "stack kettle status", "help": "Show whether the kettle is on",
        "example": "", "doc": KETTLE_DOC}
    prompt = prompt_of(path, tmp_path)
    assert f"### stack kettle status\n\n{KETTLE_DOC}" in prompt
    assert commands_for_agent(stack)[0].example in prompt


def test_a_command_that_is_not_offered_shows_no_example(stack_with, listed, tmp_path):
    """Given nothing speaks, then neither the list nor the prompt has the example of `ai say`."""
    spoken = next(row for row in commands_for_agent(stack_with()) if row.words == ("ai", "say"))

    path = listed(stack_with(ai="speech = false"))

    assert spoken.example and spoken.example not in prompt_of(path, tmp_path)
    assert not any(e["usage"].startswith("stack ai say") for e in json.loads(path.read_text()))


def test_the_profile_shows_messages_that_need_no_command():
    """Given Stacky's profile, then it has examples and none of them calls the `stack` tool."""
    _rules, examples = (STACKY / "AGENTS.md").read_text().split("\nEXAMPLES", 1)

    assert "->" in examples
    assert calls_in(examples) == []
