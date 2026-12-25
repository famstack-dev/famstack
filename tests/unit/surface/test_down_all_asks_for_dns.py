"""`./stack down all` asks before it stops infra, because infra serves DNS.

In domain mode infra runs AdGuard, the DNS server of every device in the
house that uses the Mac as its DNS. `down all` stops every running
stacklet, so it takes name resolution away until infra is up again. When
infra runs, the command therefore asks once. `--yes` skips the question.
Without a terminal and without `--yes` it stops nothing and exits 1,
because nobody can answer. With infra stopped (port mode) it asks nothing.

The tests run `./stack` as a process of its own (`python -m stack`) on a
fabricated checkout with three stacklets: `docs`, `infra` and `photos`.
Docker is the stand-in `docker_with_projects`, which follows `compose up`
and `compose stop`. The terminal is a pseudo terminal that the test
answers. Each test runs one `./stack` process, about a second.
"""

from __future__ import annotations

import os
import pty
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.docker_projects_answer import stacklet_of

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
    """A checkout and an instance whose three stacklets all run."""

    def __init__(self, root: Path, docker, stacklets=STACKLETS):
        self.root, self.docker = root / "checkout", docker
        self.instance, self.data = root / "instance", root / "data"
        for sid in stacklets:
            folder = self.root / "stacklets" / sid
            folder.mkdir(parents=True)
            (folder / "stacklet.toml").write_text(f'id = "{sid}"\nname = "{sid}"\n')
            (folder / "docker-compose.yml").write_text(
                f"name: stack-{sid}\nservices:\n  {sid}:\n    image: busybox\n"
                f"    container_name: stack-{sid}\n")
            (self.data / sid).mkdir(parents=True)
        (self.instance / ".stack").mkdir(parents=True)
        for sid in stacklets:
            (self.instance / ".stack" / f"{sid}.setup-done").touch()
        (self.instance / "stack.toml").write_text(
            f'[core]\nname = "stack"\ndomain = ""\nhost = "127.0.0.1"\n'
            f'data_dir = "{self.data}"\nextension_dirs = []\n'
            'timezone = "America/Chicago"\nlanguage = "en"\n')
        (self.instance / "users.toml").write_text('[[users]]\nid = "homer"\nrole = "admin"\n')
        (self.instance / ".stack" / "secrets.toml").write_text('global__ADMIN_PASSWORD = "donuts"\n')

    def stack(self, *args: str, answer: str | None = None) -> Ran:
        """`./stack <args>` from the checkout. Without `answer` its stdin is
        no terminal; with it the process has a terminal that types `answer`."""
        env = {**os.environ, "PYTHONPATH": str(REPO / "lib"), "STACK_DIR": str(self.instance)}
        argv = [sys.executable, "-m", "stack", *args]
        if answer is None:
            done = subprocess.run(argv, cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=STACK_SECONDS)
            return Ran(done.returncode, done.stdout, done.stderr)
        master, slave = pty.openpty()
        try:
            os.write(master, answer.encode())
            done = subprocess.run(argv, cwd=self.root, env=env, stdin=slave,
                                  capture_output=True, text=True, timeout=STACK_SECONDS)
        finally:
            os.close(master)
            os.close(slave)
        return Ran(done.returncode, done.stdout, done.stderr)

    def stopped(self) -> set[str]:
        """The stacklets Docker got a compose `stop` or `down` for."""
        found = set()
        for argv in self.docker.commands():
            if argv[:1] == ["compose"] and ("stop" in argv or "down" in argv):
                found.add(stacklet_of(argv))
        return found


@pytest.fixture
def checkout(tmp_path, docker_with_projects) -> Checkout:
    docker = docker_with_projects(**{sid: "running" for sid in STACKLETS})
    docker.follows_compose()
    return Checkout(tmp_path, docker)


def test_without_a_terminal_and_without_yes_nothing_stops(checkout):
    """Given infra runs and stdin is no terminal, when a script runs
    `./stack down all`, then nothing stops, the exit code is 1 and the
    message names `--yes`."""
    ran = checkout.stack("down", "all")

    assert ran.code == 1, ran.out + ran.err
    assert "--yes" in ran.out + ran.err
    assert checkout.stopped() == set()
    assert all(checkout.docker.state_of(sid) == "running" for sid in STACKLETS)


def test_yes_stops_everything_without_a_question(checkout):
    """Given infra runs, when the admin runs `./stack down all --yes`,
    then every stacklet stops, infra included, and nothing is asked."""
    ran = checkout.stack("down", "all", "--yes")

    assert ran.code == 0, ran.out + ran.err
    assert checkout.stopped() == set(STACKLETS)


def test_a_yes_in_a_terminal_stops_everything_after_naming_the_dns(checkout):
    """Given infra runs, when the admin runs `./stack down all` in a
    terminal and answers yes, then the question says that infra serves
    DNS, and every stacklet stops."""
    ran = checkout.stack("down", "all", answer="y\n")

    assert ran.code == 0, ran.out + ran.err
    assert "DNS" in ran.out
    assert checkout.stopped() == set(STACKLETS)


def test_a_no_in_a_terminal_stops_nothing(checkout):
    """Given infra runs, when the admin answers no, then nothing stops
    and the command says so."""
    ran = checkout.stack("down", "all", answer="n\n")

    assert ran.code == 0, ran.out + ran.err
    assert "DNS" in ran.out
    assert checkout.stopped() == set()
    assert all(checkout.docker.state_of(sid) == "running" for sid in STACKLETS)


def test_with_infra_stopped_everything_else_stops_without_a_question(checkout):
    """Given infra is not running (port mode), when a script runs
    `./stack down all` with no terminal and no `--yes`, then the other
    stacklets stop."""
    checkout.docker.running(docs="running", infra="stopped", photos="running")

    ran = checkout.stack("down", "all")

    assert ran.code == 0, ran.out + ran.err
    assert checkout.stopped() == {"docs", "photos"}


def test_down_of_named_stacklets_asks_nothing(checkout):
    """Given infra runs, when a script runs `./stack down docs infra`,
    then both stop with no question, as before."""
    ran = checkout.stack("down", "docs", "infra")

    assert ran.code == 0, ran.out + ran.err
    assert checkout.stopped() == {"docs", "infra"}
