"""`./stack doctor`: what is wrong with the instance, and what to type to fix it.

    ./stack doctor           # each finding with its fix, exit 1 on an error
    ./stack doctor --json    # the version, a summary and the findings

The checks are pure rules in `stack.doctor`. This module asks Docker and the
stacklets for what the rules need, and prints the answer. `findings.py` does
the same for the settings, the Mac and the release. It is a file of its own,
because the two together import 16 modules.
"""

from __future__ import annotations

import sys
from dataclasses import asdict
from pathlib import Path

from .. import docker, doctor, env_file, listing, retired, stopped
from ..manifests import extension_dirs
from ..migrations import MigrationError
from ..prompt import BOLD, DIM, GREEN, ORANGE, RED, RESET, TEAL
from . import findings as checks
from .common import print_json
from .report import running_version_of


def handle_doctor(stck, args):
    """Diagnose the instance: what is wrong, and what to type to fix it.

    `status` answers "is it up?". When it isn't, this answers "why?".
    Exits 1 on an error, because an agent or a script gates on it.
    """
    docker.init_runtime(stck._cfg("core", "runtime", "orbstack"))
    listed = listing.list_stacklets(stck)
    findings = _stacklet_findings(stck, listed)
    findings += checks.of_settings(stck, retired.findings(stck.config, listed["replaced_extensions"]))
    findings += checks.of_the_mac(stck)
    position, release = checks.of_the_release(stck)
    findings = release + findings

    if args.json:
        print_json({
            "version": running_version_of(stck),
            "summary": doctor.summarise(findings),
            "findings": [asdict(f) for f in findings],
        })
    else:
        print()
        if position:
            print(f"  {ORANGE}{BOLD}{stck.product_name()}{RESET} "
                  f"{DIM}{running_version_of(stck)}{RESET}\n")
        _print_findings(findings)
    if any(f.is_error for f in findings):
        sys.exit(1)


def _stacklet_findings(stck, listed: dict) -> list:
    """The findings about the stacklets: their containers, credentials,
    migrations, sign-in and rendered settings left in their folders.
    `listed` is the answer of `list_stacklets`."""
    discovered = stck.discover()
    stacklets = sorted(s["id"] for s in discovered)
    manifests = {s["id"]: s["manifest"] for s in discovered}
    expected = _compose_env(discovered)

    def missing_secrets(stacklet_id):
        """Declared credentials the secret store cannot produce.

        `required_secrets` names them the way a stacklet's own hooks do,
        without the namespace prefix, so the manifest reads the same as
        the `ctx.secret("API_TOKEN")` call that consumes it.
        """
        required = manifests.get(stacklet_id, {}).get("required_secrets", [])
        return [name for name in required if not stck.secret(stacklet_id, name)]

    taken_down = [sid for sid in stopped.read(stck.instance_dir) if sid in stacklets]
    found = doctor.diagnose(
        stacklets,
        lambda container: expected.get(container, {}),
        docker.containers_for,
        docker.container_env,
        missing_secrets=missing_secrets,
        stale=listed.get("stale", []),
        stale_host_api=listed.get("host_api_stale", False),
        migrations=lambda stacklet_id: _migrations(stck, stacklet_id),
        stopped=frozenset(taken_down),
    )
    if taken_down:
        found.append(doctor.check_stopped(taken_down))
    found += doctor.check_oidc(
        [s["id"] for s in discovered if "oidc_provider" in s["manifest"]],
        {c["stacklet"]: bool(c["client_id"] and c["client_secret"])
         for c in stck.oidc_clients()},
        running={sid for sid in stacklets if docker.containers_for(sid)},
    )
    return found + doctor.check_env_in_trees(
        env_file.left_in([stck.root / "stacklets", *extension_dirs(stck)]))


def _compose_env(discovered: list[dict]) -> dict[str, dict]:
    """What compose would give each service now, keyed by container name.

    A container is compared with this and not with the stacklet's rendered
    env, because a value that compose overrides on purpose is not drift.
    """
    expected = {}
    for s in discovered:
        compose_file = docker.find_compose_file(Path(s["path"]))
        if compose_file:
            expected.update(docker.compose_service_env(compose_file, Path(s["env_file"])))
    return expected


def _migrations(stck, stacklet_id: str) -> tuple:
    """Pending, failed and newer-than-checkout migrations, as data."""
    try:
        status = stck.migrations(stacklet_id).status()
    except MigrationError as e:
        return [], {f"{stacklet_id}/migrations": str(e)}, []
    return ([(m.key, m.summary) for m in status.pending], status.failed, status.newer)


def _print_findings(findings: list) -> None:
    """Each finding with its fix, then the summary."""
    if not findings:
        print(f"  {GREEN}✓{RESET}  {doctor.summarise(findings)}\n")
        return
    for finding in findings:
        mark = f"{RED}✗{RESET}" if finding.is_error else f"{ORANGE}⚠{RESET}"
        print(f"  {mark}  {BOLD}{finding.title}{RESET}")
        print(f"     {DIM}{finding.detail}{RESET}")
        # Labelled and copy-pasteable. The `./` goes on here and not in
        # the finding, because a reader of the JSON needs the bare command.
        # A fix that is not a stack command (the stacktests path) stays as
        # written.
        command = (f"./{finding.fix}" if finding.fix.startswith("stack ")
                   else finding.fix)
        print(f"     {DIM}to fix:{RESET} {TEAL}{command}{RESET}\n")
    print(f"  {doctor.summarise(findings)}\n")
