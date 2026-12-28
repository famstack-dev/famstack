"""The agent's container holds its own two secrets and none of the others.

A program in the agent's container can read every file mounted into it.
The agent works on what chat messages ask. The stack's secret store
(`.stack/secrets.toml`) holds the passwords of the people and the admin.
It also holds the tokens of the databases and the host API. Nothing under
`.stack` is mounted into the agent, because of that. Its chat password
reaches it through its environment, as its host API token does.

The test drives the real entry point: `stack.cli.main` with
`stack up agent` in `sys.argv`. It runs in a checkout in `tmp_path` with a
copy of the agent stacklet the repo ships. The copy keeps the `.env` the
start writes out of the repo, where the rig's containers would read it.
Docker is the `docker_with_projects` stand-in: a build and a start
succeed.

The test reads the compose file with the `.env` the start
wrote, as compose reads it. Then it checks what the container would get.
"""

from __future__ import annotations

import re
import shutil
import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from stack import cli, env_file

from .conftest import STACKLETS, a_closed_port

SERVICE = "stack-agent"

# The variable the agent's program logs in with.
PASSWORD_VARIABLE = "AGENT_MATRIX_PASSWORD"

# The key the agent's install writes and the bot runner creates the account with.
PASSWORD_SECRET = "agent__AGENT_BOT_PASSWORD"


@pytest.fixture
def docker_that_starts_anything(docker_with_projects):
    """Docker with no stacklet running, taking every compose build and start."""
    return docker_with_projects()


@pytest.fixture
def checkout(tmp_path, monkeypatch, docker_that_starts_anything):
    """A checkout on a large Mac, with messages set up and the agent
    stacklet the repo ships. Its AI server address answers nothing, and
    it names a default model."""
    (tmp_path / "stack.toml").write_text(
        f'[core]\ndata_dir = "{tmp_path / "data"}"\ntimezone = "Europe/Berlin"\n'
        f'profile = "large"\n'
        f'[ai]\nopenai_url = "http://localhost:{a_closed_port()}/v1"\ndefault = "qwen3-8b"\n'
        f'[messages]\nserver_name = "springfield.example"\n')
    (tmp_path / ".stack").mkdir()
    (tmp_path / ".stack" / "secrets.toml").write_text('global__ADMIN_PASSWORD = "donuts"\n')
    (tmp_path / ".stack" / "messages.setup-done").touch()
    messages = tmp_path / "stacklets" / "messages"
    messages.mkdir(parents=True)
    (messages / "stacklet.toml").write_text('id = "messages"\nname = "Messages"\n')
    shutil.copytree(STACKLETS / "agent", tmp_path / "stacklets" / "agent",
                    ignore=shutil.ignore_patterns(".env", "__pycache__"))

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("STACK_DIR", raising=False)
    # A notification goes to the server room through `./stack messages`,
    # which this checkout does not have.
    monkeypatch.setattr(cli, "_notify", lambda _stck, _msg: None)
    return tmp_path


def stack(*args: str) -> int:
    """`./stack <args>` through the real entry point; returns its exit code."""
    with patch.object(sys, "argv", ["stack", *args]):
        try:
            cli.main()
        except SystemExit as e:
            return e.code if isinstance(e.code, int) else 1
    return 0


def secrets(checkout: Path) -> dict:
    return tomllib.loads((checkout / ".stack" / "secrets.toml").read_text())


# ── The container as compose would start it ──────────────────────────────

_VARIABLE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


def _substitute(value: str, env: dict[str, str]) -> str:
    """`${NAME}` and `${NAME:-default}` filled in from `env`, as compose does."""
    return _VARIABLE.sub(lambda m: env.get(m.group(1)) or (m.group(2) or ""), value)


def the_container(checkout: Path) -> tuple[dict[str, str], list[Path]]:
    """The agent container's environment and the host paths it mounts,
    from its compose file and the settings the start wrote."""
    stacklet = checkout / "stacklets" / "agent"
    env = env_file.read(checkout / ".stack" / "env" / "agent.env")
    service = yaml.safe_load((stacklet / "docker-compose.yml").read_text())["services"][SERVICE]
    environment = {k: _substitute(str(v), env) for k, v in service["environment"].items()}
    mounts = [(stacklet / _substitute(volume, env).split(":")[0]).resolve()
              for volume in service["volumes"]]
    return environment, mounts


def mounts_under_the_secret_store(checkout: Path, mounts: list[Path]) -> list[Path]:
    store = (checkout / ".stack").resolve()
    return [m for m in mounts if m == store or store in m.parents]


# ── Behaviour ────────────────────────────────────────────────────────────

def test_a_fresh_agent_gets_its_password_and_no_secret_store(checkout):
    """Given a fresh install, when `stack up agent` runs, then the container
    gets the password the install wrote, and mounts nothing under `.stack`.

    The first start renders the environment before the install writes the
    password, so this also pins that the `.env` holds it after the install."""
    assert stack("up", "agent") == 0

    environment, mounts = the_container(checkout)
    assert mounts_under_the_secret_store(checkout, mounts) == []
    assert environment[PASSWORD_VARIABLE]
    assert environment[PASSWORD_VARIABLE] == secrets(checkout)[PASSWORD_SECRET]


def test_an_agent_from_beta_1_keeps_its_password(checkout):
    """Given an agent set up on beta.1, with its password in the secret store,
    when `stack up agent` runs after the update, then the container gets that
    same password and mounts nothing under `.stack`. No password changes,
    because the bot runner created the chat account with this one."""
    store = checkout / ".stack" / "secrets.toml"
    store.write_text(store.read_text() + f'{PASSWORD_SECRET} = "from-beta-1"\n')
    (checkout / ".stack" / "agent.setup-done").touch()

    assert stack("up", "agent") == 0

    environment, mounts = the_container(checkout)
    assert mounts_under_the_secret_store(checkout, mounts) == []
    assert environment[PASSWORD_VARIABLE] == "from-beta-1"
    assert secrets(checkout)[PASSWORD_SECRET] == "from-beta-1"
