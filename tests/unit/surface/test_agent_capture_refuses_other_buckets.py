"""The agent files a note for a person in its room, or into the shared folder.

`memory capture` files into the folder `--bucket` names, or else into the
folder of the person `--by` names. The host API therefore checks both before
the command runs. These tests send the agent's lines through the API's own
decision (`agent_command`), signed as the agent's runtime signs them.
"""

from __future__ import annotations

import time

import pytest

from stack.agent.commands import BUILT_IN
from stack.agent_audience import sign
from tests.unit.stacklets.host_api_on_a_memory import RUNTIME_KEY, load_host_api

ALLOWED = [list(words) for words, _usage in BUILT_IN]
ADD = 'core schedule add remind-tent "in 10m" --by marge '


@pytest.fixture(scope="module")
def api():
    return load_host_api()


def ask(api, line, *, room=("bart", "marge"), **settings):
    """The API's decision on `line`, sent from a room with the people `room`."""
    people = f"audience {sign(room, RUNTIME_KEY, now=time.time())} " if room else ""
    return api.agent_command(people + line, ALLOWED, RUNTIME_KEY, **settings)


def assert_refused(answer, option):
    """The rule for notes refused the line and named the option."""
    args, refusal = answer
    assert args is None
    assert "files a note only" in refusal
    assert option in refusal and refusal.rstrip().endswith("stack-exit: 126")


# ── another person's folder ───────────────────────────────────────────────

BUCKETS = [
    "--bucket homer", "--bucket=homer", "--buck=homer", "--buck homer", "--b homer",
    "--bucket marge", "--bucket homer/camping",
    # The command keeps the last of repeated options.
    "--bucket family --bucket homer",
    # Not the shared folder, though each starts with its name.
    "--bucket family/../homer", "--bucket family/..", "--bucket family/.", "--bucket family/",
    "--bucket family//homer", "--bucket family/camping/", "--bucket family/camping/../../homer",
    "--bucket family2", "--bucket /family", "--bucket ''", "--bucket",
    # The shared folder's own folders, which are no topics.
    "--bucket family/lists", "--bucket family/correspondents", "--bucket family/documents",
    "--bucket family/notes", "--bucket family/emails", "--bucket family/about",
    "--bucket family/people", "--bucket family/diary",
]


@pytest.mark.parametrize("place", BUCKETS)
def test_a_folder_other_than_the_shared_one_is_refused(api, place):
    assert_refused(ask(api, f"memory capture x --by marge {place}"), "--bucket")


@pytest.mark.parametrize("author", [
    "--by homer", "--by=homer", "--by @homer:simpson", "--by marge --by homer",
    "--by marge/../homer", "--by family/camping", "--by bart,marge", "--by ''", "--by",
])
def test_an_author_outside_the_room_is_refused(api, author):
    assert_refused(ask(api, f"memory capture x {author}"), "--by")


def test_an_author_is_refused_when_nobody_knows_who_is_in_the_room(api):
    answer = ask(api, "memory capture x --by marge", room=())

    assert_refused(answer, "--by")
    assert "nobody could say who is in it" in answer[1]


# ── inside a reminder ─────────────────────────────────────────────────────

@pytest.mark.parametrize("dashes", ["-- ", ""])
@pytest.mark.parametrize("place", [
    "", "--by marge", "--by homer", "--bucket family", "--bucket family/camping", "--bucket homer",
])
def test_a_reminder_files_no_note(api, dashes, place):
    """A note needs its author, and a reminder has no room to name one from.

    The refusal names no option, because no option makes the line run."""
    args, refusal = ask(api, f"{ADD}{dashes}memory capture x {place}")

    assert args is None
    assert "a reminder cannot file a note" in refusal
    assert "--by" not in refusal and "--bucket" not in refusal
    assert refusal.rstrip().endswith("stack-exit: 126")


# ── what runs as before ───────────────────────────────────────────────────

@pytest.mark.parametrize("room", [("marge",), ("bart", "marge")])
@pytest.mark.parametrize("line", [
    "memory capture x --by marge",
    "memory capture x --by @marge:simpson",
    "memory capture x --bucket family --by marge",
    "memory capture x --bucket family/camping --by marge",
    "memory capture x --bucket family/itchy-scratchy-land --by marge",
    # The archivist names the topic of the room "Topic: 2026" by its digits.
    "memory capture x --bucket family/2026 --by marge",
    "memory capture 'Homer asks what --bucket homer and --by homer do' --by marge",
])
def test_a_note_for_the_asker_or_the_shared_folder_runs_unchanged(api, room, line):
    args, refusal = ask(api, line, room=room)

    assert refusal is None
    assert args == api.shlex.split(line)


# ── a shared folder with its own name ─────────────────────────────────────

def test_the_shared_folder_is_the_one_the_stack_names(api):
    assert ask(api, "memory capture x --bucket home/camping", shared_bucket="home")[1] is None
    assert_refused(ask(api, "memory capture x --bucket family", shared_bucket="home"), "--bucket home")


def test_the_api_reads_the_shared_folder_from_stack_toml(api, tmp_path, monkeypatch):
    (tmp_path / ".stack").mkdir()
    (tmp_path / "stack.toml").write_text(
        f'[core]\ndata_dir = "{tmp_path / "data"}"\nshared_bucket = "home"\n')
    monkeypatch.setenv("STACK_DIR", str(tmp_path))

    assert "--bucket home/<topic>" in api.handle_plaintext("memory capture x --bucket family")
