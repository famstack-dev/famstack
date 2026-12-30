"""The bot runner gets its bots' passwords from core's env, never the secrets store.

`.stack/` holds the password of every service and the Mac's admin key. The
bot runner needs two things from it: which stacklets are set up, and the
password of each bot. Core's env names both (`ENABLED_STACKLETS`,
`BOT_PASSWORDS_JSON`), and the folder stays outside the container.

The env is what `Stack.env("core")` renders for a fabricated instance over
the shipped stacklets. Discovery is the runner's own `discover_bots`. It
runs in its own process with that env, as in the container. Only the paths
of the mounts are replaced.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from stack import render
from stack.secrets import TomlSecretStore
from stack.snapshot.store import SNAPSHOTS_FOLDER
from stack.stack import Stack

REPO = Path(__file__).resolve().parents[3]
CORE = REPO / "stacklets" / "core"

# The runner's discovery over the mounts named on the command line. Prints
# the password of each bot it found, by the bot's id.
DISCOVER = """
import json, sys
from pathlib import Path

runner, lib, stacklets, extensions, data = sys.argv[1:]
sys.path[:0] = [runner, lib]
import main

main.STACKLET_ROOTS = (Path(stacklets), Path(extensions))
main.DATA_DIR = Path(data)
print(json.dumps({bot["bot_id"]: bot["password"] for bot in main.discover_bots()}))
"""

# Characters that a shell, JSON or compose's interpolation could change.
ODD_PASSWORD = 'do$h "d\'oh" \\n ${HOME} ü'


class Instance:
    """An instance with four stacklets set up. Documents, the agent and the
    extension `kettle` have a bot with a password. Photos has no bot."""

    def __init__(self, root: Path):
        self.root = root
        self.extensions = root / "extensions"
        (root / ".stack").mkdir()
        (root / "stack.toml").write_text(
            f'[core]\ndata_dir = "{root / "data"}"\nextension_dirs = ["{self.extensions}"]\n'
            '[messages]\nserver_name = "springfield"\n[agent]\nname = "Merlin"\n')
        self.declare("kettle", 'id = "kettle-bot"\n')
        for stacklet_id in ("docs", "agent", "kettle", "photos"):
            (root / ".stack" / f"{stacklet_id}.setup-done").touch()
        for stacklet_id, name, value in (
                ("global", "ADMIN_PASSWORD", "the-admin"),
                ("photos", "DB_PASSWORD", "the-database"),
                ("core", "STACKER_BOT_PASSWORD", "stacker"),
                ("core", "MAIL_BOT_PASSWORD", "mail"),
                ("docs", "ARCHIVIST_BOT_PASSWORD", "archivist"),
                ("agent", "AGENT_BOT_PASSWORD", "agent"),
                ("kettle", "KETTLE_BOT_PASSWORD", ODD_PASSWORD)):
            TomlSecretStore(root / ".stack" / "secrets.toml").set(stacklet_id, name, value)

    def declare(self, stacklet_id: str, declaration: str) -> None:
        """An extension with the bot declaration `declaration`."""
        bot = self.extensions / stacklet_id / "bot"
        bot.mkdir(parents=True, exist_ok=True)
        (bot.parent / "stacklet.toml").write_text(f'id = "{stacklet_id}"\n')
        (bot / "bot.toml").write_text(declaration)

    def env(self, stacklet_id: str = "core") -> dict[str, str]:
        return render.env(Stack(REPO, self.root / "data", instance_dir=self.root), stacklet_id)

    def discover(self, env: dict[str, str]) -> subprocess.CompletedProcess:
        """The runner's discovery with `env` as core's env."""
        return subprocess.run(
            [sys.executable, "-I", "-c", DISCOVER, str(CORE / "bot-runner"), str(REPO / "lib"),
             str(REPO / "stacklets"), str(self.extensions), str(self.root / "data")],
            env={**env, "PATH": os.environ["PATH"]}, cwd=self.root,
            capture_output=True, text=True, timeout=60)

    def bots(self) -> dict[str, str]:
        """The password of each bot the runner finds with core's env."""
        done = self.discover(self.env())
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)


@pytest.fixture
def instance(tmp_path) -> Instance:
    return Instance(tmp_path)


def test_the_runner_finds_every_bot_with_its_password(instance):
    """Given the shipped bots, a renamed agent and an extension's bot. When
    the runner starts with core's env, then it finds each bot with exactly
    the password in the secrets store."""
    assert instance.bots() == {
        "stacker-bot": "stacker", "mail-bot": "mail", "archivist-bot": "archivist",
        "merlin-bot": "agent", "kettle-bot": ODD_PASSWORD}


def test_core_env_names_the_set_up_stacklets_in_a_fixed_order(instance):
    """The order is fixed, because a changed value recreates the runner."""
    assert instance.env()["ENABLED_STACKLETS"] == "agent,core,docs,kettle,photos"


def test_the_password_map_holds_only_passwords_of_declared_bots(instance):
    """Given an extension that names the admin password as its bot's. Then
    the map does not have it, nor any other password of no bot."""
    instance.declare("kettle", 'id = "kettle-bot"\npassword_key = "ADMIN_PASSWORD"\n')

    assert set(json.loads(instance.env()["BOT_PASSWORDS_JSON"])) == {
        "agent__AGENT_BOT_PASSWORD", "core__MAIL_BOT_PASSWORD",
        "core__STACKER_BOT_PASSWORD", "docs__ARCHIVIST_BOT_PASSWORD"}


def test_the_password_map_has_no_dollar_sign_for_compose_to_expand(instance):
    """Compose expands `$` in a value of an env file, which would change a
    password that has one."""
    assert "$" not in instance.env()["BOT_PASSWORDS_JSON"]


@pytest.mark.parametrize("declaration", [
    "id = ", "id = 7\n", 'name = "no id"\n', 'id = "kettle-bot"\npassword_key = ["A"]\n'])
def test_a_broken_declaration_stops_no_other_stacklet(instance, declaration):
    """Given an extension with a declaration the runner cannot use. Then
    every env still renders, and core's has the other bots' passwords."""
    instance.declare("kettle", declaration)

    assert instance.env("photos")
    assert "docs__ARCHIVIST_BOT_PASSWORD" in json.loads(instance.env()["BOT_PASSWORDS_JSON"])


def test_a_bot_without_a_password_is_skipped_and_the_others_start(instance):
    instance.declare("kettle", 'id = "toaster-bot"\n')

    assert "toaster-bot" not in instance.bots()
    assert "archivist-bot" in instance.bots()


@pytest.mark.parametrize("name, value", [
    ("ENABLED_STACKLETS", None), ("ENABLED_STACKLETS", ""),
    ("BOT_PASSWORDS_JSON", None), ("BOT_PASSWORDS_JSON", ""),
    ("BOT_PASSWORDS_JSON", '{"docs__ARCHIV'), ("BOT_PASSWORDS_JSON", "[]")])
def test_the_runner_stops_on_an_env_of_an_older_release(instance, name, value):
    """Given a core env without a value the new runner needs, because the
    restart after an update has not run. Then the runner exits, and names
    the value and the command to run. A runner with no bots would look
    healthy while every room stays silent."""
    env = instance.env()
    del env[name]
    done = instance.discover(env if value is None else {**env, name: value})

    assert done.returncode != 0
    assert name in done.stderr and "stack restart" in done.stderr


def test_the_runner_mounts_no_folder_with_the_secrets_store():
    """Neither `.stack/` itself nor the snapshots, which hold a copy of it
    in the data folder the runner mounts."""
    runner = yaml.safe_load((CORE / "docker-compose.yml").read_text())["services"][
        "stack-core-bot-runner"]
    mounts = dict(volume.split(":")[:2] for volume in runner["volumes"])

    assert not [source for source in mounts if ".stack" in Path(source).parts]
    assert f"{mounts['${DATA_DIR}']}/{SNAPSHOTS_FOLDER}" in runner["tmpfs"]
