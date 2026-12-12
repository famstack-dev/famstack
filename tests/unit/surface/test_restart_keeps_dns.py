"""`./stack restart` keeps infra running, because it serves DNS for the house.

In domain mode infra runs AdGuard, the DNS server of every device in the
house and often of the Mac itself. A restart stops its targets together
and starts them together. With infra among them, nothing in the house
resolves a name until infra's turn in the start comes. The Mac cannot
pull an image in that time either. A restart therefore leaves infra
running and recreates it in place once the other stacklets are up. Only a restart
with `--with-snapshot` stops it, because its snapshot needs it stopped.

Every pull and build of a restart happens before it stops anything. A
build that fails, for example because a registry is down, then stops
nothing, and the old containers keep running. With `--with-snapshot` the
Mac still has DNS while it pulls, and infra starts first after the
snapshot.

The tests run `./stack` as the admin does, as a process of its own
(`python -m stack`). The checkout is a fabricated git repository with
three stacklets: `docs`, `infra` and `photos`. `docs` and `infra` build
an image, `photos` only pulls one. All three run the first
commit. The second commit changes `lib/`, which makes every one of them
stale. Docker is the stand-in `docker_with_projects`, which follows
`compose up` and `compose stop` and records every command. `tmutil` is a
stand-in, because no test may mark a folder of this Mac for Time Machine. Each
test runs one or two `./stack` processes, about a second.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

STACKLETS = ("docs", "infra", "photos")

# The stacklets whose images are built here, as core, infra and memory do.
BUILT = ("docs", "infra")

# How long one `./stack` command may take here.
STACK_SECONDS = 60


@dataclass
class Ran:
    code: int
    out: str
    err: str


class Checkout:
    """A git checkout whose stacklets all run its first commit."""

    def __init__(self, root: Path, docker):
        self.root, self.docker = root / "checkout", docker
        self.instance, self.data = root / "instance", root / "data"
        for sid in STACKLETS:
            folder = self.root / "stacklets" / sid
            folder.mkdir(parents=True)
            build = "build = true\n" if sid in BUILT else ""
            (folder / "stacklet.toml").write_text(f'id = "{sid}"\nname = "{sid}"\n{build}')
            (folder / "docker-compose.yml").write_text(
                f"name: stack-{sid}\nservices:\n  {sid}:\n    image: busybox\n"
                f"    container_name: stack-{sid}\n")
            (self.data / sid).mkdir(parents=True)
        (self.root / "lib").mkdir()
        (self.root / "lib" / "framework.py").write_text("FIRST = 1\n")
        (self.root / ".gitignore").write_text(".env\n")
        self.git("init", "-q", "-b", "main")
        self.commit("first")
        first = self.git("rev-parse", "--short", "HEAD")
        (self.root / "lib" / "framework.py").write_text("SECOND = 2\n")
        self.commit("second")

        (self.instance / ".stack").mkdir(parents=True)
        for sid in STACKLETS:
            (self.instance / ".stack" / f"{sid}.setup-done").touch()
        (self.instance / "stack.toml").write_text(
            f'[core]\nname = "stack"\ndomain = ""\nhost = "127.0.0.1"\n'
            f'data_dir = "{self.data}"\nextension_dirs = []\n'
            'timezone = "America/Chicago"\nlanguage = "en"\n')
        (self.instance / "users.toml").write_text('[[users]]\nid = "homer"\nrole = "admin"\n')
        (self.instance / ".stack" / "secrets.toml").write_text('global__ADMIN_PASSWORD = "donuts"\n')
        docker.commits(**{sid: first for sid in STACKLETS})

    def git(self, *args: str) -> str:
        """git in the checkout, without the hooks or the identity of this Mac."""
        done = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Homer",
             "-c", "user.email=homer@example.com", "-c", "commit.gpgSign=false", *args],
            cwd=self.root, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"chore: {message}")

    def stack(self, *args: str) -> Ran:
        """`./stack <args>` as a process of its own, from the checkout."""
        done = subprocess.run([sys.executable, "-m", "stack", *args], cwd=self.root,
                              env={**os.environ, "PYTHONPATH": str(REPO / "lib"),
                                   "STACK_DIR": str(self.instance)},
                              capture_output=True, text=True, timeout=STACK_SECONDS)
        return Ran(done.returncode, done.stdout, done.stderr)

    def steps(self) -> list[tuple[str, str]]:
        """Each compose `up`, `stop` and `down` Docker got, oldest first,
        as `(stacklet, step)`."""
        found = []
        for argv in self.docker.commands():
            if argv[:1] != ["compose"] or "-f" not in argv:
                continue
            step = next((a for a in argv if a in ("up", "stop", "down")), None)
            if step:
                found.append((Path(argv[argv.index("-f") + 1]).parent.name, step))
        return found

    def image_steps(self) -> list[tuple[str, str]]:
        """Each compose `pull`, `build`, `up`, `stop` and `down` Docker
        got, oldest first, as `(stacklet, step)`."""
        found = []
        for argv in self.docker.commands():
            if argv[:1] != ["compose"] or "-f" not in argv:
                continue
            step = next((a for a in argv if a in ("pull", "build", "up", "stop", "down")), None)
            if step:
                found.append((Path(argv[argv.index("-f") + 1]).parent.name, step))
        return found


@pytest.fixture
def checkout(tmp_path, monkeypatch, docker_with_projects) -> Checkout:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "tmutil").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "tmutil").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
    docker = docker_with_projects(**{sid: "running" for sid in STACKLETS})
    docker.follows_compose()
    return Checkout(tmp_path, docker)


def stopped(steps: list[tuple[str, str]], stacklet: str) -> bool:
    return any(sid == stacklet and step in ("stop", "down") for sid, step in steps)


def ups(steps: list[tuple[str, str]]) -> list[str]:
    return [sid for sid, step in steps if step == "up"]


# ── A restart keeps infra running ────────────────────────────────────────

@pytest.mark.parametrize("argv", [["restart", "--yes"], ["restart", "infra", "docs", "photos"],
                                  ["restart", "all"]],
                         ids=["stale", "ids", "all"])
def test_a_restart_recreates_infra_after_the_others_without_stopping_it(checkout, argv):
    """Given docs, infra and photos run stale code, when the admin runs
    `./stack restart` (bare, with ids that include infra, or `all`),
    then docs and photos are stopped and started, infra is never
    stopped, and infra's containers are recreated after the others are
    up. The house has DNS through the whole restart, except for the
    recreate of infra."""
    ran = checkout.stack(*argv)

    assert ran.code == 0, ran.err + ran.out
    steps = checkout.steps()
    assert not stopped(steps, "infra"), steps
    assert stopped(steps, "docs") and stopped(steps, "photos"), steps
    assert sorted(ups(steps)) == sorted(STACKLETS), steps
    assert ups(steps)[-1] == "infra", steps
    assert all(checkout.docker.state_of(sid) == "running" for sid in STACKLETS)


def test_a_restart_of_infra_alone_recreates_it_in_place(checkout):
    """Given infra runs, when the admin runs `./stack restart infra`,
    then infra is recreated in place and never stopped first."""
    ran = checkout.stack("restart", "infra")

    assert ran.code == 0, ran.err + ran.out
    assert checkout.steps() == [("infra", "up")]


def test_a_restart_without_infra_leaves_it_alone(checkout):
    """Given infra runs, when the admin restarts docs only, then infra
    gets no compose command at all."""
    ran = checkout.stack("restart", "docs")

    assert ran.code == 0, ran.err + ran.out
    assert [sid for sid, _ in checkout.steps()] == ["docs", "docs"]


# ── A snapshot needs infra stopped ───────────────────────────────────────

def test_a_restart_with_a_snapshot_stops_infra_with_the_others(checkout):
    """Given docs, infra and photos run stale code, when the admin runs
    `./stack restart --with-snapshot --yes`, then infra is stopped and
    started with the others: its snapshot
    needs it stopped, and the admin asked for that stop. Infra starts
    first, so the house has DNS again before the others start."""
    ran = checkout.stack("restart", "--with-snapshot", "--yes")

    assert ran.code == 0, ran.err + ran.out
    steps = checkout.steps()
    assert stopped(steps, "infra"), steps
    assert ups(steps) == ["infra", "docs", "photos"], steps


def test_a_restart_with_infra_stopped_does_not_start_it(checkout):
    """Given infra is stopped (port mode, or stopped by the admin), when
    the admin runs `./stack restart` with no argument, then the restart
    touches only what runs and never starts infra."""
    checkout.docker.running(docs="running", infra="stopped", photos="running")

    ran = checkout.stack("restart", "--yes")

    assert ran.code == 0, ran.err + ran.out
    assert "infra" not in [sid for sid, _ in checkout.steps()]
    assert checkout.docker.state_of("infra") == "stopped"


# ── Images are ready before anything stops ───────────────────────────────

@pytest.mark.parametrize("argv", [["restart", "--yes"], ["restart", "--with-snapshot", "--yes"]],
                         ids=["plain", "snapshot"])
def test_a_restart_pulls_and_builds_before_it_stops_anything(checkout, argv):
    """Given docs, infra and photos run stale code, when the admin runs
    `./stack restart`, with or without a snapshot, then each stacklet's
    images are pulled and the built ones built before the first stop,
    and none after it. With a snapshot infra is stopped too, and the Mac
    may resolve names through it, so a pull after the stop could fail."""
    ran = checkout.stack(*argv)

    assert ran.code == 0, ran.err + ran.out
    steps = checkout.image_steps()
    first_stop = next(i for i, (_, step) in enumerate(steps) if step in ("stop", "down"))
    before, after = steps[:first_stop], steps[first_stop:]
    assert {(sid, "pull") for sid in STACKLETS} <= set(before), steps
    assert {(sid, "build") for sid in BUILT} <= set(before), steps
    assert [s for s in after if s[1] in ("pull", "build")] == [], steps


@pytest.mark.parametrize("argv", [["restart", "docs"], ["restart", "docs", "photos", "--yes"],
                                  ["restart", "--yes"], ["restart", "all"],
                                  ["restart", "--with-snapshot", "--yes"]],
                         ids=["one", "ids", "stale", "all", "snapshot"])
def test_a_restart_whose_build_fails_stops_nothing(checkout, argv):
    """Given docs, infra and photos run, and docs's image does not build
    (the registry of its base image is down), when the admin runs
    `./stack restart`, then the build's error is shown, no stacklet is
    stopped or recreated, each still runs, and the command exits 1. No
    snapshot is taken. Before, the restart stopped docs first and left it
    down."""
    checkout.docker.fail("build", "failed to resolve python:3.12-slim", stacklet="docs")

    ran = checkout.stack(*argv)

    assert ran.code == 1, ran.err + ran.out
    assert "failed to resolve python:3.12-slim" in ran.err
    assert "docs" in ran.err
    assert checkout.steps() == [], checkout.steps()
    assert all(checkout.docker.state_of(sid) == "running" for sid in STACKLETS)
    assert not (checkout.data / ".snapshots").exists() or \
        not any((checkout.data / ".snapshots").iterdir())
