"""An Open WebUI of a test's own, as the chatai stacklet runs it.

Its image and environment are what `docker compose config` makes of the
shipped compose file with the environment `stack up chatai` renders. A
setting that the compose file does not pass on is therefore missing here too.

    with running_chatai("stack-test-chatai", data=tmp_path) as url:
        ...                       # "http://127.0.0.1:49153"

The caller names the container, and Docker picks the port. The rig's
`stack-chatai` is never touched. The container is always removed afterwards.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from stack.http_json import JsonClient, Unreachable
from tests.springfield import REPO, make_stack, write_instance

# A start takes one to two minutes, and a loaded Mac takes several times that.
START_SECONDS = 600
# The image is several GB, and `docker run` pulls it when the Mac has none.
PULL_SECONDS = 1800


@contextmanager
def running_chatai(container: str, *, data: Path) -> Iterator[str]:
    """The address of an Open WebUI that keeps its data in the folder `data`.
    A second start on the same folder is a restart of an installed one."""
    service = _shipped_service(data)
    _remove(container)
    settings = [part for key, value in service["environment"].items() for part in ("-e", f"{key}={value}")]
    try:
        _docker("run", "-d", "--name", container, "-p", "127.0.0.1::8080", *settings,
                "-v", f"{data / 'chatai'}:/app/backend/data", service["image"], timeout=PULL_SECONDS)
        url = "http://" + _docker("port", container, "8080/tcp").splitlines()[0]
        _wait_until_up(url, container)
        yield url
    finally:
        _remove(container)


def _shipped_service(data: Path) -> dict:
    """The stacklet's one service, as compose resolves it for the Simpsons."""
    env = make_stack(write_instance(data)).env("chatai")
    config = subprocess.run(
        ["docker", "compose", "-f", str(REPO / "stacklets" / "chatai" / "docker-compose.yml"),
         "config", "--format", "json"],
        check=True, capture_output=True, text=True, env={**os.environ, **env}, timeout=60).stdout
    return json.loads(config)["services"]["stack-chatai"]


def _wait_until_up(url: str, container: str) -> None:
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        try:
            if JsonClient(url, timeout=5).get("/health").ok:
                return
        except Unreachable:
            pass
        time.sleep(1)
    raise AssertionError(f"Open WebUI did not answer at {url}: {_docker('logs', container)[-2000:]}")


def _remove(container: str) -> None:
    subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)


def _docker(*args: str, timeout: int = 120) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True,
                          timeout=timeout).stdout.strip()
