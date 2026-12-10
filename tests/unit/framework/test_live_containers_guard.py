"""The guard that keeps the container tests off a running instance.

Container tests bring stacklets up under fixed container names, so on a
Docker host that already runs an instance they would replace and later
remove its containers. `tests/integration/conftest.py` snapshots the
host's `stack-*` containers before any test runs and skips every test
marked `container_lifecycle` when the snapshot is not empty, or when
Docker cannot list them. These tests drive the guard with a scripted
`docker`, and a child pytest on a real container test.
"""

import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.live_containers import guard_items, skip_reason

REPO_ROOT = Path(__file__).parent.parent.parent.parent
CONTAINER_TEST = "test_the_proxy_and_dns_face_the_lan"


class Item:
    """The part of a pytest item the guard reads and writes."""

    def __init__(self, marked: bool):
        self.marked = marked
        self.added = []

    def get_closest_marker(self, name):
        return object() if self.marked and name == "container_lifecycle" else None

    def add_marker(self, marker):
        self.added.append(marker)


def _row(name: str, project: str) -> str:
    """One line of the `docker ps` listing the stack reads."""
    return f"{name}\t{project}\trunning\tUp 2 hours\n"


def _snapshot() -> list[str] | None:
    """`take_snapshot()` in a fresh process: `init_runtime` pins the Docker
    module's context for the rest of its process, which a test must not
    inherit."""
    code = "import json; from tests.integration.live_containers import take_snapshot; " \
           "print(json.dumps(take_snapshot()))"
    result = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT),
                            env=os.environ | {"PYTHONPATH": f"{REPO_ROOT}{os.pathsep}{REPO_ROOT / 'lib'}"},
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_snapshot_holds_the_names_of_the_stacks_containers(docker_scripted):
    docker_scripted.answers("info")
    docker_scripted.answers("ps", stdout=_row("stack-infra-caddy", "stack-infra")
                            + _row("my-postgres", "other") + _row("stack-test", "stack-test"))
    assert _snapshot() == ["stack-infra-caddy", "stack-test"]


def test_a_host_without_stack_containers_has_an_empty_snapshot(docker_scripted):
    docker_scripted.answers("info")
    docker_scripted.answers("ps", stdout="")
    assert _snapshot() == []


def test_a_host_that_does_not_answer_has_no_snapshot(docker_scripted):
    docker_scripted.answers("info", code=1, stderr="Cannot connect to the Docker daemon")
    assert _snapshot() is None


@pytest.mark.skipif(platform.system() != "Darwin", reason="the stack pins a runtime on macOS only")
def test_the_snapshot_asks_the_runtime_the_stack_uses_not_the_terminals(docker_scripted):
    """Docker Desktop and OrbStack on one Mac: the terminal's context may be
    the one that holds nothing, so every question goes to the pinned one."""
    docker_scripted.answers("context ls", stdout="\n".join(
        json.dumps({"Name": n}) for n in ("default", "desktop-linux", "orbstack")))
    docker_scripted.answers("info")
    docker_scripted.answers("ps", stdout=_row("stack-infra-caddy", "stack-infra"))

    assert _snapshot() == ["stack-infra-caddy"]
    asked = dict(zip((" ".join(c) for c in docker_scripted.commands()), docker_scripted.contexts()))
    assert [ctx for cmd, ctx in asked.items() if cmd.startswith(("info", "ps"))] == ["orbstack", "orbstack"]


def test_foreign_containers_skip_every_container_test_and_warn_once_with_the_names():
    marked, plain = [Item(True), Item(True)], Item(False)
    with pytest.warns(pytest.PytestWarning, match="stack-infra-caddy, stack-test") as warned:
        guard_items([*marked, plain], ["stack-infra-caddy", "stack-test"])
    assert len(warned) == 1
    assert all(len(i.added) == 1 for i in marked)
    assert "stack-infra-caddy, stack-test" in marked[0].added[0].kwargs["reason"]
    assert plain.added == []


def test_a_free_host_leaves_every_test_to_run(recwarn):
    items = [Item(True), Item(False)]
    guard_items(items, [])
    assert [i.added for i in items] == [[], []]
    assert not recwarn.list
    assert skip_reason([]) is None


def test_docker_failing_skips_the_container_tests_without_a_failure():
    item = Item(True)
    with pytest.warns(pytest.PytestWarning):
        guard_items([item], None)
    assert len(item.added) == 1


def _run_container_test(docker_scripted) -> tuple[str, list[str]]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-rs", "-p", "no:cacheprovider", "-p", "no:xdist",
         "tests/integration/test_caddy.py", "-k", CONTAINER_TEST],
        cwd=str(REPO_ROOT), env=os.environ.copy(), capture_output=True, text=True, timeout=120)
    return (result.stdout + result.stderr,
            [" ".join(c) for c in docker_scripted.commands()])


def test_a_container_test_skips_beside_a_live_instance_and_removes_nothing(docker_scripted):
    docker_scripted.answers("context ls", stdout=json.dumps({"Name": "orbstack"}))
    docker_scripted.answers("info")
    docker_scripted.answers("ps", stdout=_row("stack-infra-caddy", "stack-infra")
                            + _row("stack-infra-adguard", "stack-infra"))
    output, calls = _run_container_test(docker_scripted)

    assert "1 skipped" in output, output
    assert "stack-infra-caddy, stack-infra-adguard" in output
    assert not [c for c in calls if c.startswith("rm") or "destroy" in c], calls


def test_a_container_test_skips_when_docker_cannot_list_containers(docker_scripted):
    docker_scripted.answers("context ls", stdout=json.dumps({"Name": "orbstack"}))
    docker_scripted.answers("info", code=1)
    output, calls = _run_container_test(docker_scripted)

    assert "1 skipped" in output and "error" not in output.lower().replace("0 errors", ""), output
    assert not [c for c in calls if c.startswith("rm") or "destroy" in c], calls
