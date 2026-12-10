"""Keep the container tests off the containers of a running instance.

The container tests bring stacklets up under fixed container names
(`stack-infra-caddy`, `stack-test`, ...). On a Docker host that already runs
an instance, `stack up` takes those containers over and a teardown removes
them. `tests/integration/conftest.py` takes one snapshot of the `stack-*`
container names before any test runs and calls `guard_items` with it: every
test marked `container_lifecycle` then skips, never fails, and the run warns
once with the names. A teardown therefore only ever removes what the run
created, because nothing of that name existed when it started.

A Docker host that cannot list its containers gives `None`, and the tests
skip too: with no list, nothing proves the host is free of an instance.
"""

from __future__ import annotations

import warnings

import pytest

from stack import docker

MARK = "container_lifecycle"


def skip_reason(snapshot: list[str] | None) -> str | None:
    """Why the container tests skip, or None when the host is free."""
    if snapshot is None:
        return "docker could not list the containers, so a running instance cannot be ruled out"
    if not snapshot:
        return None
    return ("the Docker host runs containers of a stack instance and the test "
            f"would replace and remove them: {', '.join(snapshot)}")


def take_snapshot() -> list[str] | None:
    """The names of the stack's containers on this host, running or stopped;
    None when Docker does not answer.

    Asks the Docker the stack's own commands use (`init_runtime` pins
    OrbStack first), because a terminal on a Mac with Docker Desktop and
    OrbStack can point at the runtime that holds none of the instance."""
    docker.init_runtime()
    if docker.check_docker()[0] is None:
        return None
    return [c["name"] for c in docker.stack_containers()]


def guard_items(items: list, snapshot: list[str] | None) -> None:
    """Skip every item marked `container_lifecycle` when the snapshot is not
    free, and warn once, when there was an item to skip."""
    reason = skip_reason(snapshot)
    marked = [item for item in items if item.get_closest_marker(MARK)]
    if reason is None or not marked:
        return
    for item in marked:
        item.add_marker(pytest.mark.skip(reason=reason))
    warnings.warn(f"{len(marked)} container tests skipped: {reason}", pytest.PytestWarning)
