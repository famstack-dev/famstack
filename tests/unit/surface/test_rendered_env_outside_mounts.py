"""No rendered settings lie in a folder that a container mounts.

The bot runner and the memory curator mount the whole trees of stacklets.
`stack up` writes the rendered settings to `.stack/env/`, because they hold
passwords. No container mounts that folder.

Driven through `./stack` as a person types it, in a checkout of its own with
two fabricated stacklets and one extension. `docker` is the stand-in of
`docker_with_projects`, which reads env files as Compose does.
"""

from __future__ import annotations

import importlib
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from stack import docker as docker_client
from stack import env_file
from tests.springfield import REPO

# What a release up to 0.5 rendered, with its header.
OLD = env_file.HEADER + '\n\nGREETING="from-0.5"\nSTACK_COMMIT="old"\n'

COMPOSE = textwrap.dedent("""
    name: stack-{id}
    services:
      stack-{id}:
        container_name: stack-{id}
        image: busybox
        env_file: ${{STACK_ENV_FILE}}
        environment:
          FILLED: ${{GREETING}}
""")


def a_stacklet(tree: Path, stacklet_id: str) -> Path:
    folder = tree / stacklet_id
    folder.mkdir(parents=True)
    (folder / "stacklet.toml").write_text(
        f'id = "{stacklet_id}"\nname = "{stacklet_id}"\n[env]\ngenerate = ["DB_PASSWORD"]\n'
        '[env.defaults]\nGREETING = "hello"\nDB_PASSWORD = "{' + stacklet_id + '__DB_PASSWORD}"\n')
    (folder / "docker-compose.yml").write_text(COMPOSE.format(id=stacklet_id))
    return folder


class Checkout:
    """A checkout with `core`, `app` and the extension `kettle`."""

    def __init__(self, root: Path):
        self.root = root
        self.stacklets = root / "stacklets"
        self.extensions = root / "extensions"
        self.folders = {"core": a_stacklet(self.stacklets, "core"),
                        "app": a_stacklet(self.stacklets, "app"),
                        "kettle": a_stacklet(self.extensions, "kettle")}
        (root / ".stack").mkdir()
        (root / ".stack" / "secrets.toml").write_text('global__ADMIN_PASSWORD = "test"\n')
        (root / "stack.toml").write_text(
            f'[core]\ndata_dir = "{root / "data"}"\ntimezone = "Europe/Berlin"\n'
            f'extension_dirs = ["{self.extensions}"]\n')

    def stack(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-c", "from stack import cli; cli.main()", *args], cwd=self.root, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(REPO / "lib"), "STACK_DIR": str(self.root)})

    def rendered(self, stacklet_id: str) -> Path:
        return self.root / ".stack" / "env" / f"{stacklet_id}.env"

    def in_the_mounts(self) -> list[Path]:
        """The env files in the trees that the bot runner mounts."""
        return [path for tree in (self.stacklets, self.extensions) for path in tree.rglob(".env*")]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return Checkout(tmp_path / "famstack")


# ── After a start ────────────────────────────────────────────────────────

def test_a_start_leaves_no_settings_in_the_mounted_folders(checkout, docker_with_projects):
    """Given a new instance. When the admin starts a stacklet and an extension.
    Then their settings are in `.stack/env/`, and only their owner reads them."""
    docker_with_projects()

    ran = checkout.stack("up", "app", "kettle")

    assert ran.returncode == 0, ran.stderr
    assert checkout.in_the_mounts() == []
    for stacklet_id in ("app", "kettle"):
        path = checkout.rendered(stacklet_id)
        assert env_file.read(path)["GREETING"] == "hello"
        assert path.stat().st_mode & 0o777 == 0o600


def test_the_containers_get_their_settings(checkout, docker_with_projects):
    """Given a new instance. When the admin starts a stacklet.
    Then its container has the settings, taken whole and one by one."""
    docker = docker_with_projects()

    assert checkout.stack("up", "app").returncode == 0

    env = docker._read()["containers"]["stack-app"]
    assert env["FILLED"] == env["GREETING"] == "hello"
    assert env["DB_PASSWORD"]


def test_no_service_mounts_the_folder_of_the_settings():
    """The compose files of the release never mount `.stack/` or `.stack/env/`."""
    mounts = [str(volume)
              for path in REPO.glob("stacklets/*/docker-compose.yml")
              for service in yaml.safe_load(path.read_text())["services"].values()
              for volume in service.get("volumes", [])]

    assert [m for m in mounts if re.search(r"\.stack(/env)?/?:", m)] == []


@pytest.mark.parametrize(("stacklet_id", "service"), [
    ("core", "stack-core-bot-runner"), ("code", "stack-code"),
    ("photos", "stack-photos-server"), ("photos", "stack-photos-ml")])
def test_each_service_that_took_the_whole_file_still_does(stacklet_id, service, tmp_path,
                                                          docker_with_projects):
    """Given a compose file of the release and rendered settings.
    When the stack asks Compose for the settings of each service.
    Then the service has all of them."""
    docker_with_projects()
    path = tmp_path / "with space" / f"{stacklet_id}.env"
    env_file.write(path, env_file.render({"PROBE": 'a"b'}))

    found = docker_client.compose_service_env(
        REPO / "stacklets" / stacklet_id / "docker-compose.yml", path)

    assert found[service]["PROBE"] == 'a"b'


def test_the_photos_import_uses_the_version_that_runs(tmp_path):
    """Given rendered settings of photos with an Immich version.
    When the import picks its uploader. Then it is the one of that version."""
    photos_import = importlib.import_module("stacklets.photos.cli.import")
    rendered = tmp_path / ".stack" / "env" / "photos.env"
    env_file.write(rendered, 'IMMICH_VERSION="v3.1"\n')

    version = photos_import._get_immich_version({"env_file": str(rendered)})

    assert version == "v3.1"


# ── After an update ──────────────────────────────────────────────────────

@pytest.fixture
def updated(checkout, docker_with_projects):
    """An instance that 0.5 left: each stacklet has its settings in its folder."""
    docker = docker_with_projects(core="running", app="running", kettle="stopped")
    docker.follows_compose()
    for stacklet_id, folder in checkout.folders.items():
        (folder / ".env").write_text(OLD)
        (checkout.root / ".stack" / f"{stacklet_id}.setup-done").touch()
    return checkout


def test_the_first_start_after_an_update_moves_every_old_file(updated):
    """Given settings that 0.5 rendered, also of a stopped extension.
    When the admin starts core and one other stacklet.
    Then no old file is left, and the extension keeps its values."""
    ran = updated.stack("up", "core", "app")

    assert ran.returncode == 0, ran.stderr
    assert updated.in_the_mounts() == []
    assert env_file.read(updated.rendered("app"))["GREETING"] == "hello"
    assert env_file.read(updated.rendered("core"))["GREETING"] == "hello"
    assert updated.rendered("kettle").read_text() == OLD


def test_an_old_file_stays_until_its_copy_is_written(updated):
    """Given a `.stack/env` that cannot be written. When the admin starts a stacklet.
    Then the start fails and the old settings are still there."""
    (updated.root / ".stack" / "env").write_text("in the way")

    ran = updated.stack("up", "app")

    assert ran.returncode != 0
    assert all((folder / ".env").read_text() == OLD for folder in updated.folders.values())


def test_a_stacklet_not_started_since_the_update_is_still_read(updated):
    """Given settings that 0.5 rendered. When a command asks Compose before any start.
    Then Compose gets the old file."""
    folder = updated.folders["app"]

    found = docker_client.compose_service_env(
        folder / "docker-compose.yml", env_file.located(updated.root, folder))

    assert found["stack-app"]["FILLED"] == "from-0.5"


def test_an_authors_own_env_file_stays(updated):
    """Given an extension whose author wrote a `.env`. When a stacklet starts.
    Then that file is not touched."""
    own = updated.folders["kettle"] / ".env"
    own.write_text("MINE=1\n")

    assert updated.stack("up", "app").returncode == 0

    assert own.read_text() == "MINE=1\n"


def test_doctor_names_old_files_that_are_left(updated):
    """Given settings that 0.5 rendered. When the admin runs `stack doctor`.
    Then it names each file, and nothing after a start moved them."""
    title = "rendered settings lie in folders that containers can read"
    before = updated.stack("doctor", "--json").stdout
    updated.stack("up", "app")
    after = updated.stack("doctor", "--json").stdout

    assert title in before
    assert str(updated.folders["kettle"] / ".env") in before
    assert title not in after


def test_an_extension_that_names_the_old_file_says_what_to_write(updated):
    """Given an extension with `env_file: .env`. When the admin starts it.
    Then the start fails and names the line to write."""
    compose = updated.folders["kettle"] / "docker-compose.yml"
    compose.write_text(compose.read_text().replace("${STACK_ENV_FILE}", ".env"))

    ran = updated.stack("up", "kettle")

    assert ran.returncode != 0
    assert "env_file: ${STACK_ENV_FILE}" in ran.stdout + ran.stderr


# ── When it goes ─────────────────────────────────────────────────────────

def test_destroy_removes_the_settings(updated):
    """Given a started stacklet. When the admin destroys it.
    Then its settings are gone, and those of the others stay."""
    assert updated.stack("up", "app").returncode == 0

    ran = updated.stack("destroy", "app", "--yes")

    assert ran.returncode == 0, ran.stderr
    assert not updated.rendered("app").exists()
    assert updated.rendered("kettle").exists()


def test_uninstall_keeps_the_settings_of_an_excluded_stacklet(updated, tmp_path, monkeypatch):
    """Given two started stacklets. When the admin uninstalls all but one.
    Then only the settings of that one stay."""
    # Uninstall asks Homebrew where the global `stack` command is.
    brew = tmp_path / "bin" / "brew"
    brew.parent.mkdir()
    brew.write_text(f'#!/bin/sh\necho "{tmp_path}"\n')
    brew.chmod(0o755)
    monkeypatch.setenv("PATH", str(brew.parent), prepend=os.pathsep)
    assert updated.stack("up", "core", "app").returncode == 0

    ran = updated.stack("uninstall", "--yes", "--not", "app")

    assert ran.returncode == 0, ran.stderr
    assert [p.name for p in (updated.root / ".stack" / "env").iterdir()] == ["app.env"]
