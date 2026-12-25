"""What the agent's vault tools promise: the commands they run actually work.

`test_agent_runtime_shims.py` proves the tools are registered with nanobot.
That is necessary and it is not enough. Both tools once shipped registered
and did not work. Every unit test stayed green, because nothing checked the
one thing that matters at runtime. The command line each tool builds has to
pass two gates it never sees.

  1. The agent's command table (`stack.agent.commands`), DOMAIN_ALLOW here.
     The agent reaches the CLI through a curated allowlist, because it is an
     LLM. `memory person` was missing from it. Every call came back
     "error: 'memory person' is not allowed".

  2. The memory CLI's own argument parser. `memory_search` passed
     `--backend mem0`, a flag that has never existed. Every search returned
     a usage error, and the agent retried it in a loop.

Both gates live in other components, which is why a stubbed nanobot could
not see either. These tests therefore drive the real tools and capture the
real argv. They give it to the real allowlist matcher and the real argparse
parsers. Nothing here restates what the tools do. The tests ask the
components that judge them.
"""

from __future__ import annotations

import asyncio
import types
import importlib
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

import pytest

from stack.agent.commands import BUILT_IN
from tests.memory.unit.instance import running_memory

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

# The words of the agent's built-in commands, as the API matches them.
DOMAIN_ALLOW = [list(words) for words, *_ in BUILT_IN]
MEMORY_DIR = REPO_ROOT / "stacklets" / "memory"

TOOL_MODULES = ("memory_tool", "person_tool", "history_tool", "list_tool", "calendar_tool",
                "sitecustomize")


# ── loading the real components under test ───────────────────────────

def _load_from_path(name: str, path: Path):
    """Import a module by file path.

    Neither component under test is importable the ordinary way:
    `famstack-api.py` has a hyphen in its name, and the client shim is an
    extensionless script. The explicit loader is what makes the second
    one work -- without it importlib cannot guess how to read a file with
    no `.py` suffix and hands back a spec with no loader at all.
    """
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def api():
    """The core API module that gates every command the agent runs."""
    return _load_from_path("famstack_api",
                           REPO_ROOT / "stacklets" / "core" / "famstack-api.py")


@pytest.fixture(scope="module")
def memory_cli():
    """The real memory CLI modules, for their real argparse parsers."""
    # Afresh, as `./stack memory <name>` loads them (`stack.stacklet_code`).
    from stack.stacklet_code import load
    return {name: load(MEMORY_DIR, MEMORY_DIR / "cli" / f"{name}.py")
            for name in ("search", "person", "list")}


@pytest.fixture
def vault_tools(monkeypatch, nanobot_stub):
    """The agent's tool classes, imported against a stub nanobot."""
    for name, module in nanobot_stub().items():
        monkeypatch.setitem(sys.modules, name, module)
    for name in TOOL_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)

    tools = {
        "memory_search": importlib.import_module("memory_tool").MemorySearchTool,
        "memory_person": importlib.import_module("person_tool").MemoryPersonTool,
        "memory_history": importlib.import_module("history_tool").MemoryHistoryTool,
        "list_edit": importlib.import_module("list_tool").ListEditTool,
        "calendar": importlib.import_module("calendar_tool").CalendarTool,
    }
    yield tools
    for name in TOOL_MODULES:
        sys.modules.pop(name, None)


def argv_of(tool_cls, **kwargs) -> list[str]:
    """Run a tool and return the command line it tried to execute.

    Captures at `create_subprocess_exec` so the argv asserted on is the
    argv the tool would really have run, not a restatement of it.
    """
    captured: list[str] = []

    class _Proc:
        returncode = 0

        async def communicate(self):
            return b"ok", b""

    async def _fake_exec(*args, **_kwargs):
        captured.extend(args)
        return _Proc()

    monkey = pytest.MonkeyPatch()
    monkey.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    try:
        asyncio.run(tool_cls().execute(**kwargs))
    finally:
        monkey.undo()
    return captured


# ── gate 0: every tool carries its parameters ────────────────────────

@pytest.mark.parametrize("tool_name", ["memory_search", "memory_person", "memory_history",
                                       "list_edit", "calendar"])
def test_every_tool_carries_its_own_parameters(vault_tools, tool_name):
    """A tool nanobot cannot instantiate is missing from the model's list.

    A helper class between `@tool_parameters(...)` and `ListEditTool`
    takes the schema: `list_edit` is then abstract, and the agent answers
    that it has no list tool.
    """
    assert "parameters_schema" in vars(vault_tools[tool_name])


# ── gate 1: the core API allowlist ───────────────────────────────────

@pytest.mark.parametrize("tool_name,kwargs", [
    ("memory_search", {"query": "Homer"}),
    ("memory_person", {"name": "homer"}),
    ("list_edit", {"list": "einkaufsliste", "op": "tick", "items": ["Milch"]}),
    ("calendar", {"op": "add", "what": "Elternabend", "day": "2026-11-12"}),
    ("calendar", {"op": "show"}),
])
def test_the_command_a_tool_runs_is_allowed_by_the_api(api, vault_tools,
                                                       tool_name, kwargs):
    """A tool the agent cannot actually invoke is worse than a missing one.

    Asserted with DOMAIN_ALLOW's own matching rule rather than a copy of
    it, so tightening that rule fails here instead of in production.
    """
    argv = argv_of(vault_tools[tool_name], **kwargs)

    assert argv[0] == "stack", "tools invoke the CLI through the client shim"
    args = argv[1:]
    permitted = any(args[:len(p)] == p for p in DOMAIN_ALLOW)

    assert permitted, (
        f"{tool_name} runs 'stack {' '.join(args[:2])}', which DOMAIN_ALLOW "
        f"rejects. Allowed: {[' '.join(p) for p in DOMAIN_ALLOW]}"
    )


def test_the_allowlist_stays_read_only(api):
    """The agent must never reach a command that changes the stack.

    DOMAIN_ALLOW is a security boundary, not a convenience list. Adding
    memory person to it is fine; adding memory sync or a lifecycle verb
    would hand an LLM write access to the instance.
    """
    forbidden = {"up", "down", "restart", "destroy", "setup", "sync",
                 "pull", "wiki", "ontology"}
    for path in DOMAIN_ALLOW:
        assert not forbidden & set(path), f"{path} reaches a mutating command"


def test_the_agent_cannot_add_a_person(api):
    """Who the family is stays the family's to declare, not the model's to decide."""
    args = ["memory", "person", "add", "Maggie Simpson", "--as", "marge"]
    assert not any(args[:len(p)] == p for p in DOMAIN_ALLOW)



@pytest.mark.parametrize("line", [
    "memory search tent --vault /Users",
    "memory search tent --vault=/Users",
    "memory person show homer --vault /tmp",
    "memory capture --file /etc/hosts --by homer",
    "memory capture --file=~/.ssh/id_ed25519 --by homer",
    # The lines below run for real if the check regresses, on a checkout
    # that may have secrets, so their paths do no harm when they do.
    "memory write family/notes.md --from /etc/hosts --by homer",
    "memory write family/notes.md --fr=/etc/hosts --by homer",
    "memory search tent --vau /no/such/dir",
    "photos import --source /no/such/dir",
    "messages upload family /etc/hosts",
])
def test_the_agent_cannot_point_a_command_at_a_path_on_the_host(api, line):
    """The API runs on the host, and what the agent sends is written by a
    model that reads email and web pages. An option that names a path would
    let it read, or file into the memory, any file on the Mac, so the line
    is refused before anything runs, with a status the agent can tell from
    an answer. The refusal names the path: "not allowed" alone is also what
    the allowlist says, and would pass for a command nobody allowed."""
    reply = api.handle_plaintext(line)
    assert "a path on the host" in reply
    assert reply.rstrip().endswith(f"{api.EXIT_MARKER} 126")


@pytest.mark.parametrize("command,before", [
    ("search", ["tent"]),
    ("person", ["show", "homer"]),
])
def test_every_spelling_the_parser_reads_as_the_vault_is_refused(
        api, memory_cli, command, before):
    """argparse accepts any unambiguous prefix of a long option, so `--vau`
    is `--vault` to these parsers. The real parser says which spellings it
    reads as the vault, and the API refuses every one of them."""
    parser = memory_cli[command]._parser()
    read_as_vault = []
    for n in range(3, len("--vault") + 1):
        for arg in (["--vault"[:n], "/no/such/dir"], [f"{'--vault'[:n]}=/no/such/dir"]):
            try:
                if parser.parse_args([*before, *arg]).vault == "/no/such/dir":
                    read_as_vault.append(arg)
            except SystemExit:
                pass
    assert read_as_vault, "the parser no longer takes --vault at all"
    for arg in read_as_vault:
        reply = api.handle_plaintext(" ".join(["memory", command, *before, *arg]))
        assert "a path on the host" in reply, f"{arg} reached the CLI"


def test_an_option_is_refused_only_where_it_names_a_path(api):
    """`--from` is a file on the host to `memory write` and an album to
    `photos album`. Refusing it everywhere would take moving photos between
    albums away from an admin who allowed the agent to do that."""
    reply = api.handle_plaintext("photos album move --from Summer --to Beach")
    assert "a path on the host" not in reply


def test_the_agent_can_speak_aloud_without_being_allowed_it(api):
    """Saying something aloud is one of the agent's own abilities, like a
    lookup: it works on an instance whose stack.toml allows nothing."""
    args = ["ai", "say", "Dinner is ready"]
    assert any(args[:len(p)] == p for p in DOMAIN_ALLOW)


@pytest.mark.parametrize("command", ["switch", "download", "models"])
def test_speaking_does_not_open_the_rest_of_the_ai_stacklet(api, command):
    """`ai switch` rewrites the AI setup and `ai download` fills the disk;
    speaking must not hand the model either."""
    args = ["ai", command]
    assert not any(args[:len(p)] == p for p in DOMAIN_ALLOW)

# ── gate 2: the memory CLI's real parser ─────────────────────────────

def first_command(argv: list[str]) -> list[str]:
    """The first command line of what `argv_of` captured.

    A create that names items runs a second command to add them, and
    `argv_of` captures every line, so a check of one command's flags
    reads up to the next `stack`.
    """
    rest = argv[1:]
    return argv[:1] + (rest[:rest.index("stack")] if "stack" in rest else rest)


@pytest.mark.parametrize("tool_name,command,kwargs", [
    ("memory_search", "search",
     {"query": "Homer", "limit": 10, "person": "homer", "tag": "Insurance",
      "scope": "family"}),
    ("memory_person", "person", {"name": "homer"}),
    ("list_edit", "list",
     {"list": "einkaufsliste", "op": "add", "items": ["Joghurt", "Eier"],
      "section": "Milchprodukte & Eier", "people": ["Marge"], "due": "2026-10-14"}),
    ("list_edit", "list",
     {"list": "einkaufsliste", "op": "move", "items": ["Eier"], "to": "markt"}),
    ("list_edit", "list", {"op": "move", "items": ["Eier"], "to": "Milchprodukte & Eier"}),
    ("list_edit", "list", {"op": "move", "items": ["Eier"], "section": "Milchprodukte & Eier"}),
    ("list_edit", "list", {"list": "packliste", "op": "reset", "items": ["ignored"]}),
    ("list_edit", "list",
     {"op": "add", "items": ["Joghurt"], "topic": "einkaeufe-besorgungen"}),
    ("list_edit", "list",
     {"op": "create", "title": "Baumarkt", "items": ["Schrauben"]}),
    ("list_edit", "list", {"op": "tick", "items": ["Erlaubniszettel"]}),
    ("list_edit", "list", {"list": "baumarkt", "op": "delete", "items": ["ignored"]}),
    ("list_edit", "list", {"list": "baumarkt", "op": "delete", "confirmed": True}),
    ("list_edit", "list",
     {"list": "einkaufsliste", "op": "set", "topic": "einkauf"}),
    ("list_edit", "list",
     {"list": "einkaufsliste", "op": "set", "sections": ["Obst", "Milch"]}),
    ("list_edit", "list",
     {"list": "baumarkt", "op": "create", "title": "Baumarkt",
      "about": "Werkzeug und Material", "topic": "einkaeufe-besorgungen",
      "sections": ["Schrauben", "Farbe"], "items": ["ignored"]}),
    ("list_edit", "list", {"op": "create", "title": "Packliste", "kind": "checklist"}),
    ("list_edit", "list", {"list": "packliste", "op": "set", "kind": "todo"}),
    ("calendar", "list", {"op": "add", "what": "Treff am Bahnhof", "day": "2026-10-18",
                          "time": "10:30"}),
    ("calendar", "list", {"op": "show", "days": 2}),
    ("calendar", "list", {"op": "remove", "what": "Treff am Bahnhof"}),
])
def test_the_flags_a_tool_sends_are_flags_the_cli_accepts(
        memory_cli, vault_tools, tool_name, command, kwargs):
    """Every option the tool passes has to parse, including the optional ones.

    The optional arguments matter most: a flag only sent when the model
    fills in that parameter is one a hand test almost never exercises,
    which is how `--backend mem0` survived. Parsed by the CLI's own
    parser, so renaming a flag breaks this test rather than the agent.
    """
    argv = first_command(argv_of(vault_tools[tool_name], **kwargs))
    assert argv[1:3] == ["memory", command]

    cli = memory_cli[command]
    try:
        if command == "list":
            cli.parse(argv[3:], cli.KINDS, cli.has_json_marks)
        else:
            cli._parser().parse_args(argv[3:])
    except (SystemExit, ValueError) as refused:
        pytest.fail(f"{tool_name} builds `{' '.join(argv)}`, which "
                    f"`stack memory {command}` rejects ({refused})")


def test_a_move_naming_no_list_moves_the_item_on_its_list(memory_cli, vault_tools, tmp_path):
    """"Put the apples under fruit" names no list. The move the tool sends
    then finds the list holding the item, and the store's answer, which the
    tool relays, says where it went."""
    lists = memory_cli["list"]
    marge = {"family/people/marge.md": "---\ntype: person\ntitle: Marge Simpson\naccount: marge\n---\n"}
    with running_memory(tmp_path, marge) as store:
        lists.run(["create", "einkaufsliste", "--title", "Einkaufsliste",
                   "--section", "Obst & Gemüse", "--as", "marge"], None, store.config)
        lists.run(["add", "einkaufsliste", "Äpfel", "--as", "marge"], None, store.config)
        argv = argv_of(vault_tools["list_edit"], op="move", items=["Äpfel"], to="Obst & Gemüse")
        result = lists.run(argv[3:], None, store.config)
        text = store.text("family/lists/einkaufsliste.md")
    assert result["summary"] == "moved Äpfel to section Obst & Gemüse on Einkaufsliste"
    assert "\n## Obst & Gemüse\n- [ ] Äpfel\n" in text


def test_a_move_sends_the_section_it_is_given(vault_tools):
    """A model that names the section in `section` instead of `to` gets the
    same move: the store takes `--section` for a move within the list."""
    argv = argv_of(vault_tools["list_edit"], op="move", items=["Äpfel"], section="Obst & Gemüse")
    assert argv[3:7] == ["move", "Äpfel", "--section", "Obst & Gemüse"]


class TestTheCalendarTool:
    """The model hands over an appointment's parts; the store gets one fixed entry."""

    def test_the_time_goes_in_front_of_the_entry(self, vault_tools):
        argv = argv_of(vault_tools["calendar"], op="add", what="Treff am Bahnhof",
                       day="2026-10-18", time="9.30")
        assert argv[3:8] == ["add", "calendar", "09:30 Treff am Bahnhof", "--due", "2026-10-18"]

    def test_an_appointment_without_a_day_runs_nothing(self, vault_tools):
        argv = argv_of(vault_tools["calendar"], op="add", what="Elternabend")
        assert argv == []

    def test_a_time_that_is_not_a_time_runs_nothing(self, vault_tools):
        argv = argv_of(vault_tools["calendar"], op="add", what="Elternabend",
                       day="2026-11-12", time="abends")
        assert argv == []

    def test_show_without_a_span_is_the_week(self, vault_tools):
        assert argv_of(vault_tools["calendar"], op="show")[-2:] == ["--days", "7"]

    def test_the_tool_hands_a_reminder_to_the_scheduler(self, vault_tools):
        """Given the model reads the calendar tool, then its description and
        its `op` name the scheduler as where a reminder goes, because a small
        model follows the tool's own text more than the reminders skill."""
        tool = vault_tools["calendar"]
        op_text = tool.parameters_schema["op"].args[0]

        assert "stack core schedule" in tool().description
        assert "stack core schedule" in op_text


def test_an_unknown_flag_would_be_caught(memory_cli):
    """Guards the guard: prove the parser check can actually fail.

    Without this, a parser that silently swallowed unknown options would
    make the test above pass against the very bug it exists to catch.
    """
    parser = memory_cli["search"]._parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["Homer", "--backend", "mem0"])


def test_search_sends_no_backend_flag(vault_tools):
    """The specific regression: `--backend mem0` was never a real option.

    Pinned by name because the failure it caused was silent from the
    agent's side. Every search returned a usage error, the model read it
    as an empty result, and retried with different arguments instead of
    surfacing anything.
    """
    argv = argv_of(vault_tools["memory_search"], query="Homer")

    assert "--backend" not in argv


def test_a_search_with_only_keyword_sets_runs_each_set(vault_tools):
    """The schema offers `queries` without `query`, so a model sends it alone.

    Each keyword set runs as its own search. Before, the call failed on the
    missing `query` argument and the model lost a round to retrying it.
    """
    argv = argv_of(vault_tools["memory_search"],
                   queries=["Versicherung Auto", "Zahnarzt Lisa"])

    patterns = [argv[i + 3] for i, arg in enumerate(argv) if arg == "stack"]
    assert patterns == ["Versicherung|Auto", "Zahnarzt|Lisa"]


def test_a_search_with_no_keywords_says_what_to_send(vault_tools):
    """A call with neither `query` nor `queries` runs no search.

    The model gets an error that names both parameters, so its next call
    can carry keywords instead of repeating the empty one.
    """
    answer = asyncio.run(vault_tools["memory_search"]().execute(queries=[" "]))

    assert answer.startswith("Error:")
    assert "`query`" in answer and "`queries`" in answer
    assert argv_of(vault_tools["memory_search"]) == []


REFUSED = (b"  \xe2\x9c\x97  Partyliste still has 2 open items: Luftballons; Girlanden. "
           b"Delete it with them: add --yes\n")


def said(turn: str, *, by: str = "homer", room: str = "matrix:!kitchen"):
    """nanobot's request context for a message `by` someone in `room`."""
    return types.SimpleNamespace(turn_id=turn, sender_id=f"@{by}:simpson", session_key=room,
                                 chat_id=room.split(":", 1)[-1])


def deletes(tool_cls, turns, monkeypatch) -> list[bool]:
    """Run delete calls turn by turn; for each, whether `--yes` was sent.

    `turns` holds (turn id or request, confirmed, what the store answers).
    A bare turn id is a message from Homer in the kitchen. The store's
    answer is fed back to the tool as the CLI's output, as in a running agent.
    """
    import sys as _sys

    context = _sys.modules["nanobot.agent.tools.context"]
    sent: list[bool] = []
    tool = tool_cls()
    for turn, confirmed, answer in turns:
        request = said(turn) if isinstance(turn, str) else turn
        monkeypatch.setattr(context, "current_request_context", lambda request=request: request)

        class _Proc:
            returncode = 1 if answer == REFUSED else 0

            async def communicate(self, answer=answer):
                return answer, b""

        async def _fake_exec(*args, **_kwargs):
            sent.append("--yes" in args)
            return _Proc()

        monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
        asyncio.run(tool.execute(op="delete", list="partyliste", confirmed=confirmed))
    return sent


def test_a_list_with_open_items_is_deleted_only_after_the_person_said_yes(vault_tools, monkeypatch):
    """The model cannot confirm for the person.

    After the store refuses a delete because of open items, a model can
    send `confirmed` itself in the same turn, and the list would go
    without anyone being asked. A yes counts only in a later
    message than the refusal.
    """
    sent = deletes(vault_tools["list_edit"], [
        ("turn-1", None, REFUSED),        # "delete the party list"
        ("turn-1", True, REFUSED),        # the model confirming on its own
        ("turn-2", True, b"deleted the list Partyliste (by homer)"),   # "Ja, die können weg."
    ], monkeypatch)
    assert sent == [False, False, True]


def test_a_refused_delete_tells_the_model_to_ask_naming_what_is_open(vault_tools, monkeypatch):
    import sys as _sys
    monkeypatch.setattr(_sys.modules["nanobot.agent.tools.context"], "current_request_context",
                        lambda: said("turn-1"))
    answer = result_of(vault_tools["list_edit"], returncode=1, stdout=REFUSED,
                       op="delete", list="partyliste")
    assert answer.startswith("Not deleted: Partyliste still has 2 open items: Luftballons; "
                             "Girlanden. Ask the person whether these go too")
    assert "--yes" not in answer


def test_only_the_person_who_was_told_can_say_yes(vault_tools, monkeypatch):
    sent = deletes(vault_tools["list_edit"], [
        (said("turn-1", by="homer"), None, REFUSED),
        (said("turn-2", by="bart"), True, REFUSED),
    ], monkeypatch)
    assert sent == [False, False]


def test_a_yes_in_another_room_confirms_nothing(vault_tools, monkeypatch):
    sent = deletes(vault_tools["list_edit"], [
        (said("turn-1", room="matrix:!kitchen"), None, REFUSED),
        (said("turn-2", room="matrix:!garage"), True, REFUSED),
    ], monkeypatch)
    assert sent == [False, False]


def test_a_list_change_is_committed_as_whoever_sent_the_message(vault_tools, monkeypatch):
    """Two rooms answered at once each commit as their own sender.

    The sender used to be a module global set by the latest briefing, so
    a briefing for Bart's message could put his name on Homer's change.
    """
    import sys as _sys
    monkeypatch.setattr(_sys.modules["nanobot.agent.tools.context"], "current_request_context",
                        lambda: said("turn-1", by="marge"))
    argv = argv_of(vault_tools["list_edit"], op="add", list="einkaufsliste", items=["Eier"])
    assert argv[argv.index("--as") + 1] == "marge"


def test_a_yes_without_a_refusal_before_it_deletes_nothing_open(vault_tools, monkeypatch):
    sent = deletes(vault_tools["list_edit"], [("turn-1", True, REFUSED)], monkeypatch)
    assert sent == [False]


def test_only_a_real_yes_counts(vault_tools, monkeypatch):
    """nanobot casts "true"/"false" but passes any other string through."""
    sent = deletes(vault_tools["list_edit"], [
        ("turn-1", None, REFUSED), ("turn-2", "maybe", REFUSED)], monkeypatch)
    assert sent == [False, False]


def result_of(tool_cls, *, returncode: int, stdout: bytes = b"",
              stderr: bytes = b"", **kwargs) -> str:
    """What a tool returns to the model for a given CLI outcome.

    The sibling of `argv_of`: that one asks what went out, this one asks
    what comes back. Both intercept at `create_subprocess_exec`, the
    tool's real call site.
    """
    class _Proc:
        pass

    proc = _Proc()
    proc.returncode = returncode

    async def _communicate():
        return stdout, stderr

    proc.communicate = _communicate

    async def _fake_exec(*_args, **_kwargs):
        return proc

    monkey = pytest.MonkeyPatch()
    monkey.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    try:
        return asyncio.run(tool_cls().execute(**kwargs))
    finally:
        monkey.undo()


class TestNothingFoundIsAnAnswer:
    """`stack memory search` documents exit 1 as "no results" -- an
    outcome, not a failure (exit 2 is bad arguments, 3 a broken backend).

    The distinction only started mattering when the shim began reporting
    real exit codes at all; before that everything arrived as 0. Reading
    "no results" as "the search broke" is the same shape of bug as the
    one that caused the loop: the model is told something went wrong,
    so it tries again instead of saying it found nothing.
    """

    def test_no_results_reads_as_no_results(self, vault_tools):
        answer = result_of(vault_tools["memory_search"],
                           returncode=1, stdout=b"", query="school run")

        assert "error" not in answer.lower(), answer
        assert "no memory results" in answer.lower()

    def test_the_status_decides_and_not_the_placeholder_text(self, vault_tools):
        """An empty search comes back from the host API as its generic
        "(no output)" filler. Passed through, that reads to the model like
        something went wrong rather than like an answer -- and an ambiguous
        non-answer is what it responds to by asking again."""
        answer = result_of(vault_tools["memory_search"], returncode=1,
                           stdout=b"(no output)\n", query="school run")

        assert answer == "(no memory results)"

    def test_a_broken_search_still_reads_as_broken(self, vault_tools):
        """The other half of the contract: exit 2 and up are real
        failures and must not be dressed up as an empty result."""
        answer = result_of(vault_tools["memory_search"], returncode=2,
                           stderr=b"unrecognized arguments: --backend",
                           query="school run")

        assert "error" in answer.lower()
        assert "--backend" in answer

    def test_results_are_passed_through_verbatim(self, vault_tools):
        block = b"2026-08-03 [Marge] family/camping/notes/packliste.md\n  Packliste\n"
        answer = result_of(vault_tools["memory_search"],
                           returncode=0, stdout=block, query="camping")

        assert answer.startswith(block.decode().strip() + "\n\n")

    def test_results_end_with_how_to_open_one(self, vault_tools):
        """The paths are cards in the memory, not files on the agent's
        disk. Said next to the paths, the model reads it at the moment it
        picks its next tool, not only in a skill it read long before."""
        block = b"2026-08-03 [Marge] family/camping/notes/packliste.md\n  Packliste\n"
        answer = result_of(vault_tools["memory_search"],
                           returncode=0, stdout=block, query="camping")

        last = answer.splitlines()[-1]
        assert "stack memory card <path>" in last
        assert "read_file" in last

    def test_several_searches_say_it_once(self, vault_tools):
        block = b"2026-08-03 [Marge] family/camping/notes/packliste.md\n  Packliste\n"
        answer = result_of(vault_tools["memory_search"], returncode=0, stdout=block,
                           queries=["camping", "packliste"])

        assert answer.count("stack memory card <path>") == 1


class TestEverySearchIsLogged:
    """Each search leaves its query and ranked result paths in the log.

    The agent log records the tool call but not what came back, so a
    search that missed the page could not be told apart from a model
    that ignored it. The log names paths and matched keywords only,
    never the excerpt, so page text stays out of it.
    """

    RESULTS = (
        b"2026-06-30 [Homer] family/diary/2026/06.md\n"
        b"  Tagebuch Juni\n"
        b"  \xe2\x80\xa6Bart hat heute sein Seepferdchen geschafft.\xe2\x80\xa6\n"
        b"  matches: Seepferdchen, Bart\n"
        b"\n"
        b"2026-09-17 [Homer] family/notes/garten.md\n"
        b"  Garten\n"
        b"  \xe2\x80\xa6Bart war heute im Garten.\xe2\x80\xa6\n"
        b"  matches: Bart\n"
    )

    def test_the_query_and_ranked_paths_are_logged(self, vault_tools, capsys):
        result_of(vault_tools["memory_search"], returncode=0,
                  stdout=self.RESULTS, query="Bart Seepferdchen")
        log = capsys.readouterr().err

        assert "query='Bart Seepferdchen'" in log
        assert "pattern='Bart|Seepferdchen'" in log
        assert "-> 2 results" in log
        first = log.index("1. family/diary/2026/06.md")
        second = log.index("2. family/notes/garten.md")
        assert first < second
        assert "matches: Seepferdchen, Bart" in log

    def test_page_text_stays_out_of_the_log(self, vault_tools, capsys):
        result_of(vault_tools["memory_search"], returncode=0,
                  stdout=self.RESULTS, query="Bart Seepferdchen")
        log = capsys.readouterr().err

        assert "Seepferdchen geschafft" not in log
        assert "Tagebuch Juni" not in log

    def test_no_results_are_logged_as_such(self, vault_tools, capsys):
        result_of(vault_tools["memory_search"], returncode=1,
                  stdout=b"", query="school run")

        assert "-> 0 results" in capsys.readouterr().err

    def test_a_failure_is_logged_with_its_exit_code(self, vault_tools, capsys):
        result_of(vault_tools["memory_search"], returncode=2,
                  stderr=b"unrecognized arguments", query="school run")

        assert "-> error exit 2" in capsys.readouterr().err


class TestResultsAreCapped:
    """A tool result is prompt the model has to read before its next step.

    On the local model each 1k tokens of tool output costs 5-7 s of
    prefill. The model asked for 20 search hits and 30 history entries;
    the hits past the first handful matched only a year and were noise.
    """

    def test_search_asks_for_at_most_eight_hits(self, vault_tools):
        argv = argv_of(vault_tools["memory_search"], query="Bart Seepferdchen", limit=20)

        assert argv[argv.index("--limit") + 1] == "8"

    def test_a_smaller_search_limit_is_kept(self, vault_tools):
        argv = argv_of(vault_tools["memory_search"], query="Bart Seepferdchen", limit=3)

        assert argv[argv.index("--limit") + 1] == "3"

    def test_history_asks_for_at_most_ten_changes(self, vault_tools):
        argv = argv_of(vault_tools["memory_history"], since="2026-04-01", limit=30)

        assert argv[argv.index("--limit") + 1] == "10"


def test_naming_a_person_does_not_hide_pages_that_do_not_list_them(
        memory_cli, vault_tools, tmp_path, capsys):
    """The model passes the person a question is about; that must not
    filter out the answer.

    A diary entry about a child is written by a parent, so its
    `persons:` lists the parent. Sent as `--person`, the child's name
    hides that entry from a question about the child.
    """
    vault = tmp_path / "vault"
    page = vault / "family" / "diary" / "2026" / "06.md"
    page.parent.mkdir(parents=True)
    page.write_text(
        "---\ntitle: Tagebuch Juni\ndate: 2026-06-30\npersons:\n  - Homer\n---\n\n"
        "Bart hat heute sein Seepferdchen geschafft.\n", encoding="utf-8")

    argv = argv_of(vault_tools["memory_search"], query="Seepferdchen", person="bart")
    try:
        memory_cli["search"].run(
            argv[3:] + ["--vault", str(vault), "--no-refresh"], None, None)
    except SystemExit as exit_:
        pytest.fail(f"search found nothing (exit {exit_.code}) for `{' '.join(argv)}`")

    assert "family/diary/2026/06.md" in capsys.readouterr().out


# ── gate 3: the transport between the tool and the CLI ───────────────
#
# The two gates above both read argv straight out of the tool. Nothing
# the agent runs reaches the CLI that way: it goes over a socket as one
# line of text and is rebuilt on the other side. That hop was untested,
# and it was losing every argument boundary.


@pytest.fixture(scope="module")
def shim():
    """The container-side `stack` shim, the agent's only route to the CLI."""
    return _load_from_path("stack_client_shim",
                           REPO_ROOT / "stacklets" / "agent" / "client" / "stack")


class TestArgvSurvivesTheWire:
    """The shim encodes argv as one line; `handle_plaintext` rebuilds it
    with `shlex.split`. If the two disagree about quoting, the CLI runs a
    different command than the tool asked for -- and the tool cannot tell,
    because it never sees the argv that actually ran.
    """

    def test_a_multi_word_argument_arrives_as_one_argument(self, shim):
        """The regression, in one line.

        `memory search "school run"` arrived as four words. argparse
        rejected `run` as a stray positional, so the agent's main
        retrieval tool failed on every query longer than one word --
        which is nearly every real question a family asks.
        """
        import shlex
        argv = ["memory", "search", "school run", "--limit", "10"]

        assert shlex.split(shim.wire_line(argv)) == argv

    @pytest.mark.parametrize("argument", [
        "school run",
        "when does the car insurance renew?",
        "Marge's dentist",
        'he said "no"',
        "back\\slash",
        "a  double  space",
        "--not-a-flag",
        "",
    ])
    def test_anything_a_family_might_type_survives(self, shim, argument):
        """The query is free text a person typed, so the encoding has to
        hold for apostrophes, quotes, question marks and empty strings --
        not just for the tidy identifiers a hand test reaches for."""
        import shlex
        argv = ["memory", "search", argument]

        assert shlex.split(shim.wire_line(argv)) == argv

    def test_the_real_tool_argv_survives_it(self, api, shim, vault_tools):
        """End to end: what the tool builds is what the CLI would run.

        Uses a multi-word query on purpose. Every fixture in this file
        used to search for "Homer", which is exactly why a bug that only
        bites on a space lived through all of them.
        """
        import shlex
        argv = argv_of(vault_tools["memory_search"],
                       query="when is the school run", limit=10)

        rebuilt = shlex.split(shim.wire_line(argv[1:]))

        assert rebuilt == argv[1:]
        assert any(rebuilt[:len(p)] == p for p in DOMAIN_ALLOW)


class TestFailureIsVisibleToTheCaller:
    """A command that failed must not look like one that worked.

    This is what turned a one-argument bug into a hang: the shim always
    exited 0, so `memory_search` read argparse's usage text as search
    results, returned it to the model as an answer, and the model called
    the identical tool again. It was still doing that five minutes later.
    """

    def test_a_failed_command_reports_its_status(self, api, shim):
        reply = api._with_exit("stack memory search: error: unrecognized\n", 2)
        text, code = shim.split_exit_code(reply)

        assert code == 2
        assert "unrecognized" in text
        assert api.EXIT_MARKER not in text, "protocol noise must not reach the model"

    def test_a_successful_command_is_untouched(self, api, shim):
        """Success has to stay byte-identical, or every reply grows a line."""
        reply = api._with_exit("#1  vault/homer/about.md  score=0.82\n", 0)

        assert reply == "#1  vault/homer/about.md  score=0.82\n"
        assert shim.split_exit_code(reply) == (reply, 0)

    def test_a_refusal_is_a_failure_too(self, api, shim):
        """A denied command used to come back as ordinary output. The
        model cannot act on a refusal it cannot recognise as one."""
        _, code = shim.split_exit_code(api.handle_plaintext("up memory"))

        assert code != 0

    def test_output_that_looks_like_the_marker_is_not_mistaken_for_one(self, shim):
        # A vault note quoting the marker must not silently set an exit code.
        body = "the log said stack-exit: 3 and then stopped\n"

        assert shim.split_exit_code(body) == (body, 0)


# ── the vault root a profile actually lives in ───────────────────────

def test_person_reads_generated_profiles(memory_cli, tmp_path):
    """`about.md` pages are generated, and generation writes to the brain.

    memory is source-only. The installer purges generated pages from it
    ("purged 1 generated source page(s)"), so a person page can only ever
    be found in the brain projection. Reading the source vault alone
    meant the command returned "no profile" for every family member who
    had one.
    """
    brain = tmp_path / "memory" / "brain"
    (brain / "homer").mkdir(parents=True)
    (brain / "homer" / "about.md").write_text(
        "---\ntitle: Homer\nslug: homer\ncanonical: Homer\n---\n\n"
        "# Homer\n\nSafety Inspector, Sector 7-G.\n", encoding="utf-8")

    result = memory_cli["person"].run(
        ["show", "homer", "--no-refresh"], None, {"data_dir": str(tmp_path)})

    assert result.get("path") == "homer/about.md", (
        f"expected the generated profile, got {result}"
    )


def test_a_hand_written_source_page_wins(memory_cli, tmp_path, capsys):
    """Source beats projection when a household curates a page by hand.

    The brain is rebuildable output; memory is what a family actually
    wrote. If both hold a page for the same person, the curated one is
    the answer. Both files sit at the same relative path, so the printed
    body is the only thing that can prove which one was read.
    """
    vault = tmp_path / "memory" / "vault"
    brain = tmp_path / "memory" / "brain"
    for root, marker in ((vault, "hand written"), (brain, "generated")):
        (root / "homer").mkdir(parents=True)
        (root / "homer" / "about.md").write_text(
            f"---\ntitle: Homer\nslug: homer\ncanonical: Homer\n---\n\n"
            f"# Homer\n\n{marker}\n", encoding="utf-8")

    result = memory_cli["person"].run(
        ["show", "homer", "--no-refresh"], None, {"data_dir": str(tmp_path)})

    assert result.get("ok") is True
    assert "hand written" in capsys.readouterr().out


def test_missing_person_still_reports_cleanly(memory_cli, tmp_path):
    """No profile anywhere is a clean error, not a crash."""
    (tmp_path / "memory" / "brain").mkdir(parents=True)

    result = memory_cli["person"].run(
        ["show", "nobody", "--no-refresh"], None, {"data_dir": str(tmp_path)})

    assert result["error"].startswith("no profile for person 'nobody'")


