"""Memory's unit tests: the unit lane's rules, and memory's test instance.

The lane's rules (`tests.lanes.unit`) apply to every test here, as to the
rest of the unit lane. The fixtures:

- `memory`: memory's test instance (`instance.running_memory`), its data
  dir the test's `tmp_path`, holding the Simpsons' cards and ontology, or
  the files a test names with
  `@pytest.mark.parametrize("memory", [files], indirect=True)`. A test file
  that needs the instance with more (a model, another seed, the bot
  runner's services) defines its own `memory` from `running_memory`.
- `stack_cli`: `./stack` as a person runs it, as a process of its own.
- `simpsons`: the Simpsons' memory the overview's tests read, seeded a
  month ago, one per module (`overview_world.py`).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator

import pytest

from tests.docker_with_no_containers import _stand_in_folder, docker_with_no_containers  # noqa: F401
from tests.lanes.unit import (  # noqa: F401
    diary_back_in_english, httpserver_listen_address, pytest_runtest_call,
    pytest_runtest_setup, pytest_runtest_teardown, stacklet_packages_as_they_were)
from tests.springfield import REPO, write_instance

from .instance import RunningMemory, running_memory
from .overview_world import simpsons  # noqa: F401
from .simpsons_cards import ONTOLOGY, VAULT


@pytest.fixture
def memory(tmp_path, request) -> Iterator[RunningMemory]:
    """The Simpsons' memory, running (see the module's docstring)."""
    files = getattr(request, "param", None) or {**VAULT, "ontology.toml": ONTOLOGY}
    with running_memory(tmp_path, files, seeded_by="memory-bot",
                        seeded_as="cards: the Simpsons") as running:
        yield running


@pytest.fixture
def stack_cli(tmp_path):
    """Run a `stack ...` command and return (returncode, stdout, stderr).

    Uses the real CLI entry point, real stacklets, real seeds: no stand-in
    intercepts a read. Matches how `stack` is invoked by the user and by
    other agents. The instance is a fresh English Simpsons one in
    `tmp_path` (`STACK_DIR`), because a checkout can hold an instance of
    its own at its root, with another language and its own memory.
    """
    instance = write_instance(tmp_path)

    def _run(*args, timeout: int = 30) -> tuple[int, str, str]:
        cmd = [sys.executable, "-m", "stack", *args]
        env = {**os.environ, "PYTHONPATH": str(REPO / "lib"), "STACK_DIR": str(instance)}
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, cwd=str(REPO), env=env,
        )
        return result.returncode, result.stdout, result.stderr

    return _run
