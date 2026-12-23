"""`stack up agent` starts the agent's program in the agent's own container.

The agent answers from `stack-agent`, on every install, and no setting
chooses another runtime. One message gets one answer, because core's bot
runner only provisions the agent's account.

The test drives the real entry point: `stack.cli.main` with
`stack up agent` in `sys.argv`. It runs in a checkout in `tmp_path` with a
copy of the agent stacklet the repo ships. Docker is the
`docker_with_projects` stand-in: a build and a start succeed.

The test then reads the compose file with the `.env` the start wrote. It lays out
the container's `/app` from the mounts alone. There it starts the
container's command with the container's environment. A module the
mounts leave out fails that start.

The unit lane has no libolm. The program names the account it logs in
as, then stops at the device's key store. The image installs libolm, and
the rig's driver runs check the whole login.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from stack import env_file

from tests.loopback import a_closed_port

from . import test_agent_secrets as secrets
from .conftest import REPO
from .test_agent_secrets import SERVICE, _substitute, stack

# The checkout and Docker of the secrets test: messages set up, the agent
# stacklet the repo ships, every build and start taken.
checkout = secrets.checkout
docker_that_starts_anything = secrets.docker_that_starts_anything

# The container's command, from the Dockerfile.
COMMAND = ["-m", "stacklets.agent.bot.main"]

# The variables of earlier releases that chose a runtime for the agent.
RUNTIME_VARIABLES = {"AGENT_RUNTIME", "AGENT_MODULE"}


# ── The container as compose would start it ──────────────────────────────

def compose_service(checkout: Path) -> tuple[dict, dict[str, str]]:
    """The agent's compose service and the `.env` the start wrote."""
    stacklet = checkout / "stacklets" / "agent"
    env = env_file.read(stacklet / ".env")
    service = yaml.safe_load((stacklet / "docker-compose.yml").read_text())["services"][SERVICE]
    return service, env


def volumes(checkout: Path) -> list[tuple[Path, str, bool]]:
    """Each mount as (host path, container path, read-only)."""
    service, env = compose_service(checkout)
    stacklet = checkout / "stacklets" / "agent"
    mounts = []
    for volume in service["volumes"]:
        source, target, *mode = _substitute(volume, env).split(":")
        mounts.append(((stacklet / source).resolve(), target, mode == ["ro"]))
    return mounts


def environment(checkout: Path) -> dict[str, str]:
    service, env = compose_service(checkout)
    return {k: _substitute(str(v), env) for k, v in service["environment"].items()}


def lay_out(checkout: Path, root: Path) -> Path:
    """The container's file system under `root`, from the mounts alone.
    Returns its `/app`. The framework comes from the repo, because the test
    checkout holds only the agent stacklet."""
    for source, target, _ in volumes(checkout):
        if source == (checkout / "lib" / "stack").resolve():
            source = REPO / "lib" / "stack"
        place = root / target.lstrip("/")
        place.parent.mkdir(parents=True, exist_ok=True)
        if source.exists():
            place.symlink_to(source, target_is_directory=True)
    return root / "app"


def start_the_program(checkout: Path, tmp_path: Path, **changes: str) -> subprocess.CompletedProcess:
    """The container's command, run in its `/app` with its environment.

    Synapse's address is a closed port, and the data folder is the one the
    start filled. `changes` replace variables of the environment.
    """
    app = lay_out(checkout, tmp_path / "container")
    env = {**environment(checkout),
           "MATRIX_HOMESERVER": f"http://127.0.0.1:{a_closed_port()}",
           "AGENT_HOME": str(checkout / "data" / "agent"),
           "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8",
           "HOME": str(tmp_path), "PYTHONPATH": str(app), **changes}
    try:
        return subprocess.run([sys.executable, "-s", *COMMAND], cwd=app, env=env,
                              capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as e:
        # With libolm installed, the program keeps trying to log in.
        stderr = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return subprocess.CompletedProcess(e.cmd, -9, "", stderr)


# ── Behaviour ────────────────────────────────────────────────────────────

def test_up_agent_starts_the_agents_program_in_its_container(checkout, tmp_path):
    """Given a fresh install, when `stack up agent` runs. Then the
    container's command finds each module it imports in the mounts. It
    logs in as the agent's account."""
    assert stack("up", "agent") == 0

    started = start_the_program(checkout, tmp_path)

    assert "ModuleNotFoundError" not in started.stderr, started.stderr
    assert ("[agent] @stacky-bot:springfield.example logs in to http://127.0.0.1:"
            in started.stderr), started.stderr


def test_the_container_mounts_its_stacklet_the_framework_its_data_and_the_brain(checkout):
    """The container mounts only what the agent runs and reads. It mounts
    no other stacklet, because their `.env` files hold their secrets. The
    brain is read-only, because familiar has no file tool."""
    assert stack("up", "agent") == 0

    data = (checkout / "data").resolve()
    assert {(source, read_only) for source, _, read_only in volumes(checkout)} == {
        ((checkout / "stacklets" / "agent").resolve(), True),
        ((checkout / "lib" / "stack").resolve(), True),
        (data / "agent", False),
        (data / "memory" / "brain", True),
    }


def test_the_records_stay_in_the_agents_data_folder(checkout, tmp_path):
    """The records go to `<data>/agent/stacky/`. `stack destroy agent`
    removes `<data>/agent/`, and with it every record."""
    assert stack("up", "agent") == 0

    start_the_program(checkout, tmp_path)

    records = checkout / "data" / "agent" / "stacky"
    assert records.is_dir()


@pytest.mark.parametrize("runtime", ["nanobot", "familiar"])
def test_a_runtime_line_from_an_older_release_changes_nothing(checkout, runtime):
    """Given an `[agent] runtime` line from an earlier release. When
    `stack up agent` runs, then it starts as without the line. The
    container gets no variable that chooses a runtime."""
    toml = checkout / "stack.toml"
    toml.write_text(toml.read_text() + f'[agent]\nruntime = "{runtime}"\n')

    assert stack("up", "agent") == 0

    assert RUNTIME_VARIABLES.isdisjoint(environment(checkout))
    assert RUNTIME_VARIABLES.isdisjoint(env_file.read(checkout / "stacklets" / "agent" / ".env"))


def test_without_its_password_the_program_stops_with_one_line(checkout, tmp_path):
    assert stack("up", "agent") == 0

    started = start_the_program(checkout, tmp_path, AGENT_MATRIX_PASSWORD="")

    assert started.returncode == 1
    assert started.stderr.strip().splitlines() == [started.stderr.strip()]
    assert "./stack up agent" in started.stderr


def test_without_its_command_list_the_program_stops_with_one_line(checkout, tmp_path):
    assert stack("up", "agent") == 0
    (checkout / "data" / "agent" / "bot" / "allowed-commands.json").unlink()

    started = start_the_program(checkout, tmp_path)

    assert started.returncode == 1
    assert "allowed-commands.json" in started.stderr.strip().splitlines()[-1]
    assert "Traceback" not in started.stderr

