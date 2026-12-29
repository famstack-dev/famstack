"""A Forgejo of a test's own, for what only Forgejo can answer.

Only a real Forgejo shows what its API and its git server do. Examples are
the first commit of a new repository and a clone of an empty one.

A test module starts a Forgejo here with the image and the environment that
the code stacklet ships. Both are read from the stacklet, because a copy
would get out of date. The install is done and there is an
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

from tests.integration.shipped_forgejo import code_env, code_image

ADMIN, PASSWORD = "stackadmin", "only-for-this-test-7f3a"


def _has_docker() -> bool:
    try:
        subprocess.run(["docker", "info"], capture_output=True, timeout=5, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return True


needs_docker = pytest.mark.skipif(not _has_docker(), reason="Docker not available")


@contextmanager
def running_forgejo(container: str, *, env: dict[str, str] | None = None,
                    data: Path | None = None, network: str | None = None,
                    new: bool = True) -> Iterator[str]:
    """The address of a Forgejo in the container `container`, with its
    install done and the admin `ADMIN`. It is removed on the way out.

    `env` changes single settings of the shipped environment. `data` is
    the folder for Forgejo's data. `new=False` makes no admin, because the
    data of an earlier start has one. `network` is a Docker network to join."""
    subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)
    settings = {**code_env(), **(env or {})}
    _docker("run", "-d", "--name", container, "-p", "127.0.0.1::3000",
            *(part for key, value in settings.items() for part in ("-e", f"{key}={value}")),
            *(["-v", f"{data}:/data"] if data else []),
            *(["--network", network] if network else []),
            code_image(), timeout=600)
    try:
        url = "http://" + _docker("port", container, "3000/tcp").splitlines()[0]
        _wait_until_up(url, container)
        if new:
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
