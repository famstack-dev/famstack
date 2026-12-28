"""Stack CLI: manage your stacklets.

Entry point: main(). Invoked by the ./stack shell wrapper.

This module parses the arguments and runs the command (`DISPATCH`). It
finds the stacklets' own commands, and it prints the help. The commands have
their own modules:

  - `up.py` and `restart.py`: up, restart. `turns.py` has what they share:
    the time before their turn, and how a start ended.
  - `orchestrate.py`: no command, but the class `CLI` that starts and stops
    a stacklet for them.
  - `report.py`: status, list, version, env, logs, init, app
  - `doctor.py`, with `findings.py`: doctor
  - `config.py`: config
  - `host.py`: errors, host
  - `setup.py`: configure, setup, and a stacklet's `prepare`
  - `admin.py`: install, family
  - `update.py` and `extensions.py`: update, extensions

`down` is in `stack.stopped.down`. `destroy` and `uninstall` are in
`stack.removal`.

The imports go one way: `common.py`, then `orchestrate.py`, then the
commands, then this module. No command module imports this module, because
this module imports them.

All framework logic lives in the Stack class. Docker operations use
the docker module.

Stacklet commands (`stacklets/<id>/cli/<cmd>.py`) follow the command
rules in docs/stack-reference.md § CLI Commands. They are named for what
the admin wants, as nouns with verbs. A flag has one meaning. They apply
by default, wait with progress and return a dict.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys

from .. import docker, runs
from ..config_file import StackTomlUnreadable
from ..devices import cli as devices_cli
from ..plugins import plugin_help, plugin_words, stacklet_commands
from ..prompt import ORANGE, TEAL, RED, DIM, BOLD, RESET
from ..removal import handle_destroy, handle_uninstall
from ..secrets import SecretsUnreadable
from ..snapshot import cli as snapshot_cli, lifecycle, rollback_cli
from ..stopped.down import handle_down
from ..version import VERSION
from .admin import handle_family, handle_install, installing
from .common import (
    _notify_up, _stacklet_ids,  # noqa: F401 (imported from here by their tests)
    create_stack, find_instance_dir, find_repo_root, print_error,
)
from .config import config_report, handle_config  # noqa: F401 (config_report: imported from here by its test)
from .doctor import handle_doctor
from .extensions import handle_extensions
from .host import handle_errors, handle_host
from .orchestrate import CLI, refresh_core as _refresh_core  # noqa: F401 (_refresh_core: imported from here by its tests)
from .report import (
    env_result, handle_app, handle_env, handle_init, handle_list, handle_logs, handle_status,
    handle_version, print_status, running_version_of,
    print_list,  # noqa: F401 (imported from here by its test)
)
from .restart import handle_restart
from .setup import handle_configure, handle_setup, prepare
from .turns import print_up_success  # noqa: F401 (imported from here by its test)
from .up import handle_up
from .update import handle_update


def _lifecycle(stck) -> lifecycle.Lifecycle:
    """The stop, the start and the version that `stack snapshot` and
    `stack rollback` get from the command line, because no module of
    `stack.snapshot` imports this one. Asks nothing until a command calls it."""
    cli = CLI(stck)
    return lifecycle.Lifecycle(down=cli.down_many, up=cli.up_many,
                               version=lambda: running_version_of(stck))


# ── Main ──────────────────────────────────────────────────────────────────

DISPATCH = {
    "install": handle_install,
    "uninstall": handle_uninstall,
    "family": handle_family,
    "devices": devices_cli.run,
    "snapshot": lambda s, a: snapshot_cli.run(s, a, _lifecycle(s)),
    "rollback": lambda s, a: rollback_cli.run(s, a, _lifecycle(s)),
    "init": handle_init,
    "up": handle_up,
    "down": handle_down,
    "destroy": handle_destroy,
    "status": handle_status,
    "doctor": handle_doctor,
    "list": handle_list,
    "config": handle_config,
    "env": handle_env,
    "restart": handle_restart,
    "setup": handle_setup,
    "configure": handle_configure,
    "logs": handle_logs,
    "errors": handle_errors,
    "host": handle_host,
    "app": handle_app,
    "version": handle_version,
    "update": handle_update,
    "extensions": handle_extensions,
}

# ── Help ─────────────────────────────────────────────────────────────────

_HELP_COMMANDS = [
    ("Lifecycle", [
        ("up <stacklet>|all",      "Start a stacklet (or 'all' to bring up every installed stacklet)"),
        ("down <stacklet>|all",    "Stop a running stacklet (or 'all' to stop everything running)"),
        ("restart [<stacklet>]",   "Restart what is running stale code (or one stacklet, or 'all')"),
        ("setup <stacklet>",   "Re-run first-time setup (backend detection, accounts, etc.)"),
        ("configure <stacklet>", "Ask or answer a stacklet's setup questions (--answer, --json)"),
        ("destroy <stacklet>", "Remove containers, data, and secrets (Destructive operation)"),
    ]),
    ("Info", [
        ("list",               "Show all stacklets and their status"),
        ("doctor",             "Diagnose problems and print how to fix them"),
        ("config",             "Print stack.toml configuration"),
        ("config admin",       "Print tech admin credentials"),
        ("family",             "Show the family; 'family set --from <file>' writes it"),
        ("devices",            "The paired phones and laptops; 'devices pair <person>' adds a phone, 'devices allow <code>' lets a waiting browser in ('dismiss <code>' ends its request), 'devices remove <id>' removes one, 'devices admin-link' opens the Mac's pages"),
        ("snapshot create <stacklet>", "Stop the stacklet, clone its state into .snapshots/, start it again; 'snapshot list' shows them"),
        ("env <stacklet>",     "Print rendered environment variables, secrets hidden (--show prints them)"),
        ("logs <stacklet>",    "Tail container logs"),
        ("errors [--since 24h]", "Recent error lines across every stacklet"),
        ("host",               "Memory, disk, uptime, and what each stacklet uses"),
    ]),
    ("Setup", [
        ("update [<tag>]",     "Move the checkout to a release (says what to restart)"),
        ("extensions list",    "What the extension catalog offers and what is installed"),
        ("extensions add <id|url>", "Install an extension from the catalog or a git repo"),
        ("extensions update [<id>]", "Update installed extensions from their repo"),
        ("app install",        "Build the menu bar app and put it in Applications"),
        ("install",            "Install: dependency checks, core, then the dashboard"),
        ("install --family <file>", "Install from a family file; with --yes it asks nothing"),
        ("uninstall",          "Remove all services, config, and data"),
        ("init",               "Create Docker network and data directories"),
    ]),
]


def print_help(name="stack", plugin_cmds=None):
    """Colored help screen with grouped commands."""
    print(f"\n  {ORANGE}{BOLD}{name}{RESET} {DIM}— manage your stacklets{RESET}\n")
    print(f"  {BOLD}Usage:{RESET}  {DIM}stack <command> [options]{RESET}\n")

    col = 25
    for group, cmds in _HELP_COMMANDS:
        print(f"  {BOLD}{group}{RESET}")
        for cmd, desc in cmds:
            print(f"    {TEAL}{cmd:<{col}}{RESET}{desc}")
        print()

    if plugin_cmds:
        print(f"  {BOLD}Stacklet Specific{RESET}")
        for sid, cmds in plugin_cmds.items():
            subcmds = ", ".join(cmds)
            print(f"    {TEAL}{sid:<{col}}{RESET}{DIM}{subcmds}{RESET}")
        print()

    print(f"    {TEAL}{'version':<{col}}{RESET}Print version")
    print(f"    {TEAL}{'--help':<{col}}{RESET}Show this help\n")

    print(f"  ⚠  {BOLD}Local network only.{RESET} Never install famstack on a machine reachable")
    print("     from the public internet. Remote access belongs behind a VPN.\n")


# ── Main ──────────────────────────────────────────────────────────────────

class _Watched:
    """Stdout that remembers whether a command wrote anything to it."""

    def __init__(self, stream):
        self._stream, self.wrote = stream, False

    def write(self, text):
        self.wrote = self.wrote or bool(text)
        return self._stream.write(text)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _print_fields(result: dict | None) -> None:
    """A command that printed nothing: its result as `key: value` lines.

    The plugin contract lets a command only return a dict. Without this,
    the terminal and the agent's text surface showed nothing at all.
    """
    for key, value in (result or {}).items():
        if key == "ok" and value is True:
            continue
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        print(f"{key}: {text}")

def _answer_flags(p) -> None:
    """`--answer` and `--answers`, for the commands that take setup answers."""
    p.add_argument("--answer", action="append", metavar="KEY=VALUE",
                   help="Answer a setup question (repeatable)")
    p.add_argument("--answers", metavar="FILE",
                   help="Setup answers as a JSON object, from a file or - for stdin")


def _env_arguments(p) -> None:
    """What `stack env` takes: the stacklet, and `--show` for its secrets."""
    p.add_argument("stacklet")
    p.add_argument("--show", action="store_true", help="Print the secrets too, not (hidden)")


def main():
    """`./stack`: run the command line, and stop plainly on unreadable files.

    A secrets file that cannot be read stops any command that needs a
    secret (`stack.secrets.SecretsUnreadable`). A stack.toml that does not
    parse stops every command (`stack.stack.StackTomlUnreadable`). Nothing has changed then,
    so the person gets the store's message and exit code 1, not a
    traceback; with `--json` the message is also the answer on stdout.
    """
    try:
        _main()
    except (SecretsUnreadable, StackTomlUnreadable) as unreadable:
        if "--json" in sys.argv:
            json.dump({"error": str(unreadable)}, sys.stdout)
            print()
        print_error({"error": str(unreadable)})
        sys.exit(1)


def _main():
    repo_root = find_repo_root()
    instance_dir = find_instance_dir()

    # Fail loudly when STACK_DIR points at a non-existent path. Silently
    # falling back to the default would hide config mistakes.
    if os.environ.get("STACK_DIR") and instance_dir is None:
        print(
            f"  {RED}✗{RESET}  STACK_DIR={os.environ['STACK_DIR']!r} is not a directory",
            file=sys.stderr,
        )
        sys.exit(1)

    # A new Mac, or an install that stopped before core was set up: the
    # wizard, only in a terminal and only when no command is given.
    has_config = instance_dir and (instance_dir / "stack.toml").exists()
    has_command = len(sys.argv) > 1
    if repo_root and not has_command and sys.stdin.isatty() and installing(repo_root, instance_dir):
        stck = create_stack(repo_root, instance_dir)
        handle_install(stck, None)
        return

    # --json: machine-readable output for the bare `stack` / status / list /
    # env paths. The flag is *detected* here but left in argv — stacklet CLI
    # plugins (stack docs classify --json, ...) are free to define --json
    # as their own option. parser.parse_known_args() below is tolerant of
    # unknown flags, so leaving --json in doesn't disrupt top-level parsing.
    json_mode = "--json" in sys.argv

    parser = argparse.ArgumentParser(
        prog="stack", add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--version", action="store_true")

    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("install")
    p.add_argument("--family", metavar="FILE",
                   help="Install from a family file (TOML or JSON) instead of asking")
    p.add_argument("--yes", action="store_true", help="Skip the confirmation")
    p.add_argument("--no-pair", dest="no_pair", action="store_true",
                   help="(--family) end without the QR code that pairs the admin's phone")
    p = sub.add_parser("uninstall")
    p.add_argument("--yes", action="store_true")
    p.add_argument(
        "--not", dest="exclude", nargs="+", default=[], metavar="STACKLET",
        help="Stacklets to preserve (state, data, setup marker all stay)",
    )
    sub.add_parser("init")
    sub.add_parser("status")
    p = sub.add_parser("doctor")
    p.add_argument("--json", action="store_true", help="Output as JSON")
    sub.add_parser("list")
    p = sub.add_parser("config")
    p.add_argument("--json", action="store_true",
                   help="stack.toml and users.toml as JSON, credentials hidden")
    config_sub = p.add_subparsers(dest="config_action")
    config_sub.add_parser("admin")
    sub.add_parser("help")
    sub.add_parser("version")

    p = sub.add_parser("up")
    p.add_argument("stacklet", nargs="*",
                   help="Stacklets to start, space or comma separated, or 'all'; "
                        "none starts what `stack down` stopped")
    p.add_argument("--no-voice", action="store_true",
                   help="(ai) start without the voice container (TTS + Whisper); sets STACK_AI_NO_VOICE=1")
    _answer_flags(p)
    p.add_argument("--events", action="store_true",
                   help="Report each step as a line of JSON on stdout, then the result")
    p = sub.add_parser("down")
    p.add_argument("stacklet", nargs="*",
                   help="Stacklets to stop, space or comma separated, or 'all' (the default)")
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("destroy")
    p.add_argument("stacklet", nargs="+", help="Stacklets to destroy, space or comma separated")
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("restart")
    p.add_argument("stacklet", nargs="*", default=None,
                   help="Stacklets to restart (space or comma separated), "
                        "'all', or nothing for whatever is running stale code")
    p.add_argument("--yes", action="store_true", help="Skip the confirmation")
    p.add_argument("--with-snapshot", action="store_true", help="Take a snapshot before a new release starts")
    p = sub.add_parser("update")
    p.add_argument("tag", nargs="?", default=None,
                   help="Release to move to (default: the newest release; a pre-release "
                        "only when this checkout already runs one)")
    p.add_argument("--dry-run", action="store_true",
                   help="Show the plan and stop. Still fetches tags, "
                        "or the answer would be as stale as your last fetch")
    p.add_argument("--yes", action="store_true", help="Skip the confirmation")
    p.add_argument("--with-snapshot", action="store_true", help="Take a snapshot before each restart")
    p.add_argument("--no-restart", action="store_true", help="Only move the checkout")
    p = sub.add_parser("extensions")
    ext_sub = p.add_subparsers(dest="extensions_action")
    ext_sub.add_parser("list")
    p = ext_sub.add_parser("add")
    p.add_argument("source", help="A catalog id, or a git URL")
    p.add_argument("id", nargs="?", default=None,
                   help="Which extension, for a repo that holds several")
    p.add_argument("--yes", action="store_true",
                   help="Install from a repo other than the catalog without asking "
                        "(the warning is still printed)")
    p = ext_sub.add_parser("update")
    p.add_argument("ids", nargs="*", metavar="id",
                   help="Extensions to update (default: every one installed from a repo)")
    p.add_argument("--yes", action="store_true",
                   help="Update from a repo other than the catalog without asking "
                        "(the warning is still printed)")
    p = sub.add_parser("setup"); p.add_argument("stacklet")
    p = sub.add_parser("configure")
    p.add_argument("stacklet")
    p.add_argument("--json", action="store_true",
                   help="Never ask: print the next form, or {\"ready\": true} once applied")
    _answer_flags(p)
    _env_arguments(sub.add_parser("env"))
    p = sub.add_parser("logs")
    p.add_argument("stacklet")
    p.add_argument("--tail", default=200, type=int)
    p.add_argument("--grep", default=None, help="Filter log lines with grep pattern")
    p.add_argument("--json", action="store_true", help="Output as JSON")
    p = sub.add_parser("errors")
    p.add_argument("--since", default="24h", help="How far back to look: 30m, 24h, 168h")
    p.add_argument("--json", action="store_true", help="Output as JSON")
    p = sub.add_parser("app")
    p.add_argument("verb", nargs="?", default=None, help="install")
    p.add_argument("--json", action="store_true", help="Output as JSON")
    p = sub.add_parser("host")
    p.add_argument("--json", action="store_true", help="Output as JSON")
    devices_cli.add_parser(sub)
    snapshot_cli.add_parser(sub)
    rollback_cli.add_parser(sub)
    p = sub.add_parser("family")
    p.add_argument("verb", nargs="?", default=None, help="set")
    p.add_argument("--from", dest="source", metavar="FILE",
                   help="(set) the family as a TOML or JSON file, or - for stdin")
    p.add_argument("--json", action="store_true", help="Output as JSON")

    # Stacklet CLI plugins
    stacklet_cmds = {}
    stck = None
    if repo_root:
        stck = create_stack(repo_root, instance_dir)
        stacklet_cmds = stacklet_commands(stck)
        # Help is read from the plugin files, about 40 ms for all of them, and
        # only shown for `stack <id>` and `--help`: a command that runs reads none.
        argv = sys.argv[1:]
        help_for = argv[0] if argv and ("-h" in argv or "--help" in argv or len(argv) == 1) else None
        for sid, cmds in stacklet_cmds.items():
            sp = sub.add_parser(sid)
            sp_sub = sp.add_subparsers(dest="action")
            for cmd_name, mod_path in cmds.items():
                # Surface each plugin's own HELP + docstring so
                # `stack <id>` lists commands with a one-liner and
                # `stack <id> <cmd> --help` prints its usage + examples.
                short, full = plugin_help(mod_path) if sid == help_for else (None, None)
                sp_sub.add_parser(
                    cmd_name, help=short,
                    description=full,
                    formatter_class=argparse.RawDescriptionHelpFormatter,
                )

    args, _remaining = parser.parse_known_args()

    if args.version:
        name = stck.product_name() if stck else "stack"
        sha = stck._git_commit() if stck else "unknown"
        print(f"{name} {VERSION} ({sha})")
        return

    if args.help:
        name = stck.product_name() if stck else "stack"
        print_help(name, stacklet_cmds or None)
        sys.exit(0)

    if not args.command:
        if repo_root and has_config:
            stck = create_stack(repo_root, instance_dir)
            preferred = stck._cfg("core", "runtime", "orbstack")
            docker.init_runtime(preferred)
            result = stck.status()
            if json_mode:
                json.dump(result, sys.stdout, indent=2, default=str)
                print()
            else:
                print_status(result)
            return
        name = stck.product_name() if stck else "stack"
        print_help(name, stacklet_cmds or None)
        sys.exit(0)

    if not repo_root:
        print(f"  {RED}✗{RESET}  Can't find stack directory", file=sys.stderr)
        sys.exit(1)

    stck = create_stack(repo_root, instance_dir)

    # Pin all docker commands to the configured runtime context, picked
    # on the first one: most commands never run docker.
    docker.prefer_runtime(stck._cfg("core", "runtime", "orbstack"))

    # JSON mode — read-only queries only
    _JSON_COMMANDS = {"status", "list", "env"}
    if json_mode and args.command in _JSON_COMMANDS:
        if args.command == "status":
            json.dump(stck.status(), sys.stdout, indent=2, default=str)
            print()
            return
        if args.command == "list":
            result = stck.list()
        else:
            result = env_result(stck, args.stacklet, args.show)
        json.dump(result, sys.stdout, indent=2, default=str)
        print()
        return

    # Dispatch
    handler = DISPATCH.get(args.command)
    if (args.command in stacklet_cmds and getattr(args, "action", None) == "prepare"
            and stck.prepares(args.command)):
        # A stacklet's preparation is the framework's run (`prepare`), not
        # a plugin: it holds the stacklet's run lock.
        handler = lambda stck, args: prepare(stck, args.command, json_mode)  # noqa: E731
    if handler:
        try:
            handler(stck, args)
        except runs.AlreadyRunning as busy:
            # Busy is not failed: its own exit code, so a caller can tell.
            # With --json the refusal is the answer on stdout, with who runs
            # the stacklet, because the host API relays stdout and no exit code.
            if json_mode:
                json.dump(busy.as_result(), sys.stdout, default=str)
                print()
            else:
                print_error({"error": str(busy), "problems": busy.hints()})
            sys.exit(runs.EXIT_ALREADY_RUNNING)
        return

    # Stacklet CLI plugins
    if args.command in stacklet_cmds:
        action = getattr(args, "action", None)
        if not action:
            parser.parse_args([args.command, "--help"]); return
        if json_mode:
            # The plugin contract: a command returns a dict and the framework
            # renders it. With --json that dict is the only thing on stdout;
            # what the command prints for people goes to stderr, and the flag
            # is taken out of the arguments before the command reads them.
            _remaining = plugin_words(_remaining)
            sys.argv = plugin_words(sys.argv)
            with contextlib.redirect_stdout(sys.stderr):
                result = stck.run_cli_command(args.command, action, _remaining)
            json.dump(result or {}, sys.stdout, indent=2, default=str)
            print()
            if result and "error" in result:
                sys.exit(1)
            return
        watched = _Watched(sys.stdout)
        with contextlib.redirect_stdout(watched):
            result = stck.run_cli_command(args.command, action, _remaining)
        if result and "error" in result:
            print_error(result); sys.exit(1)
        if not watched.wrote:
            _print_fields(result)
        return

    print_help(stck.product_name(), stacklet_cmds or None)
    sys.exit(1)
