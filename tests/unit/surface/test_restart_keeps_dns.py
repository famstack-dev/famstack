"""`./stack restart` keeps infra running, because it serves DNS for the house.

In domain mode infra runs AdGuard, the DNS server of every device in the
house and often of the Mac itself. A restart stops its targets together
and starts them together. With infra among them, nothing in the house
resolves a name until infra's turn in the start comes. The Mac cannot
pull an image in that time either. A restart therefore leaves infra
running and recreates it in place once the other stacklets are up. Only a restart
with `--with-snapshot` stops it, because its snapshot needs it stopped.

The tests run `./stack` as the admin does, as a process of its own
(`python -m stack`). The checkout is a fabricated git repository with
three stacklets: `docs`, `infra` and `photos`. All three run the first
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
            (folder / "stacklet.toml").write_text(f'id = "{sid}"\nname = "{sid}"\n')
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
    started with the others in dependency order, as before: its snapshot
    needs it stopped, and the admin asked for that stop."""
    ran = checkout.stack("restart", "--with-snapshot", "--yes")

    assert ran.code == 0, ran.err + ran.out
    steps = checkout.steps()
    assert stopped(steps, "infra"), steps
    assert ups(steps) == ["docs", "infra", "photos"], steps


def test_a_restart_with_infra_stopped_does_not_start_it(checkout):
    """Given infra is stopped (port mode, or stopped by the admin), when
    the admin runs `./stack restart` with no argument, then the restart
    touches only what runs and never starts infra."""
    checkout.docker.running(docs="running", infra="stopped", photos="running")

    ran = checkout.stack("restart", "--yes")

    assert ran.code == 0, ran.err + ran.out
    assert "infra" not in [sid for sid, _ in checkout.steps()]
    assert checkout.docker.state_of("infra") == "stopped"
