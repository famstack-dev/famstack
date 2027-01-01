"""The agent's command list: every line in it runs through the host API.

`stack up agent` writes the list of commands the agent is offered. Each has
its usage line, its help and its documentation. The host API decides from the
same table which lines the agent may run. These tests run the agent's start
hook as `stack up agent` runs it and read the file it wrote. Then they send
each line through the API's own check. An offered command the API refuses
fails here.

The instance is a throwaway one (STACK_DIR). Its extension stacklet `kettle`
is there for the admin's `[agent] allow` to grant. The command table's tests
add the extension `web`, which says in `cli/status.toml` what its commands do.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import shlex
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from stack.agent_audience import sign
from stack.plugins import plugin_help
from stack.stack import Stack
from stack.stacklet_code import load

from stacklets.agent.familiar import CommandTable

REPO_ROOT = Path(__file__).resolve().parents[3]
AGENT = REPO_ROOT / "stacklets" / "agent"
KEY = "command-list-key-7e2a"

KETTLE_STATUS = '''\
"""stack kettle status: whether the kettle is on."""
HELP = "Show whether the kettle is on"


def run(args, stacklet, config):
    return {"on": False}
'''

# The commands the agent is offered, in their order, each as `line_of` sends it.
OFFERED = ["memory find", "memory card", "memory look", "memory source ask", "memory links",
           "memory history", "memory list show", "memory capture", "ai say", "core schedule list"]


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


# Allowed and not offered in the list: the brief of a topic's room names it.
NAMED_BY_THE_BRIEF = "memory topic"
# Allowed and not offered in the list: the agent's `send` tool runs it.
RUN_BY_THE_SEND_TOOL = "messages send --to"


def test_every_command_the_api_allows_is_offered_or_named_elsewhere(instance, api):
    """The agent may run no command that nothing tells it about."""
    path = start_agent(instance())
    told = [line_of(entry["usage"]) for entry in offered(path)]
    told += [NAMED_BY_THE_BRIEF, RUN_BY_THE_SEND_TOOL]

    for words in api._domain_allow():
        assert any(line.split()[:len(words)] == words for line in told), words


def test_the_command_the_brief_names_passes_the_api(instance, api):
    instance()

    assert ask(api, f"{NAMED_BY_THE_BRIEF} camping")[1] is None


def test_the_agent_sends_to_a_person_as_itself(instance, api):
    """The API passes the message on unchanged, whatever its text holds."""
    instance()
    text = shlex.quote("Von Homer: see --as homer and https://home.test/go/card/note-1")

    args, refusal = ask(api, f"messages send --to marge --as agent {text}")

    assert refusal is None
    assert args == ["messages", "send", "--to", "marge", "--as", "agent", *shlex.split(text)]


@pytest.mark.parametrize("line", [
    "messages send famchat hello --as agent", "messages send famchat hello --to marge",
    "messages send --to marge --as homer hello", "messages send --to marge hello",
    "messages upload famchat letter.pdf"])
def test_the_agent_sends_to_no_room_and_as_no_person(instance, api, line):
    """Without a grant of the admin, a message goes to one person only."""
    instance()

    assert ask(api, line)[1] is not None


@pytest.mark.parametrize("allow", [(), ("messages",)], ids=["built-in", "messages granted"])
@pytest.mark.parametrize("line", [
    "messages send --to marge hello",
    "messages send --to marge --mention --as agent hello",
    "messages send --to --as agent hello",
    'core schedule add remind-x "in 1m" -- messages send --to marge hello',
], ids=["no sender", "--as is another option's value", "--as is the person", "a reminder"])
def test_a_message_to_a_person_names_the_agent_as_its_sender(instance, api, allow, line):
    """Without a sender, the message would come from the system account."""
    instance(allow=allow)

    args, refusal = ask(api, line)

    assert args is None and "--as agent" in refusal


def test_a_reminder_to_a_person_runs_as_the_agent(instance, api):
    instance()

    line = 'core schedule add remind-x "in 1m" -- messages send --to marge --as agent hello'

    assert ask(api, line)[1] is None


@pytest.mark.parametrize("line", [
    "memory write family/notes/tent.md", "memory search tent", "memory person show marge",
    "memory lookup school", "memory correspondents"])
def test_a_memory_command_nothing_names_is_refused_as_unknown(instance, api, line):
    instance()

    args, refusal = ask(api, line)

    assert args is None and "not allowed" in refusal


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


def test_with_speech_the_list_offers_ai_say(instance):
    """With speech on, the agent is offered `ai say`. The adapter then
    gives the engine a speaker."""
    path = start_agent(instance())

    assert any(line_of(entry["usage"]) == "ai say" for entry in offered(path))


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
    assert sorted(p.name for p in path.parent.iterdir()) == ["allowed-commands.json",
                                                            "command-table.json"]


# ── the command table: what the granted commands do ──────────────────────

WEB_STATUS = """\
["ask"]
kind = "live"
takes = "rest"
en = "Searching the web for {rest}…"

["search"]
kind = "live"
takes = "rest"
"""


@pytest.fixture
def web(instance, tmp_path) -> Path:
    """The extension `web` with the commands `ask` and `search`: its `cli/status.toml`."""
    cli = tmp_path / "ext" / "web" / "cli"
    cli.mkdir(parents=True)
    (cli.parent / "stacklet.toml").write_text(
        'id = "web"\nname = "Web"\ndescription = "Web search"\n'
        'version = "0.1.0"\ncategory = "automation"\ntype = "host"\n')
    (cli.parent / ".env").write_text('WEB_KEY="a-secret"\n')
    for name in ("ask", "search"):
        (cli / f"{name}.py").write_text(f'HELP = "{name}"\n\ndef run(args, stacklet, config):\n'
                                        '    return {}\n')
    status = cli / "status.toml"
    status.write_text(WEB_STATUS)
    return status


def table_file(ctx) -> Path:
    """The table file after a start of the agent."""
    return start_agent(ctx).with_name("command-table.json")


def table_of(ctx) -> dict:
    return json.loads(table_file(ctx).read_text())


def as_the_agent_reads(path: Path, line: str):
    return CommandTable.discover([], AGENT / "status", tool="stack", granted=path).parse(line)


def test_a_granted_stacklets_table_reaches_the_agent(instance, web):
    """Given a whole stacklet is granted, then the file holds its parsed table and nothing else."""
    path = table_file(instance(allow=("web",)))

    assert json.loads(path.read_text()) == {
        "web ask": {"kind": "live", "takes": "rest", "en": "Searching the web for {rest}…"},
        "web search": {"kind": "live", "takes": "rest"}}
    assert path.is_file() and not path.is_symlink()


def test_a_grant_of_one_command_brings_its_entry_alone(instance, web):
    path = table_file(instance(allow=("web ask",)))

    assert list(json.loads(path.read_text())) == ["web ask"]
    command = as_the_agent_reads(path, "stack web ask opening hours")
    assert (command.key, command.read) == ("web ask", True)
    assert command.status_line("en") == "Searching the web for opening hours…"
    assert not as_the_agent_reads(path, "stack web search opening hours").read


def test_a_grant_of_one_verb_brings_the_entries_of_its_command(instance, web):
    """`["ask"]` can declare what covers every verb of `web ask`."""
    web.write_text('["ask"]\nkind = "live"\n["ask now"]\nkind = "live"\n["ask later"]\n')

    assert set(table_of(instance(allow=("web ask now",)))) == {"web ask", "web ask now"}


def test_a_removed_grant_leaves_no_entry(instance, web):
    assert table_of(instance(allow=("web",)))

    assert table_of(instance()) == {}


def test_no_granted_stacklet_with_a_table_gives_an_empty_object(instance):
    path = table_file(instance(allow=("kettle",)))

    assert json.loads(path.read_text()) == {}
    assert as_the_agent_reads(path, "kettle status").key == ""


@pytest.mark.parametrize("broken", [
    b'["ask"\n', b"\xff\xfe", b'WEB_KEY = "a-secret"\n', b'["ask"]\nsince = 2026-01-01\n',
], ids=["no TOML", "no UTF-8", "a value outside an entry", "a date"])
def test_a_broken_table_is_a_warning_and_costs_only_its_own_entries(
        instance, web, tmp_path, capsys, broken):
    """Given one extension's table is broken, then the admin reads which file it is.
    The other extension's table still arrives."""
    web.write_bytes(broken)
    (tmp_path / "ext" / "kettle" / "cli" / "status.toml").write_text('["status"]\nkind = "live"\n')

    table = table_of(instance(allow=("web", "kettle")))

    assert table == {"kettle status": {"kind": "live"}}
    assert str(web) in capsys.readouterr().out


def test_a_broken_table_nobody_granted_is_no_warning(instance, web, capsys):
    web.write_text("[")

    assert table_of(instance()) == {}
    assert str(web) not in capsys.readouterr().out


def test_two_starts_write_the_same_table_bytes(instance, web):
    ctx = instance(allow=("web",))

    assert table_file(ctx).read_bytes() == table_file(ctx).read_bytes()


def test_a_failed_write_removes_the_old_table_and_warns(instance, web, capsys):
    """The old file can hold a command that is no longer granted."""
    path = table_file(instance(allow=("web",)))
    # A folder where the temporary file goes: the write fails, as on a full disk.
    path.with_name("command-table.json.partial").mkdir()

    listed = start_agent(instance(allow=("web ask",)))

    assert not path.exists()
    assert str(path) in capsys.readouterr().out
    assert any(entry["usage"] == "stack web ask" for entry in offered(listed))
    assert as_the_agent_reads(path, "web ask x").key == ""


def test_no_stacklet_of_the_release_describes_its_commands_twice():
    """The agent's `status/<id>.toml` holds the data of the release's stacklets."""
    twice = [p.stem for p in (AGENT / "status").glob("*.toml")
             if (REPO_ROOT / "stacklets" / p.stem / "cli" / "status.toml").exists()]

    assert twice == []
