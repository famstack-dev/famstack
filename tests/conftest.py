"""Git repositories in the states that break a sync loop.

A healthy temp repo, cloned once, proves only the happy path. A remote can
also stop working: a moved host, an expired token, a history re-created
underneath the clone. A sync can then fail every thirty seconds for a long
time, and no test on a healthy repo notices.

These fixtures build the unhealthy states instead. They live here rather
than beside one stacklet's tests because nothing about them is specific to
memory. Any stacklet that keeps a working copy in sync with Forgejo (the
docs mirror, anything that follows) can borrow them as they are.

    git_healthy_clone            local and remote agree
    git_unrelated_history_clone  remote repo re-created, no merge base

Each yields a `GitPair(remote, local)` of paths, and each is a
throwaway copy the test may wreck.

Every state is built once per session and copied per test. Spawning git
costs about 150ms a call here, and building the repositories from scratch
for each of a dozen tests takes most of a minute. The copies take
milliseconds. `_build_*` below is still the readable definition of each
state, and runs once.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest


# ── Git as a fresh machine has it ──────────────────────────────────────
#
# Tests run git in throwaway repositories, and git reads the config of
# whoever runs them: `pull.rebase = true` in ~/.gitconfig makes the
# curator's `git pull --ff-only` refuse a dirty index, and a harness that
# passes `safe.bareRepository = explicit` in GIT_CONFIG_* refuses every
# bare stand-in for Forgejo. So git here reads no global or system config
# and no config from the environment; each test repository sets what it
# needs. Set at import, so every worker and every subprocess inherits it.

os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
for _name in [n for n in os.environ
              if n == "GIT_CONFIG_PARAMETERS" or n.startswith(("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_",
                                                              "GIT_CONFIG_VALUE_"))]:
    del os.environ[_name]


@dataclass
class GitPair:
    """A bare "server" repo and a working copy cloned from it."""

    remote: Path
    local: Path


def _git(*args: str, cwd: Path | None = None) -> str:
    """Run git, failing the test loudly with git's own words."""
    result = subprocess.run(
        ["git", *args], cwd=str(cwd) if cwd else None,
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def _init_working_copy(path: Path) -> None:
    """Give a clone an identity and no signing.

    The developer running the suite may well have commit signing on
    globally; the container these paths actually run in has no global
    config at all. Pinning both here keeps the fixture the same repo on
    either machine.
    """
    _git("config", "user.email", "test@famstack.local", cwd=path)
    _git("config", "user.name", "Test", cwd=path)
    _git("config", "commit.gpgsign", "false", cwd=path)


def _commit(repo: Path, name: str, text: str, message: str) -> str:
    target = Path(repo) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    _git("add", ".", cwd=repo)
    _git("commit", "-m", message, cwd=repo)
    return _git("rev-parse", "HEAD", cwd=repo)


def _seed_bare(bare: Path, workdir: Path, text: str) -> None:
    """Create a bare repo carrying one root commit on `main`."""
    _git("init", "--bare", "--initial-branch=main", str(bare))
    _git("clone", str(bare), str(workdir))
    _init_working_copy(workdir)
    _commit(workdir, "README.md", text, "seed")
    _git("push", "origin", "main", cwd=workdir)


def _build_healthy(root: Path) -> None:
    """A working copy that agrees with its remote. The baseline."""
    _seed_bare(root / "remote.git", root / "seed", "# vault\n")
    _git("clone", str(root / "remote.git"), str(root / "working-copy"))
    _init_working_copy(root / "working-copy")
    shutil.rmtree(root / "seed")


def _build_recreated_remote(root: Path) -> None:
    """A remote repo re-created from nothing: no commit in common."""
    _seed_bare(root / "remote.git", root / "seed", "# new life\n")
    shutil.rmtree(root / "seed")


@pytest.fixture(scope="session")
def _git_states(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("git-states")
    _build_healthy(root / "healthy")
    _build_recreated_remote(root / "recreated")
    return {
        "healthy": root / "healthy",
        "recreated": root / "recreated",
    }


def _checkout(state: Path, into: Path) -> GitPair:
    """Copy a prepared state into a test's own tmp dir."""
    remote, local = into / "remote.git", into / "working-copy"
    shutil.copytree(state / "remote.git", remote)
    shutil.copytree(state / "working-copy", local)
    _git("-C", str(local), "remote", "set-url", "origin", str(remote))
    return GitPair(remote=remote, local=local)


@pytest.fixture
def git_healthy_clone(_git_states, tmp_path) -> GitPair:
    return _checkout(_git_states["healthy"], tmp_path)


@pytest.fixture
def git_unrelated_history_clone(_git_states, tmp_path) -> GitPair:
    """The clone's remote was wiped and re-created: two histories, no
    merge base, and no amount of rebasing can bridge them."""
    pair = _checkout(_git_states["healthy"], tmp_path)
    recreated = tmp_path / "recreated.git"
    shutil.copytree(_git_states["recreated"] / "remote.git", recreated)
    _git("-C", str(pair.local), "remote", "set-url", "origin", str(recreated))
    return GitPair(remote=recreated, local=pair.local)


# ── Web capture fixtures ──────────────────────────────────────────────
#
# Real pages, captured from the live sites the web plan measured, so a
# detector cannot be tuned against HTML that was written to satisfy it.
# `tests/fixtures/web/README.md` records where each came from and what
# was stripped. Both test trees use these: the gate lives in the
# framework, the extractor that calls it lives in a stacklet.

_WEB_FIXTURES = Path(__file__).parent / "fixtures" / "web"


@pytest.fixture(scope="session")
def web_fixture():
    """Load a captured page by name (no `.html` suffix)."""
    def _load(name: str) -> str:
        path = _WEB_FIXTURES / f"{name}.html"
        if not path.exists():
            available = ", ".join(sorted(p.stem for p in _WEB_FIXTURES.glob("*.html")))
            raise FileNotFoundError(f"no web fixture {name!r}; have: {available}")
        return path.read_text(encoding="utf-8")

    return _load


@pytest.fixture(scope="session")
def extracted():
    """Run the real tier-2 extraction over fixture HTML.

    Tests assert on what trafilatura actually produces rather than on a
    stand-in for it, so a library upgrade that changes extraction shows
    up here instead of in production.
    """
    from stack.web.fetch import extract_body

    def _extract(html: str, **kwargs) -> str:
        return extract_body(html, **kwargs) or ""

    return _extract
