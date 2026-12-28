"""`./stack config`: the instance's settings, without its credentials.

    ./stack config            # stack.toml as written
    ./stack config --json     # stack.toml and users.toml, credentials hidden
    ./stack config admin      # the tech admin's login

`stack.secrets.hide_credentials` hides a credential by the name of its key.
`./stack configure` shows a stacklet's settings through it too.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

from ..prompt import BOLD, RED, RESET, TEAL
from ..secrets import hide_credentials
from ..users import TECH_ADMIN_EMAIL, TECH_ADMIN_USERNAME, get_admin_password
from .common import print_json


def _read_toml(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def config_report(instance_dir: Path) -> dict:
    """stack.toml and users.toml as written, without their credentials.

    The raw files, not resolved values: a key the admin left out is absent
    here and its default applies. Both paths are included so a reader can
    open the file to change it.
    """
    stack_toml = instance_dir / "stack.toml"
    users_toml = instance_dir / "users.toml"
    return {
        "stack_toml": str(stack_toml),
        "users_toml": str(users_toml),
        "config": hide_credentials(_read_toml(stack_toml)),
        "users": hide_credentials(_read_toml(users_toml).get("users", [])),
    }


def handle_config(stck, args):
    """Config subcommands. Bare 'stack config' prints stack.toml."""
    action = getattr(args, "config_action", None)
    if action == "admin":
        _config_admin(stck)
        return
    if getattr(args, "json", False):
        print_json(config_report(stck.instance_dir), default=str)
        return
    path = stck.instance_dir / "stack.toml"
    if not path.exists():
        print("  No stack.toml found.")
        return
    print(path.read_text())


def _config_admin(stck):
    """Print tech admin credentials."""
    password = get_admin_password(stck.secrets)
    if not password:
        print(f"  {RED}✗{RESET}  No admin password found. Run 'stack install' first.", file=sys.stderr)
        sys.exit(1)
    if not sys.stdout.isatty():
        print(password)
        return
    print(f"\n  {BOLD}Tech Admin{RESET}\n")
    print(f"  {'Username:':<12}{TEAL}{TECH_ADMIN_USERNAME}{RESET}")
    print(f"  {'Email:':<12}{TEAL}{TECH_ADMIN_EMAIL}{RESET}")
    print(f"  {'Password:':<12}{TEAL}{password}{RESET}\n")
