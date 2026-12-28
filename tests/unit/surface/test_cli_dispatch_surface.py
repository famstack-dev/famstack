"""How `./stack` finds the command that a line names, and how it refuses one.

The tests cover help, an unknown command and a line without a command. They
cover `--json` when a file cannot be read, and a stacklet's own command.
`snapshot` and `rollback` are here because a package of their own answers
them. Each test runs on a small checkout (`small_checkout.py`).

What a snapshot and a rollback do is in `tests/unit/framework/test_snapshot_*`.
The refusal of a busy stacklet, exit code 75, is in
`test_one_run_per_stacklet.py`.
"""

from __future__ import annotations

import json
import re

import pytest

COMMAND = '''HELP = "Boil water"


def run(args, stacklet, config):
    if "--dry" in args:
        return {"error": "no water"}
    if "--loud" in args:
        print("it whistles")
    return {"ok": True, "cups": 2}
'''


@pytest.fixture
def boil(house):
    """The kettle has a command of its own: `./stack kettle boil`."""
    cli = house.root / "stacklets" / "kettle" / "cli"
    cli.mkdir()
    (cli / "boil.py").write_text(COMMAND)


# ── Help ─────────────────────────────────────────────────────────────────

EVERY_COMMAND = ("up", "down", "restart", "setup", "configure", "destroy", "list", "doctor",
                 "config", "family", "devices", "snapshot", "env", "logs", "errors", "host",
                 "update", "extensions", "app", "install", "uninstall", "init", "version")


@pytest.mark.parametrize("word, code", [("--help", 0), ("-h", 0), ("help", 1)])
def test_help_names_every_command_and_the_stacklets_own(house, boil, word, code):
    """`stack help` prints the same screen as `stack --help`. It exits 1,
    the flag exits 0."""
    ran = house.stack(word)

    listed = set(re.findall(r"^    (?:\x1b\[[0-9;]*m)?([a-z]+)", ran.out, re.MULTILINE))
    assert ran.code == code
    assert set(EVERY_COMMAND) | {"kettle"} <= listed
    assert "boil" in ran.out


# ── What is no command ───────────────────────────────────────────────────

@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["text", "json"])
def test_an_unknown_command_exits_2_and_lists_the_commands(house, flags):
    """The usage is on stderr with `--json` too, and stdout stays empty."""
    ran = house.stack("brew-tea", *flags)

    assert ran.code == 2
    assert ran.out == ""
    assert "brew-tea" in ran.err and "restart" in ran.err


def test_stack_dir_that_is_no_folder_is_named(house, monkeypatch, tmp_path):
    monkeypatch.setenv("STACK_DIR", str(tmp_path / "gone"))

    ran = house.stack("list")

    assert ran.code == 1
    assert "gone" in ran.err


# ── No command: the status ───────────────────────────────────────────────

def test_a_bare_stack_shows_the_status(house):
    ran = house.stack()

    assert ran.code == 0, ran.err
    assert "2/2 online" in ran.out


def test_a_bare_stack_as_json_is_the_status(house):
    bare, status = house.stack("--json").answer, house.stack("status", "--json").answer

    assert set(bare) == set(status)
    assert [(s["id"], s["online"]) for s in bare["stacklets"]] == [("kettle", True), ("toaster", True)]


def test_a_bare_stack_without_a_config_shows_the_help(house):
    """No installer starts, because without a terminal nobody can answer it."""
    (house.instance / "stack.toml").unlink()

    ran = house.stack()

    assert ran.code == 0
    assert "stack <command>" in ran.out


# ── --json when a file cannot be read ────────────────────────────────────

@pytest.mark.parametrize("file, argv", [
    ("stack.toml", ["list"]), ("stack.toml", ["down", "kettle"]),
    (".stack/secrets.toml", ["env", "toaster"]),
], ids=["config, list", "config, down", "secrets, env"])
def test_a_file_that_does_not_parse_is_the_answer(house, file, argv):
    """Given a broken stack.toml or secrets file, then a command that reads
    it exits 1 and names the file on stderr. With `--json` the message is
    also the answer on stdout. Nothing stops and the file stays as it is."""
    (house.instance / file).write_text("this is = = not toml")

    text, as_json = house.stack(*argv), house.stack(*argv, "--json")

    name = file.rpartition("/")[2]
    assert (text.code, text.out) == (1, "") and name in text.err
    assert as_json.code == 1 and name in as_json.err
    assert name in as_json.answer["error"]
    assert house.steps() == []
    assert (house.instance / file).read_text() == "this is = = not toml"


# ── A stacklet's own command ─────────────────────────────────────────────

def test_a_command_that_prints_nothing_shows_its_answer(house, boil):
    ran = house.stack("kettle", "boil")

    assert (ran.code, ran.out) == (0, "cups: 2\n")


def test_a_commands_answer_is_all_of_stdout_as_json(house, boil):
    """What the command prints for people goes to stderr then."""
    ran = house.stack("kettle", "boil", "--loud", "--json")

    assert ran.answer == {"ok": True, "cups": 2}
    assert "it whistles" in ran.err


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["text", "json"])
def test_a_command_that_answers_an_error_exits_1(house, boil, flags):
    ran = house.stack("kettle", "boil", "--dry", *flags)

    assert ran.code == 1
    assert "no water" in (json.loads(ran.out)["error"] if flags else ran.err)


def test_a_stacklet_without_a_verb_lists_its_commands(house, boil):
    ran = house.stack("kettle")

    assert ran.code == 0
    assert "boil" in ran.out and "Boil water" in ran.out


# ── snapshot and rollback ────────────────────────────────────────────────

def test_snapshot_without_a_verb_lists_the_snapshots(house):
    """Resting state: there is none yet."""
    assert house.stack("snapshot").code == 0
    assert house.stack("snapshot", "--json").answer == {"snapshots": [], "replaced": [], "incomplete": []}


def test_snapshot_create_stops_and_starts_through_the_same_command_line(house):
    """`snapshot create` gets its stop and its start from the command line,
    and the snapshot names the version that `stack version` prints."""
    ran = house.stack("snapshot", "create", "kettle", "--json")

    assert ran.code == 0, ran.err
    assert house.steps() == [("stop", "kettle"), ("up", "kettle")]
    [listed] = house.stack("snapshot", "list", "--json").answer["snapshots"]
    assert house.stack("version").out.split()[1] in json.dumps(listed)


def test_rollback_without_a_snapshot_changes_nothing(house):
    text, as_json = house.stack("rollback", "--yes"), house.stack("rollback", "--yes", "--json")

    assert text.code == 1 and "stack snapshot list" in text.err
    assert as_json.code == 1 and "stack snapshot list" in as_json.answer["error"]
    assert house.steps() == []
