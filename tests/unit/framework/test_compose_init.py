"""A service whose PID 1 is famstack's own program runs with an init.

A detached `git maintenance` process, started by a fetch or a commit, is
handed to the container's PID 1 when its parent exits. Python, uvicorn or
a shell script as PID 1 never reaps a child it did not start, so each
finished process stays a zombie. The memory curator collected about 4 a
minute until the per-user process limit of the host was full, and every
process of that user, Forgejo's too, failed to start.

`init: true` in a compose service makes Docker run a reaping init as PID 1.
This test checks each service whose image the stacklet builds. A service
whose image brings its own init, or whose PID 1 is a program that starts
no children, is listed in `_OWN_INIT` or `_NO_ORPHANS` with its reason.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

# Services whose image runs tini as its entrypoint.
_OWN_INIT = {
    "stack-memory-wiki": "Dockerfile entrypoint is tini",
}

# Services whose PID 1 starts no child processes.
_NO_ORPHANS = {
    "stack-infra-caddy": "PID 1 is Caddy, which starts no child processes",
}


def _built_services() -> dict[str, dict]:
    """Map `<compose file>:<service>` to its definition, for built images."""
    found = {}
    for path in sorted(REPO_ROOT.glob("stacklets/*/docker-compose*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for name, service in (data.get("services") or {}).items():
            if "build" in service:
                found[f"{path.relative_to(REPO_ROOT)}:{name}"] = service
    return found


def test_built_services_are_found():
    # Guard the guard: the three services named by the fix must be seen.
    names = {key.split(":")[1] for key in _built_services()}
    assert {"stack-memory-curator", "stack-core-bot-runner", "stack-core-tools"} <= names


def test_exemptions_name_built_services():
    # An entry for a renamed or removed service would exempt nothing.
    names = {key.split(":")[1] for key in _built_services()}
    assert (_OWN_INIT.keys() | _NO_ORPHANS.keys()) <= names


def test_built_services_run_with_an_init():
    exempt = _OWN_INIT.keys() | _NO_ORPHANS.keys()
    offenders = [
        key
        for key, service in _built_services().items()
        if key.split(":")[1] not in exempt and service.get("init") is not True
    ]
    assert not offenders, (
        "services built by famstack without `init: true` (finished child "
        "processes stay as zombies):\n" + "\n".join(f"  {k}" for k in offenders)
    )
