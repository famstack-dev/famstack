"""The install, and the family the instance is for.

    ./stack                                      # the installer, on a new Mac
    ./stack install --family simpsons.toml --yes # the install that asks nothing
    ./stack family set --from simpsons.toml      # who the instance is for

The steps of the install are in `stack.installer`, and the rules for a
family file are in `stack.family`. This module is their command line.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .. import family
from ..prompt import BOLD, DIM, GREEN, RESET, TEAL
from ..users import family_display_name
from .common import create_stack, print_error, print_json, read_input, refuse


# ── Install ───────────────────────────────────────────────────────────────────

def installing(repo_root, instance_dir) -> bool:
    """Whether a bare `./stack` is the installer: the checkout's own
    instance with no stack.toml yet, or an install that stopped before it
    finished (`installer.unfinished`). An instance that
    STACK_DIR names elsewhere shows its status, because the installer
    writes into the checkout."""
    if not instance_dir or Path(instance_dir).resolve() != Path(repo_root).resolve():
        return False
    if not (instance_dir / "stack.toml").exists():
        return True
    from ..installer import unfinished
    return unfinished(create_stack(repo_root, instance_dir))


def handle_install(stck, args):
    """The wizard, or with `--family <file>` the install that asks nothing."""
    if args is not None and (args.family or args.yes):
        if not args.family:
            refuse("--yes installs from a family file: add --family <file>")
        from ..installer import install_from_file
        if code := install_from_file(stck, Path(args.family), yes=args.yes, pair=not args.no_pair):
            sys.exit(code)
        return

    from ..installer import install

    # Save/restore terminal in case a crash leaves it in raw mode
    saved_term = None
    try:
        import termios
        saved_term = termios.tcgetattr(sys.stdin.fileno())
    except Exception:
        pass

    def restore():
        if saved_term:
            try:
                import termios
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, saved_term)
            except Exception:
                pass

    try:
        install()
    except KeyboardInterrupt:
        restore()
        # Past the first question the install has written stack.toml, and
        # the next `./stack` goes on from there.
        if (stck.instance_dir / "stack.toml").exists():
            print(f"\n\n  {DIM}The install stopped. Run ./stack again to go on with the install.{RESET}\n")
        else:
            print(f"\n\n  {DIM}Cancelled: nothing was changed.{RESET}\n")
    finally:
        restore()


# ── Family ────────────────────────────────────────────────────────────────────

def handle_family(stck, args):
    """`stack family` shows who the instance is for. `stack family set --from
    <file>` writes it, from a TOML or JSON file or from stdin (`-`). The
    rules are in stack.family."""
    if not args.verb:
        report = family.show(stck)
        if args.json:
            print_json(report, ensure_ascii=False)
            return
        print_family(report)
        return
    if args.verb != "set":
        refuse(f"Unknown verb '{args.verb}'. Use: set")
    if not args.source:
        refuse("stack family set needs --from <file>, or --from - to read stdin")
    try:
        text = read_input(args.source)
    except OSError as e:
        refuse(f"Could not read {args.source}: {e.strerror}")

    data, found = family.load(text, args.source)
    result = family.refusal(found) if found else family.set_family(stck, data)
    if args.json:
        print_json(result, ensure_ascii=False)
    elif "error" in result:
        print_error({**result, "problems": family.describe(result["problems"], data)})
    else:
        written = ", ".join(result["changed"]) or "nothing, it was already so"
        print(f"\n  {GREEN}\u2713{RESET}  Saved. Written: {written}")
        print_family(result)
    if "error" in result:
        sys.exit(1)


def print_family(report: dict) -> None:
    """`stack family` for people: the name, the web address, one line each."""
    print()
    if not report["people"] and not report["name"]:
        print(f"  {DIM}Nobody yet. Write the family with "
              f"{TEAL}stack family set --from <file>{RESET}{DIM}.{RESET}\n")
        return
    print(f"  {BOLD}{family_display_name(report['name']) or 'Unnamed'}{RESET}")
    if report["domain"]:
        print(f"  {DIM}Web address{RESET}  {report['domain']}")
    print()
    width = max((len(p["name"]) for p in report["people"]), default=0) + 2
    for p in report["people"]:
        about = ", ".join(x for x in [
            p["relation"], p["words"], "looks after the server" if p["role"] == "admin" else ""] if x)
        print(f"  {p['name']:<{width}}{TEAL}{p['id']:<10}{RESET}{about}")
        print(f"  {'':<{width}}{DIM}{p['email']}{RESET}")
    print(f"\n  {DIM}Change it: {TEAL}stack family set --from <file>{RESET}"
          f"{DIM} (see docs/core-reference.md, 'Who is in the family?'){RESET}\n")
