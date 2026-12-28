"""What the instance is: the commands that report.

    ./stack status            # the system and each stacklet
    ./stack list              # the stacklets, and what runs stale code
    ./stack logs photos       # one stacklet's container logs

`doctor` and `update` import `running_version_of` from here, because each
command must name the same version. What `./stack`
tells about the Mac is in `host.py`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .. import app as menubar_app, docker, listing, render, update_restart
from ..prompt import BOLD, DIM, GREEN, ORANGE, RED, RESET, TEAL
from ..secrets import hide_secrets
from ..updater import Checkout, running_version
from ..version import VERSION
from .common import print_error, print_json, refuse


# ── Version, list and status ──────────────────────────────────────────────────

def running_version_of(stck) -> str:
    """The version to show a human: the tag, plus how far past it we are.

    Every surface that prints a version goes through here, because `version`,
    `doctor`, `update` and `list` must agree about what is running.
    """
    checkout = Checkout(stck.root)
    return running_version(checkout.describe() if checkout.is_git() else "", VERSION)


def handle_version(stck, args):
    print(f"{stck.product_name()} {running_version_of(stck)}")


def print_source_version(stck) -> None:
    """`./stack --version`: the version in the source and the commit.
    `stck` is None outside a checkout."""
    name = stck.product_name() if stck else "stack"
    commit = Checkout(stck.root).short_commit() if stck else "unknown"
    print(f"{name} {VERSION} ({commit})")


def print_list(result: dict, stck=None) -> None:
    """Stacklet list with status colors."""
    if not result.get("stacklets"):
        print("\n  No stacklets found.\n")
        return
    listing.print_rows(result)
    version_info = f"  {DIM}{running_version_of(stck)}{RESET}" if stck else ""
    print(f"  {result.get('online', 0)}/{result.get('total', 0)} online{version_info}")
    stale = result.get("stale", [])
    if stale:
        update_restart.print_restart_call_to_action(stale)
        print()
    else:
        print(f"  {DIM}stack up <id> to start a stacklet{RESET}\n")


def handle_list(stck, args):
    print_list(listing.list_stacklets(stck), stck)


def print_status(result: dict) -> None:
    """Rich status overview: system info + stacklet list."""
    name = result.get("name", "stack")
    version = result.get("version", "?")
    commit = result.get("commit", "")
    runtime = result.get("runtime", "?")
    docker_v = result.get("docker_version", "?")
    host = result.get("host", {})
    data_dir = result.get("data_dir", "")

    # Shorten data_dir for display
    home = str(Path.home())
    display_data = data_dir.replace(home, "~", 1) if data_dir.startswith(home) else data_dir

    col = 14
    print()
    # The version already carries the commit when the checkout is past a
    # tag. The commit is not repeated, because it would read as a second answer.
    suffix = "" if commit and commit in version else f" ({commit})"
    print(f"  {ORANGE}{BOLD}{name}{RESET} {DIM}{version}{suffix}{RESET}")
    print()

    print(f"  {BOLD}System{RESET}")
    # First, because it is what the admin comes for most: the address the
    # other devices of the house open.
    home_url = result.get("home_url", "")
    if home_url:
        print(f"    {DIM}{'Home address':<{col}}{RESET}{home_url}")
    print(f"    {DIM}{'Runtime':<{col}}{RESET}{runtime} (Docker {docker_v})")
    mem_total = host.get("memory_total_gb")
    mem_used = host.get("memory_used_gb")
    if mem_total and mem_used:
        print(f"    {DIM}{'RAM':<{col}}{RESET}{mem_used} / {mem_total} GB")
    disk_free = host.get("disk_free_gb")
    disk_pct = host.get("disk_used_pct")
    if disk_free is not None:
        color = RED if disk_pct > 90 else ORANGE if disk_pct > 80 else ""
        reset = RESET if color else ""
        print(f"    {DIM}{'Disk':<{col}}{RESET}{color}{disk_pct}% used{reset}, {disk_free} GB free")
    print(f"    {DIM}{'Data':<{col}}{RESET}{display_data}")
    print()

    # Stacklet list
    if result.get("stacklets"):
        print(f"  {BOLD}Stacklets{RESET}")
        listing.print_rows(result)
        online = result.get("online", 0)
        total = result.get("total", 0)
        print(f"  {online}/{total} online")
        print(f"  {DIM}stack up <id> to start a stacklet{RESET}")

    print(f"\n  {DIM}Run ./stack help for commands{RESET}\n")


def handle_status(stck, args):
    preferred = stck._cfg("core", "runtime", "orbstack")
    docker.init_runtime(preferred)
    result = listing.system_status(stck)
    print_status(result)


# ── One stacklet: its environment and its logs ────────────────────────────────

def print_env(result: dict) -> None:
    """Rendered environment variables."""
    if "error" in result:
        print_error(result)
        return
    print()
    for k, v in sorted(result.get("env", {}).items()):
        print(f"  {k}={v}")
    print()


def env_result(stck, stacklet: str, show: bool = False) -> dict:
    """The rendered env of one stacklet, or an error for an unknown one.

    Its secrets are hidden unless `show`, which only `stack env --show`
    sets: the host API has no way to ask for it.
    """
    try:
        env = render.env(stck, stacklet)
    except ValueError as e:
        return {"error": str(e)}
    return {"stacklet": stacklet,
            "env": env if show else hide_secrets(env, stck.secrets.all().values())}


def handle_env(stck, args):
    print_env(env_result(stck, args.stacklet, args.show))


def handle_logs(stck, args):
    stacklet = stck._find_stacklet(args.stacklet)
    if not stacklet:
        refuse(f"'{args.stacklet}' not found")
    compose_file = docker.find_compose_file(Path(stacklet["path"]))
    if not compose_file:
        refuse(f"No compose file for {args.stacklet}")
    code, stdout, stderr = docker.compose(
        compose_file, Path(stacklet["env_file"]), "logs", "--tail", str(args.tail), "--no-color")

    output = stdout or stderr

    if args.grep:
        output = "\n".join(
            line for line in output.splitlines()
            if args.grep in line
        )

    if args.json:
        print(json.dumps({"ok": True, "lines": output.splitlines() if output else [], "count": len(output.splitlines()) if output else 0}))
    else:
        print(output)


# ── The runtime, and the menu bar app ─────────────────────────────────────────

def handle_init(stck, args):
    ok, err = docker.check_docker()
    if err:
        # No Docker at all: guide to OrbStack
        print(f"\n  {ORANGE}Docker is not running.{RESET}\n")
        print("  famstack uses OrbStack as its container runtime.")
        print("  It's fast, lightweight, and built for macOS.\n")
        print(f"  Install it from {TEAL}https://orbstack.dev{RESET}")
        print(f"  or run: {TEAL}brew install orbstack{RESET}\n")
        print(f"  Then run {TEAL}./stack init{RESET} again.\n")
        sys.exit(1)

    print(f"  {GREEN}✓{RESET} {ok}")

    preferred = stck._cfg("core", "runtime", "orbstack")
    status, warning = docker.init_runtime(preferred)
    if status is None:
        refuse(warning)
    if warning:
        # Docker works but OrbStack not available
        print(f"  {ORANGE}⚠{RESET}  {status}")
        print()
        print("  famstack is tested with OrbStack only.")
        print("  Docker Desktop can cause high CPU usage and a sluggish system.\n")
        print(f"  Install OrbStack from {TEAL}https://orbstack.dev{RESET}")
        print(f"  or run: {TEAL}brew install orbstack{RESET}\n")
        print("  famstack will use it automatically once installed.\n")
    else:
        print(f"  {GREEN}✓{RESET} {status}")

    ok, err = docker.ensure_network()
    if err:
        refuse(err)
    print(f"  {GREEN}✓{RESET} {ok}")

    stck.data.mkdir(parents=True, exist_ok=True)
    print(f"  {GREEN}✓{RESET} Data directory: {stck.data}")

    (stck.root / ".stack").mkdir(exist_ok=True)
    print(f"  {GREEN}✓{RESET} Runtime state ready")


APP_VERBS = {"install": "build the menu bar app from this checkout and put it in Applications"}


def handle_app(stck, args):
    """The menu bar app. `install` builds it here and installs it. Running
    it again after `stack update` updates it. Without a verb, the verbs."""
    if not args.verb:
        report = {"commands": APP_VERBS}
        if args.json:
            print_json(report)
            return
        print()
        for verb, what in APP_VERBS.items():
            print(f"  {TEAL}./stack app {verb}{RESET}  {DIM}{what}{RESET}")
        print()
        return
    if args.verb not in APP_VERBS:
        refuse(f"Unknown verb '{args.verb}'. Use: {', '.join(APP_VERBS)}")

    if not args.json:
        print("\n  Building the menu bar app (about a minute)...")
    result = menubar_app.install(stck.root, open_after=not args.json)
    if "error" in result:
        print_error(result)
        sys.exit(1)
    if args.json:
        print_json(result)
        return
    print(f"  {GREEN}\u2713{RESET}  Installed {TEAL}{result['installed']}{RESET}")
    print(f"  {DIM}It sits in the menu bar. Setup \u2192 Connection picks this Mac "
          f"or another one over SSH.{RESET}\n")
