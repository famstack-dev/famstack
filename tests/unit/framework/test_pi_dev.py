"""The docker command that `tools/pi-dev` builds.

`pi-dev --dry-run` prints the command instead of running it, so each test
reads the argv a caller's arguments produce. Docker is not involved.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
LAUNCHER = REPO_ROOT / "tools" / "pi-dev" / "pi-dev"


def docker_argv(tmp_path: Path, *args: str) -> list[str]:
    (tmp_path / ".pi").mkdir(exist_ok=True)
    out = subprocess.run(
        [sys.executable, str(LAUNCHER), "--dry-run", "--cwd", str(tmp_path), *args],
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True,
    ).stdout
    return shlex.split(out)


def after_image(argv: list[str]) -> list[str]:
    return argv[argv.index("pi-dev:latest") + 1:]


def test_the_container_resolves_the_hosts_address(tmp_path):
    argv = docker_argv(tmp_path)
    i = argv.index("--add-host")
    assert argv[i + 1] == "host.docker.internal:host-gateway"
    assert i < argv.index("pi-dev:latest")


def test_pi_dev_with_no_arguments_leaves_the_image_command_alone(tmp_path):
    assert after_image(docker_argv(tmp_path)) == []


def test_arguments_go_to_pi(tmp_path):
    argv = docker_argv(tmp_path, "-p", "--provider", "home-mlx", "say ok")
    assert after_image(argv) == ["pi", "-p", "--provider", "home-mlx", "say ok"]


def test_a_leading_pi_is_not_doubled(tmp_path):
    argv = docker_argv(tmp_path, "pi", "-p", "say ok")
    assert after_image(argv) == ["pi", "-p", "say ok"]


def test_the_double_dash_passthrough_still_works(tmp_path):
    argv = docker_argv(tmp_path, "--", "--print", "hi")
    assert after_image(argv) == ["pi", "--print", "hi"]
