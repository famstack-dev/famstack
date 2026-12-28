"""One row for each stacklet: its state, its addresses and what it waits for.

    rows = list_stacklets(stck)["stacklets"]
    rows[0]["id"], rows[0]["online"], rows[0]["url"]

A row is the stacklet's entry from `stack.manifests` with more keys. `stack
list --json` prints it, and the dashboard and the setup page draw from it.
One listing reads the disk once and asks Docker once.
"""

from __future__ import annotations

from pathlib import Path

from .. import docker, manifests, render, retired
from ..ai.kept_answer import refused
from ..ai.routes import ai_off
from ..configure import FORMS, NOTHING, asking
from ..hooks import HookResolver, build_hook_ctx
from ..live import follow
from . import stale


def list_stacklets(stack) -> dict:
    """All stacklets with their current state, and the counts.

    | State     | Means                                                    |
    |-----------|----------------------------------------------------------|
    | online    | set up and all health checks pass                        |
    | starting  | containers coming up, not yet healthy                    |
    | degraded  | set up but some health checks fail (with hints)          |
    | stopped   | set up, no containers running (without containers: down) |
    | failing   | containers in a crash or restart loop                    |
    | available | never set up                                             |
    """
    rows = stack.discover()
    states = stack.states()
    variables = render.template_vars(stack)
    for row in rows:
        state = states.get(row["id"], "")
        row.update(failing=state == "failing", starting=state == "starting", online=state == "running")
        _add_first_start(stack, row)
        _add_ai_wait(stack, row)
        _add_addresses(stack, row)
        remote = _add_remote(stack, row, variables)
        _add_health(stack, row, variables, remote)
    stale.mark(stack, rows)

    extension_dirs = manifests.extension_dirs(stack)
    return {
        "stacklets": rows,
        "total": len(rows),
        "enabled": sum(row["enabled"] for row in rows),
        "online": sum(row["online"] and not row["degraded"] for row in rows),
        "stale": sorted(row["id"] for row in rows if row["stale"]),
        # Core is stale too when only its host API runs older code. This
        # says which of the two a report should name.
        "host_api_stale": any(row.get("host_api_stale") for row in rows),
        # For a caller that names where the extension rows were loaded from.
        "extension_dirs": [str(d) for d in extension_dirs],
        "replaced_extensions": retired.replaced_extensions(extension_dirs),
    }


def _add_first_start(stack, row: dict) -> None:
    """How a screen can start the stacklet: at a button, through a form, or
    only by naming the terminal's command."""
    manifest, folder = row["manifest"], Path(row["path"])
    # Only for what is not set up, because `on_configure` runs on a first
    # `up` only. The hook's context has no env: rendering it generates the
    # stacklet's secrets, and listing writes nothing. Its questions read
    # `ctx.cfg`. Messages has nothing left to ask once `stack family set`
    # named the chat server.
    how = NOTHING if row["enabled"] else asking(folder, build_hook_ctx(row["id"], stack=stack))
    row["asks_on_first_up"] = how != NOTHING
    # Whether a screen can show and answer the questions (`stack configure
    # --json`), or only the terminal.
    row["asks_in_forms"] = how == FORMS
    # `stack up` starts what asks nothing first (`Stack.starts_first`). It
    # refuses the stacklet until the rest is set up (`waits_for`), which a
    # screen names instead of Add.
    row["requires"] = list(manifest.get("requires", []))
    row["waits_for"] = [] if row["enabled"] else stack.waits_for(row["id"])
    # Whether screens show it at all. The memory sets up Code by itself, for
    # example. Code is listed here and on no page.
    row["dashboard"] = manifest.get("dashboard", True) is not False
    # Its setup needs a person at this Mac, because macOS asks for permission
    # along the way. Screens offer its terminal command, never Add.
    row["attended_setup"] = bool(manifest.get("attended_setup"))
    # A preparation (a Homebrew install, a model download) can take half an
    # hour on a first start. A screen follows it as a run, because a one-line
    # answer cannot say how far it is.
    row["prepares"] = HookResolver(folder).resolve("on_prepare") is not None


def _add_ai_wait(stack, row: dict) -> None:
    """Without an AI for now (`AI_OFF`): whether this is the AI, waits for it
    (`needs_ai`), or runs while parts of it wait (`ai_waits`). Screens name
    the AI then instead of offering a start with nothing to ask."""
    if not ai_off(stack.config):
        return
    manifest = row["manifest"]
    row["ai_off"] = bool(manifest.get("is_the_ai"))
    row["waits_for_ai"] = bool(manifest.get("needs_ai")) and not row["enabled"]
    row["ai_waits"] = bool(manifest.get("ai_waits"))


def _add_addresses(stack, row: dict) -> None:
    """Where a person opens the stacklet: `url` from another device,
    `browser_url` in a browser on this Mac, `urls` for each named port."""
    sid, manifest, subdomain = row["id"], row["manifest"], row["subdomain"]
    # A web app that needs a secure context opens only at `browser_url` over
    # plain HTTP.
    row["secure_context"] = bool(manifest.get("secure_context"))
    if row["port"]:
        # The page below the address, for a service with nothing at its root
        # (oMLX's admin page).
        page = manifest.get("open_path", "")
        row["url"] = render.public_url(stack, sid, row["port"], subdomain) + page
        row["browser_url"] = render.browser_url(stack, sid, row["port"], subdomain) + page
    # The chat's server, which a phone's app connects to, is not its web page.
    if ports := manifest.get("ports"):
        row["urls"] = {name: render.public_url(stack, sid, port, subdomain)
                       for name, port in ports.items()}


def _add_remote(stack, row: dict, variables: dict) -> str:
    """The address of the machine that serves the stacklet, "" for this Mac.

    A manifest's `remote` renders to that address. The row then reports that
    server, whether or not anything of the stacklet runs here.
    """
    remote = render.fill(row["manifest"].get("remote", ""), variables)
    if remote and not remote.startswith("{"):
        row["remote"] = remote
        if row["port"]:
            # The stack's own port serves nothing of that server's page.
            row["browser_url"], row["url"] = render.remote_pages(
                stack, remote, row["manifest"].get("open_path", ""))
        return remote
    # A first start that failed leaves the stacklet not set up. Its last run
    # says why, for a screen that keeps no job of it. Only while the
    # stacklet is to run on this Mac: after a switch to another machine or to
    # no AI, the row shows that route.
    if not row["enabled"] and not row.get("ai_off"):
        row["failed_run"] = follow.failed(stack.instance_dir, row["id"])
    return ""


def _add_health(stack, row: dict, variables: dict, remote: str) -> None:
    """Whether what runs also answers: `degraded`, and why in `health_issues`.

    A stopped or starting stacklet is not asked, because its checks would
    fail. One that `remote` serves is asked anyway, but only the checks
    marked `remote`, unless its containers run here as well.
    """
    row["health_issues"] = issues = []
    runs_here = row["enabled"] and row["online"]
    if runs_here or remote:
        for check in render.health_checks(stack, row["manifest"], variables):
            if not check["url"] or not (runs_here or check.get("remote")):
                continue
            if not docker.check_health(check["url"], headers=check["headers"]):
                issues.append(check["hint"] or f"{check['url']} not reachable")
        # A server that lists its models can still refuse every answer, which
        # the model list does not show. The AI's kept answer to its one
        # question (`stack ai check`) says so while it holds for this `[ai]`.
        if row["manifest"].get("is_the_ai") and not issues and not row.get("ai_off"):
            if why := refused(stack.instance_dir, stack.config.get("ai", {})):
                issues.append(why)
    row["degraded"] = bool(issues)
