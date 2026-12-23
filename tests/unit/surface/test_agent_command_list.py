"""The agent's command list: every line in it runs through the host API.

`stack up agent` writes the list of commands the agent is offered. Each has
its usage line, its help and its documentation. The host API decides from the
same table which lines the agent may run. These tests run the agent's start
hook as `stack up agent` runs it and read the file it wrote. Then they send
each line through the API's own check. An offered command the API refuses
fails here.

The instance is a throwaway one (STACK_DIR). Its extension stacklet `kettle`
is there for the admin's `[agent] allow` to grant.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from stack.agent_audience import sign
from stack.plugins import plugin_help
from stack.stack import Stack
from stack.stacklet_code import load

REPO_ROOT = Path(__file__).resolve().parents[3]
AGENT = REPO_ROOT / "stacklets" / "agent"
KEY = "command-list-key-7e2a"

KETTLE_STATUS = '''\
"""stack kettle status: whether the kettle is on."""
HELP = "Show whether the kettle is on"


def run(args, stacklet, config):
    return {"on": False}
'''

# The commands familiar offered, in its order, without `docs show`, each as
# `line_of` sends it.
OFFERED = ["memory find", "memory card", "memory links", "memory history", "memory list show",
           "memory capture", "ai say", "core schedule list"]


@pytest.fixture
def instance(tmp_path, monkeypatch):
    """A throwaway instance with the extension stacklet `kettle`.

    Returns a function that writes stack.toml (an `[ai]` section and the
    admin's `[agent] allow`) and gives the `ctx` of the agent's start hook.
    """
    kettle = tmp_path / "ext" / "kettle"
    (kettle / "cli").mkdir(parents=True)
    (kettle / "stacklet.toml").write_text(
        'id = "kettle"\nname = "Kettle"\ndescription = "The kitchen kettle"\n'
        'version = "0.1.0"\ncategory = "automation"\ntype = "host"\n')
    (kettle / "cli" / "status.py").write_text(KETTLE_STATUS)
    (tmp_path / ".stack").mkdir()
    monkeypatch.setenv("STACK_DIR", str(tmp_path))

    def configure(allow: tuple[str, ...] = (), ai: str = ""):
        listed = ", ".join(f'"{entry}"' for entry in allow)
        (tmp_path / "stack.toml").write_text(
            f'[core]\ndata_dir = "{tmp_path / "data"}"\n'
            f'extension_dirs = ["{tmp_path / "ext"}"]\n\n'
            f'[ai]\n{ai}\n\n[agent]\nallow = [{listed}]\n')
        stack = Stack(REPO_ROOT, tmp_path / "data", instance_dir=tmp_path)
        # No AI server: the hook stops after the list, which is all it needs here.
        return SimpleNamespace(stack=stack, env={
            "AGENT_DATA_DIR": str(tmp_path / "data" / "agent"), "AGENT_OPENAI_URL": ""})

    return configure


@pytest.fixture
def api():
    """The host API module, loaded by its path because its name has a hyphen."""
    path = REPO_ROOT / "stacklets" / "core" / "famstack-api.py"
    loader = importlib.machinery.SourceFileLoader("famstack_api_command_list", str(path))
    spec = importlib.util.spec_from_file_location(loader.name, path, loader=loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def start_agent(ctx) -> Path:
    """Run `stack up agent`'s start hook, and return the list file it wrote."""
    on_start = load(AGENT, AGENT / "hooks" / "on_start.py")
    with pytest.raises(RuntimeError, match="No AI server"):
        on_start.run(ctx)
    return Path(ctx.env["AGENT_DATA_DIR"]) / "bot" / "allowed-commands.json"


def offered(path: Path) -> list[dict]:
    return json.loads(path.read_text())


def line_of(usage: str) -> str:
    """A line the agent could send for `usage`: its command words, and the
    first choice where the usage names several (`list|remove` gives `list`)."""
    words = []
    for word in usage.split()[1:]:
        if "|" in word:
            words.append(word.split("|")[0])
            break
        if any(mark in word for mark in "<[\"."):
            break
        words.append(word)
    return " ".join(words)


def ask(api, line: str):
    """The API's verdict on `line`, sent from Bart's chat with a valid signature."""
    people = sign(["bart"], KEY, now=time.time())
    return api.agent_command(f"audience {people} {line}", api._domain_allow(), KEY)


# ── every offered line runs ───────────────────────────────────────────────

def test_every_line_in_the_list_passes_the_api(instance, api):
    """The API runs every line of the agent's list, a granted one included."""
    path = start_agent(instance(allow=("kettle",)))

    for entry in offered(path):
        args, refusal = ask(api, line_of(entry["usage"]))
        assert refusal is None, (entry["usage"], refusal)


def test_the_list_holds_familiars_commands_in_order_then_the_granted(instance):
    path = start_agent(instance(allow=("kettle",)))

    lines = [line_of(entry["usage"]) for entry in offered(path)]

    assert lines == [*OFFERED, "kettle status"]


def test_each_line_carries_the_help_and_documentation_of_its_command(instance):
    path = start_agent(instance(allow=("kettle",)))

    find, *_, kettle = offered(path)

    short, full = plugin_help(str(REPO_ROOT / "stacklets/memory/cli/find.py"))
    assert find == {"usage": find["usage"], "help": short, "doc": full}
    assert kettle == {"usage": "stack kettle status", "help": "Show whether the kettle is on",
                      "doc": "stack kettle status: whether the kettle is on."}


# ── what the list leaves out ──────────────────────────────────────────────

def test_docs_show_is_not_offered_and_stays_refused(instance, api):
    path = start_agent(instance())

    assert not any("docs show" in entry["usage"] for entry in offered(path))
    args, refusal = ask(api, "docs show 12 --content")
    assert args is None and "not allowed" in refusal


@pytest.mark.parametrize("ai", ["speech = false", 'provider = "none"'])
def test_without_speech_the_list_has_no_ai_say(instance, ai):
    """Given speech is off or no AI, then the agent is not offered `ai say`."""
    ctx = instance(ai=ai)
    path = start_agent(ctx)

    assert not any(line_of(entry["usage"]) == "ai say" for entry in offered(path))
    assert ctx.stack.env("agent")["AGENT_SPEECH_OFF"] == "true"


def test_with_speech_the_list_offers_ai_say(instance):
    """The agent's container reads the same rule as `AGENT_SPEECH_OFF`."""
    ctx = instance()
    path = start_agent(ctx)

    assert any(line_of(entry["usage"]) == "ai say" for entry in offered(path))
    assert ctx.stack.env("agent")["AGENT_SPEECH_OFF"] == ""


# ── the admin's grant ────────────────────────────────────────────────────

def test_a_grant_runs_at_once_and_is_offered_after_the_next_start(instance, api):
    """The API reads stack.toml on every request. The agent's start writes
    the list, which names a grant after the next `stack up agent`."""
    ctx = instance()
    path = start_agent(ctx)
    assert ask(api, "kettle status")[1] is not None

    instance(allow=("kettle",))

    assert ask(api, "kettle status")[1] is None
    assert "stack kettle status" not in path.read_text()
    start_agent(ctx)
    assert "stack kettle status" in path.read_text()


# ── the file itself ──────────────────────────────────────────────────────

def test_two_starts_of_an_unchanged_stack_write_the_same_bytes(instance):
    ctx = instance(allow=("kettle",))
    first = start_agent(ctx).read_bytes()

    second = start_agent(ctx).read_bytes()

    assert first == second


def test_the_start_replaces_a_list_of_pairs_whole(instance):
    """An older stack wrote `[usage, help]` pairs. The start writes the
    whole list over them and leaves no temporary file next to it."""
    ctx = instance()
    path = Path(ctx.env["AGENT_DATA_DIR"]) / "bot" / "allowed-commands.json"
    path.parent.mkdir(parents=True)
    path.write_text('[["stack kettle status", "Show whether the kettle is on"]]')

    start_agent(ctx)

    assert all(isinstance(entry, dict) for entry in offered(path))
    assert sorted(p.name for p in path.parent.iterdir()) == ["allowed-commands.json"]
