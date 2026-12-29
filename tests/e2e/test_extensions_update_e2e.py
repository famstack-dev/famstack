"""An installed extension follows its repo, on a real instance.

The extension's repo is on the stack's own Forgejo. `./stack extensions`
fetches it over HTTP, as it does any repo outside the catalog. The extension
runs one container, and its environment tells which version runs.
"""

from __future__ import annotations

import os
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.e2e.conftest import core_setting

NAME, CONTAINER = "kettle", "stack-kettle"

MANIFEST = f"""\
id          = "{NAME}"
name        = "Kettle"
description = "A made-up extension for the tests"
version     = "0.1.0"
"""
# No image is pulled for the test, because the docs stacklet uses this one too.
COMPOSE = f"""\
name: {CONTAINER}
services:
  {CONTAINER}:
    container_name: {CONTAINER}
    image: docker.io/valkey/valkey:8.1-alpine
    restart: unless-stopped
    environment:
      KETTLE_WATER: "%s"
    networks:
      - stack
networks:
  stack:
    external: true
"""


@dataclass
class Repo:
    """The extension's repo: a working copy that pushes to Forgejo.

        repo.gets_a_commit(water="cold")    # the new commit's id
    """

    url: str
    push_to: str
    folder: Path

    def gets_a_commit(self, *, water: str) -> str:
        (self.folder / "stacklet.toml").write_text(MANIFEST, encoding="utf-8")
        (self.folder / "docker-compose.yml").write_text(COMPOSE % water, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "--quiet", "--message", f"feat: use {water} water")
        self.git("push", "--quiet", self.push_to, "main")
        return self.git("rev-parse", "HEAD")

    def git(self, *args: str) -> str:
        """Run git as Lisa, without the hooks and the identity of this Mac."""
        lisa = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
                for key, value in (("NAME", "Lisa Simpson"), ("EMAIL", "lisa@springfield.example"))}
        return subprocess.run(
            ["git", "-C", str(self.folder), "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
            check=True, capture_output=True, text=True, timeout=60, env={**os.environ, **lisa}).stdout.strip()


@pytest.fixture
def repo(code, scope, tmp_path) -> Repo:
    """The extension's repo, with its first commit."""
    name = scope.tag(NAME)
    url = code.create_repo(name)
    scope.on_cleanup.append(lambda _: code.delete_repo(name))
    folder = tmp_path / "kettle-repo"
    folder.mkdir()
    made = Repo(url, url.replace("://", f"://{code.admin_user}:{code.admin_password}@"), folder)
    made.git("init", "--quiet", "--initial-branch", "main")
    made.gets_a_commit(water="cold")
    return made


@pytest.fixture
def installed(repo, test_stack, tmp_path) -> Path:
    """The folder of the extension, installed from its repo and never started.

    It goes into a folder of the test, because the default one is in the home
    of the person who runs the tests."""
    extensions = tmp_path / "extensions"
    with core_setting(f'extension_dirs = ["{extensions}"]'):
        _stack(test_stack, "extensions", "add", repo.url, "--yes")
        yield extensions / NAME
        _stack(test_stack, "destroy", NAME, "--yes")
    # `up` of the extension gave the bot runner this test's folder.
    _stack(test_stack, "up", "core")


def _stack(test_stack, *args: str) -> str:
    """What `./stack <args>` printed. It must work."""
    answer = test_stack.run(*args)
    assert answer.get("ok"), answer
    return answer.get("_stdout", "")


def _commit_of(folder: Path) -> str:
    return tomllib.loads((folder / ".source.toml").read_text(encoding="utf-8"))["commit"]


def _files(folder: Path) -> dict[str, tuple[bytes, int]]:
    """The content and the time of the last write of each file in `folder`."""
    return {str(path.relative_to(folder)): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in folder.rglob("*") if path.is_file()}


def test_an_update_brings_the_new_commit_and_up_runs_it(installed, repo, test_stack):
    """Given an installed extension whose repo gets a new commit.
    When the admin runs `./stack extensions update` and `./stack up`.
    Then the folder is at that commit, and the container runs its version."""
    newest = repo.gets_a_commit(water="hot")
    assert _commit_of(installed) != newest

    _stack(test_stack, "extensions", "update", NAME, "--yes")

    assert _commit_of(installed) == newest
    assert (installed / "docker-compose.yml").read_text(encoding="utf-8") == COMPOSE % "hot"

    _stack(test_stack, "up", NAME)

    env = subprocess.run(["docker", "exec", CONTAINER, "printenv", "KETTLE_WATER"],
                         capture_output=True, text=True, timeout=30)
    assert env.stdout.strip() == "hot", env


def test_without_a_new_commit_nothing_changes(installed, test_stack):
    """Given an installed extension whose repo has no new commit.
    When the admin runs `./stack extensions update`.
    Then it says that the extension is up to date, and writes no file."""
    before = _files(installed)

    said = _stack(test_stack, "extensions", "update", NAME, "--yes")

    assert NAME in said and "up to date" in said
    assert _files(installed) == before
