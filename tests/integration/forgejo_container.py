"""A Forgejo of a test's own, for what only Forgejo can answer.

Only a real Forgejo shows what its API and its git server do. Examples are
the first commit of a new repository and a clone of an empty one.

A test module starts a Forgejo here with the image that the code stacklet
ships. The image name comes from the stacklet's compose file, because a
copy of it would get out of date. The install is done and there is an
admin, but no organization and no repository. A test makes its
repositories through the code under test. A repository made here would
hide what that code asks Forgejo for.

    pytestmark = needs_docker

    @pytest.fixture(scope="module")
    def forgejo():
        with running_forgejo("stack-test-card-write-forgejo") as forgejo:
            yield forgejo        # its address, "http://127.0.0.1:49153"

Each module names its own container, and Docker picks the port. The rig's
`stack-code` is therefore never touched. The container is always removed
afterwards.
"""

from __future__ import annotations

import subprocess
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).parent.parent.parent

ADMIN, PASSWORD = "stackadmin", "only-for-this-test-7f3a"


def _has_docker() -> bool:
    try:
        subprocess.run(["docker", "info"], capture_output=True, timeout=5, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return True


needs_docker = pytest.mark.skipif(not _has_docker(), reason="Docker not available")


def code_image() -> str:
    """The Forgejo image the code stacklet runs."""
    compose = yaml.safe_load((REPO_ROOT / "stacklets" / "code" / "docker-compose.yml").read_text())
    return compose["services"]["stack-code"]["image"]


@contextmanager
def running_forgejo(container: str) -> Iterator[str]:
    """The address of a fresh Forgejo in the container `container`, with its
    install done and the admin `ADMIN`. It is removed on the way out."""
    subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)
    _docker("run", "-d", "--name", container, "-p", "127.0.0.1::3000",
            "-e", "FORGEJO__security__INSTALL_LOCK=true",
            "-e", "FORGEJO__database__DB_TYPE=sqlite3",
            code_image(), timeout=600)
    try:
        url = "http://" + _docker("port", container, "3000/tcp").splitlines()[0]
        _wait_until_up(url, container)
        _docker("exec", "-u", "git", container, "forgejo", "admin", "user", "create",
                "--username", ADMIN, "--password", PASSWORD, "--email", "stackadmin@local",
                "--admin", "--must-change-password=false")
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)


# ── Docker ───────────────────────────────────────────────────────────────

def _docker(*args: str, timeout: int = 120) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True,
                          timeout=timeout).stdout.strip()


def _wait_until_up(url: str, container: str) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/healthz", timeout=2) as resp:
                if resp.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise AssertionError(f"Forgejo did not answer at {url}: {_docker('logs', container)[-2000:]}")
