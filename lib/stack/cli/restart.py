"""`./stack restart`: stop and start inside one run.

    ./stack restart              # what runs code the checkout has moved past
    ./stack restart photos docs  # these, stopped together before any starts
    ./stack restart all          # everything

Each form keeps its run locks across the stop and the start, because no
other run may slip in between. The images are ready before anything stops.
Infra stays up and is recreated last (`restart_cli.KEPT_RUNNING`).
"""

from __future__ import annotations

import html
import sys

from .. import compose_images, listing, runs
from ..devices import cli as devices_cli, first_pairing, notice as devices_notice
from ..prompt import BOLD, DIM, GREEN, RED, RESET, TEAL, confirm
from ..snapshot import restart_cli
from .common import _many_ids, print_error
from .orchestrate import CLI
from .turns import counting, ended_with, failed_to_start, left, print_up_success, restart_run


def handle_restart(stck, args):
    """`stack restart`: down and up, inside the run locks of what it
    restarts, because no other run may slip in between the two."""
    cli = CLI(stck)
    with_snapshot = getattr(args, "with_snapshot", False)
    ids = _many_ids(args) if args.stacklet else []

    # No argument: restart exactly what is running code the checkout has
    # moved past. `all` stays the sledgehammer for when you want the lot.
    if not args.stacklet:
        _restart_stale(stck, cli, yes=getattr(args, "yes", False), with_snapshot=with_snapshot)
    elif ids:
        _restart_named(stck, cli, ids, with_snapshot)
    elif args.stacklet == "all":
        _restart_all(stck, cli, with_snapshot)
    else:
        _restart_one(stck, cli, args.stacklet, with_snapshot)


def _restart_named(stck, cli, ids: list[str], with_snapshot: bool) -> None:
    """Stop the lot before starting any, as `all` does, because a start
    against a dependency that is about to go down would fail."""
    with restart_run(stck, cli._known(ids), cli._known(ids)) as unprepared:
        ids = left(ids, unprepared)
        taken, result = _stop_then_start(stck, cli, cli._known(ids), ids, lambda: ids, with_snapshot)
    restart_cli.keep_and_say(stck, taken)
    _say_restarted(stck, result, unprepared)


def _restart_all(stck, cli, with_snapshot: bool) -> None:
    """Whole-stack restart: stop everything running, then bring up every
    installed stacklet. Each phase has its own dependency order (reverse
    for down, forward for up), because no service may talk to one that is
    down."""
    print(f"\n  Restarting {TEAL}the whole stack{RESET}...\n", file=sys.stderr)
    installed = cli.installed()
    # What it stops or starts gets a run. The other stacklets are held
    # without one (`runs.reserve`), because their run logs must stay as they
    # were. `down all` does the same.
    touched = sorted(set(installed) | set(stck.running_ids()))
    resting = [st["id"] for st in stck.discover() if st["id"] not in touched]
    with runs.reserve(stck.instance_dir, resting), \
            restart_run(stck, touched, []) as unprepared:
        taken, result = _stop_then_start(
            stck, cli, touched, left(installed, unprepared),
            lambda: left(sorted(stck.running_ids()), unprepared), with_snapshot)
    restart_cli.keep_and_say(stck, taken)
    _say_restarted(stck, result, unprepared)


def _restart_one(stck, cli, sid: str, with_snapshot: bool) -> None:
    """One stacklet, with the banner that `stack up` ends with."""
    with restart_run(stck, [sid], cli._known([sid])):
        compose_images.ready_or_exit(stck, cli, [sid], [sid])
        before = restart_cli.record_or_exit(stck, [sid], with_snapshot)
        down_result = restart_cli.stop_unless_kept(stck, cli, sid, with_snapshot)
        taken = restart_cli.take_or_exit(stck, before)
        restart_cli.stopped_or_exit(stck, [sid], down_result)
        result = cli.up(sid)
    restart_cli.keep_and_say(stck, taken)
    if "error" in result:
        print_error(result)
        sys.exit(1)
    print_up_success(result, stck)
    _tell_how_to_pair(stck, [sid])


def _restart_stale(stck, cli, yes=False, with_snapshot=False):
    """Restart the stacklets whose containers predate the code on disk.

    Only the ones it can prove: a container stamped with the commit it
    was started from. A stacklet whose containers carry no stamp is left
    running and named, because silently skipping it is how someone
    concludes the update was applied when it was not.
    """
    stale = _stale_or_said(stck)
    if not stale:
        return
    if not yes and sys.stdin.isatty():
        if not confirm(f"Restart {len(stale)} stacklet(s)?"):
            print(f"  {DIM}Aborted{RESET}\n")
            return

    # Stopped together and started together, as `restart a b` does. The
    # migrations then run after every stale stacklet is back, in dependency
    # order. Infra is recreated last, after them.
    with restart_run(stck, stale, stale) as unprepared:
        ids = left(stale, unprepared)
        taken, result = _stop_then_start(stck, cli, stale, ids, lambda: ids, with_snapshot)
        result = counting(result, unprepared)
    failed = {e["stacklet"]: e["result"].get("error", "") for e in result["errors"]}
    for sid in stale:
        if sid in failed:
            print(f"  {RED}✗{RESET} {sid}: {failed[sid]}")
        else:
            print(f"  {GREEN}✓{RESET} {sid}: restarted")

    print()
    restart_cli.keep_and_say(stck, taken)
    _tell_how_to_pair(stck, [sid for sid in stale if sid not in failed])
    if failed:
        sys.exit(1)


def _stale_or_said(stck) -> list[str]:
    """The stacklets that run old code, after naming them and those
    nobody can tell for. Empty when everything is current, and said so."""
    listed = listing.list_stacklets(stck)
    stale = listed.get("stale", [])
    running = {s["id"] for s in listed["stacklets"] if s.get("online") or s.get("starting")}
    unknown = sorted(running - set(stale) - set(stck.started_commits()))

    if not stale:
        print(f"\n  {GREEN}✓{RESET}  Everything running is on the current code.")
        if unknown:
            print(f"  {DIM}Cannot tell for: {', '.join(unknown)}. "
                  f"Run stack up <id> if you changed its config.{RESET}")
        print()
        return []

    print(f"\n  {BOLD}Restarting{RESET} {TEAL}{', '.join(stale)}{RESET} "
          f"{DIM}(running code the checkout has moved past){RESET}")
    if unknown:
        print(f"  {DIM}Not touched, no commit stamp to compare: "
              f"{', '.join(unknown)}{RESET}")
    print()
    return stale


def _stop_then_start(stck, cli, held: list[str], ids: list[str],
                     to_stop, with_snapshot: bool) -> tuple:
    """Stop several stacklets and start `ids`, inside a run that holds
    `held`: (the snapshot taken or None, the result of the start). `to_stop`
    is a function that gives the ids to stop.

    The images are ready before the stop, and the snapshot is recorded
    before it and taken after it. Each step exits 1 when it fails. `to_stop`
    is asked just before the stop, because the images can take minutes.
    """
    compose_images.ready_or_exit(stck, cli, held, ids)
    before = restart_cli.record_or_exit(stck, ids, with_snapshot)
    down_result = restart_cli.stop_all_but_kept(stck, cli, to_stop(), with_snapshot)
    taken = restart_cli.take_or_exit(stck, before)
    restart_cli.stopped_or_exit(stck, held, down_result)
    return taken, restart_cli.start_then_recreate(stck, cli, ids, with_snapshot)


def _say_restarted(stck, result: dict, unprepared: dict[str, dict]) -> None:
    """The end of `restart a b` and `restart all`. Exits 1 when a stacklet
    did not start or was not prepared."""
    if not result.get("ok"):
        failed_to_start(counting(result, unprepared))
        sys.exit(1)
    for sid in result["started"]:
        print(f"  {GREEN}✓{RESET} {sid}: restarted")
    _tell_how_to_pair(stck, result["started"])
    if ended_with(result, unprepared)[1]:
        sys.exit(1)


def _tell_how_to_pair(stck, restarted):
    """The end of a restart that brought core up on an install with a
    family and no paired device (`stack.devices.first_pairing`): the
    Server room hears once where to pair, and the terminal shows what
    changed, the first admin's QR code where someone looks at it (the
    installer's own last step, without its wait for the phone, and the
    command that shows a new code), the command for the others and the
    one that opens the Mac's pages. Says nothing when `restarted` has no core,
    a device is paired or there is no family.

    The admin key itself is never printed here: the restart's output may
    go to a log or a pipe. `stack devices admin-link` prints it on request.
    """
    # Here and not at the top, because the installer is needed only for this.
    from .. import installer

    root = stck.instance_dir
    if "core" not in restarted or not first_pairing.needed(root):
        return
    if not first_pairing.told(root):
        language = (stck.config.get("core") or {}).get("language", "")
        text = first_pairing.server_room_text(language)
        sent = devices_cli.send_notice(stck, {"text": text, "html": html.escape(text),
                                              "mentions": devices_notice.admins(root)})
        if sent["sent"]:
            first_pairing.remember_told(root)
    print(f"\n  {first_pairing.INTRO}\n")
    # The code is shown without waiting for the phone: a restart that waits
    # for a scan nobody makes looks hung for the code's 10 minutes. Its
    # last line names the command that shows a new code.
    if sys.stdout.isatty():
        installer._pair_the_admins_phone(stck, wait=False)
    else:
        print(f"  {first_pairing.your_phone_line(root)}")
    if others := first_pairing.others_line(root):
        print(f"  {others}")
    print(f"  {first_pairing.ADMIN_LINK_LINE}\n")
