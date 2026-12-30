"""The e2e rig stops and removes every stacklet that its tests start.

The agent is started by its own tests only. A run that is killed never gets
to the end of their fixture, and the agent then stays up. For that reason
`stacktests down`, `reset` and `cleanup` know it too.

The script runs here as a copy in a made-up checkout, with a home folder of
its own. SAFETY: it must never get the real home, because `cleanup` deletes
`~/famstack-test-data`. `stack` and `docker` are stand-ins that write
down each call.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.e2e import conftest as rig

STACKTESTS = Path(rig.__file__).with_name("stacktests")

STACK = """\
import os, sys
with open(os.environ["CALLS"], "a") as calls:
    print("stack", *sys.argv[1:], file=calls)
"""
# Answers `docker ps --filter name=<pattern>` from the names in $CONTAINERS,
# and takes the names it printed for the ids of the containers.
DOCKER = """\
#!/bin/bash
if [[ "$1" == ps ]]; then
  tr ' ' '\\n' <<< "$CONTAINERS" | grep -E "${4#name=}"
else
  echo "docker $*" >> "$CALLS"
fi
"""


@pytest.fixture
def stacktests(tmp_path):
    """Runs `stacktests <args>` in the made-up checkout. Returns the calls it made."""
    e2e, stack, bin_dir = tmp_path / "checkout/tests/e2e", tmp_path / "checkout/lib/stack", tmp_path / "bin"
    for folder in (e2e, stack, bin_dir, tmp_path / "home"):
        folder.mkdir(parents=True)
    shutil.copy(STACKTESTS, e2e)
    (e2e / "_seed_secrets.py").write_text("")
    (stack / "__init__.py").write_text("")
    (stack / "__main__.py").write_text(STACK)
    (bin_dir / "docker").write_text(DOCKER)
    (bin_dir / "docker").chmod(0o755)
    calls = tmp_path / "calls"

    def _runs(*args: str, containers: str = "") -> list[str]:
        ran = subprocess.run(
            [str(e2e / "stacktests"), *args], capture_output=True, text=True, timeout=30,
            env={**os.environ, "HOME": str(tmp_path / "home"), "CALLS": str(calls),
                 "CONTAINERS": containers, "PATH": f"{bin_dir}:{os.environ['PATH']}"})
        assert ran.returncode == 0, ran.stderr
        return calls.read_text().splitlines()
    return _runs


# ── The stacklets the rig owns ────────────────────────────────────────────

def test_down_stops_the_agent_too(stacktests):
    calls = stacktests("down")

    assert "stack down agent" in calls and "stack down core" in calls


def test_up_leaves_the_agent_to_its_own_tests(stacktests):
    calls = stacktests("up")

    assert "stack up core" in calls
    assert "stack up agent" not in calls


def test_reset_destroys_the_agent_and_does_not_start_it(stacktests):
    calls = stacktests("reset")

    assert "stack destroy agent --yes" in calls
    assert "stack up core" in calls and "stack up agent" not in calls


def test_reset_of_one_stacklet_destroys_and_starts_that_one(stacktests):
    assert stacktests("reset", "agent") == ["stack destroy agent --yes", "stack up agent"]


def test_cleanup_removes_what_a_destroy_left_running(stacktests):
    """Given containers that outlived their destroy, one of them with the plain
    name of its stacklet. Then each is removed, and no container whose name
    only starts the same."""
    calls = stacktests("cleanup", containers="stack-agent stack-docs-db stack-codex stack-photos-db")

    assert "stack destroy agent --yes" in calls
    removed = {call.split()[-1] for call in calls if call.startswith("docker rm -f")}
    assert removed == {"stack-agent", "stack-docs-db"}


# ── A command that must work ──────────────────────────────────────────────

class _Answering(rig.TestStack):
    """The rig's `./stack`, whose process gives a fixed answer."""

    __test__ = False

    def __init__(self, answer: dict):
        super().__init__()
        self.answer = answer

    def run(self, *args: str, timeout: int = 240) -> dict:
        return self.answer


@pytest.mark.parametrize("answer", [
    pytest.param({"path": "family/lists/groceries.md"}, id="JSON that does not say ok"),
    pytest.param({"ok": True, "_stdout": "up to date"}, id="text with exit code 0")])
def test_the_answer_of_a_command_that_worked_comes_back(answer):
    assert _Answering(answer).run_ok("memory", "list") == answer


@pytest.mark.parametrize("answer", [
    pytest.param({"error": "no such list"}, id="JSON with an error"),
    pytest.param({"ok": False, "_stderr": "no such list"}, id="text with another exit code")])
def test_a_command_that_failed_fails_the_test_with_its_answer(answer):
    with pytest.raises(AssertionError, match="no such list"):
        _Answering(answer).run_ok("memory", "list")
