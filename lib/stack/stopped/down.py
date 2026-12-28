"""`stack down`: stop stacklets and remember which ones it stopped.

`handle_down` is the command. Before it stops anything it adds the ids it
finds running to the list in `stack.stopped`, which a bare `stack up`
starts again. A bare `stack down` is `down all`. It lives beside the list
because both are one action of the admin. `stack.cli` dispatches to it.
`CLI` and the core refresh are imported inside the functions, because
`stack.cli` imports this module.
"""

from __future__ import annotations

import sys

from .. import runs
from ..cli.common import _many_ids, _notify, _server_room_lines, print_error
from ..prompt import DIM, GREEN, RESET
from ..snapshot import restart_cli
from . import add


def handle_down(stck, args):
    """`stack down [<id>...|all]`: record the running ids, then stop them."""
    from ..cli import CLI
    cli = CLI(stck)
    if not args.stacklet:
        args.stacklet = ["all"]
    ids = _many_ids(args)
    # One run at a time, the core refresh at the end included (`stack.runs`).
    # `all` also holds the stacklets it does not stop, without a run of
    # them (`runs.reserve`). A run outside the queue (a preparation)
    # therefore refuses it. Their last runs stay as they were.
    if ids or args.stacklet != "all":
        named = ids or [args.stacklet]
        with cli.holding(named):
            # Listed inside the run: a run refused with exit 75 changes nothing.
            add(stck.instance_dir, sorted(stck.running_ids() & set(named)))
            _down_in_its_run(stck, cli, args, ids)
        return
    running = restart_cli.confirm_down_all(stck, args.yes)
    resting = [st["id"] for st in stck.discover() if st["id"] not in running]
    with runs.reserve(stck.instance_dir, resting), cli.holding([]):
        add(stck.instance_dir, sorted(running))
        _down_in_its_run(stck, cli, args, ids)


def _down_in_its_run(stck, cli, args, ids) -> None:
    """`handle_down` once its run holds its locks."""
    from ..cli import _refresh_core
    if ids:
        result = cli.down_many(ids)
        if not result.get("ok"):
            print_error({"error": result.get("error") or "Some stacklets failed to stop",
                         "problems": [e["stacklet"] for e in result.get("errors", [])]})
            sys.exit(1)
        for sid in result["stopped"]:
            print(f"  {GREEN}✓{RESET} {sid}: stopped")
        if "core" not in ids:
            _refresh_core(stck, ids[0])
        return

    if args.stacklet == "all":
        result = cli.down("all")
        stopped = result.get("stopped", [])
        if not result.get("ok"):
            print_error({"error": "Some stacklets failed to stop",
                         "problems": [f"{e['stacklet']}" for e in result.get("errors", [])]})
            sys.exit(1)
        if not stopped:
            print(f"  {DIM}Nothing was running.{RESET}")
            return
        for sid in stopped:
            print(f"  {GREEN}✓{RESET} {sid}: stopped")
        return

    stacklet = stck._find_stacklet(args.stacklet)
    name = stacklet.get("name", args.stacklet) if stacklet else args.stacklet

    result = cli.down(args.stacklet)
    if result.get("ok"):
        print(f"  {GREEN}✓{RESET} {args.stacklet}: stopped")
        if args.stacklet != "messages":
            _notify(stck, _server_room_lines(stck)["stopped"].format(name=name))
        _refresh_core(stck, args.stacklet)
    else:
        print_error(result)
        sys.exit(1)
