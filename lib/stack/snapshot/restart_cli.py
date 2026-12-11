"""The snapshot of a restart, as `stack restart` and `stack up` call it.

The restart with `--with-snapshot` (`stack restart` in `stack.cli`, also
as `stack update --with-snapshot` runs it) takes its snapshot in three
calls around its own stop and start. They print
what the restart says and exit 1 when no snapshot was taken. The
decisions are in `stack.snapshot.release`. This module holds the text.
A stacklet whose take failed waits for its snapshot, and
`stack.snapshot.guard` refuses its start until a restart takes it:

    from stack.snapshot import restart_cli

    before = restart_cli.record_or_exit(stck, ["docs"], with_snapshot=True)  # while docs runs
    cli.down_many(["docs"])
    taken = restart_cli.take_or_exit(stck, before)        # nothing starts without it
    cli.up_many(["docs"])
    restart_cli.keep_and_say(stck, taken)                 # the newest 3 stay

`stack down all` uses `KEPT_RUNNING` too: `confirm_down_all` asks before
it stops a stacklet that serves DNS.

A restart without a snapshot keeps infra running (`kept_running`): it
stops the other stacklets (`stop_all_but_kept`, `stop_unless_kept`),
starts them, then recreates infra in place (`start_then_recreate`).
"""

from __future__ import annotations

import sys
from typing import NoReturn

from .. import run_log
from ..prompt import DIM, GREEN, ORANGE, RED, RESET, confirm
from . import pending, release
from .errors import SnapshotError
from .release import Before
from .store import Taken

__all__ = ["confirm_down_all", "keep_and_say", "kept_running", "problem_line", "record_or_exit",
           "start_rank", "start_then_recreate", "stop_all_but_kept", "stop_unless_kept",
           "stopped_or_exit", "take_or_exit"]

# Infra runs AdGuard, the DNS server of the home network and often of the
# Mac. A restart recreates it in place instead of stopping it, because a
# stop takes name resolution away from every device until infra starts.
# The other stacklets start before infra's recreate, against the old
# infra. No stacklet that ships requires infra.
KEPT_RUNNING = frozenset({"infra"})


def start_rank(stacklet_id: str) -> tuple[bool, str]:
    """The sort key among stacklets ready to start: those of
    `KEPT_RUNNING` first, then by id. Infra serves DNS for the house and
    often for the Mac. The stacklets after it can then reach a registry
    or another host by name again.

        sorted(["photos", "infra", "docs"], key=start_rank)   # ["infra", "docs", "photos"]
    """
    return (stacklet_id not in KEPT_RUNNING, stacklet_id)


def kept_running(ids: list[str], running: set[str], with_snapshot: bool) -> list[str]:
    """The stacklets among `ids` that a restart recreates in place instead
    of stopping: each one of `KEPT_RUNNING` that runs. None with
    `with_snapshot`, because a snapshot needs its stacklets stopped.

        kept_running(["docs", "infra"], {"docs", "infra"}, False)   # ["infra"]
        kept_running(["docs", "infra"], {"docs"}, False)            # []
    """
    if with_snapshot:
        return []
    return [sid for sid in ids if sid in KEPT_RUNNING and sid in running]


def stop_all_but_kept(stck, cli, ids: list[str], with_snapshot: bool) -> dict:
    """Stop `ids` (`cli.down_many`), except the stacklets `kept_running`
    leaves up.

        stop_all_but_kept(stck, cli, ["docs", "infra"], with_snapshot=False)
        # stops docs only
    """
    kept = kept_running(ids, stck.running_ids(), with_snapshot)
    return cli.down_many([sid for sid in ids if sid not in kept])


def stop_unless_kept(stck, cli, stacklet: str, with_snapshot: bool) -> dict:
    """Stop one stacklet (`cli.down`), unless `kept_running` leaves it up.
    Its `up` then recreates it in place.

        stop_unless_kept(stck, cli, "infra", with_snapshot=False)   # {"ok": True}
    """
    if kept_running([stacklet], stck.running_ids(), with_snapshot):
        return {"ok": True}
    return cli.down(stacklet)


def start_then_recreate(stck, cli, ids: list[str], with_snapshot: bool) -> dict:
    """Start `ids` (`cli.up_many`) after a stop by `stop_all_but_kept`, as
    one result. The stacklets that the stop left running are recreated
    last, because they stay up while the others start. `kept_running`
    names the same ones as at the stop, because they still run.

        start_then_recreate(stck, cli, ["docs", "infra"], with_snapshot=False)
        # {"ok": True, "started": ["docs", "infra"], "errors": [], "first_run": []}
    """
    kept = kept_running(ids, stck.running_ids(), with_snapshot)
    others = [sid for sid in ids if sid not in kept]
    started = cli.up_many(others) if others else {"ok": True, "started": [], "errors": [], "first_run": []}
    if not kept:
        return started
    recreated = cli.up_many(kept)
    return {**started, "ok": bool(started.get("ok") and recreated.get("ok")),
            **{key: [*started.get(key, []), *recreated.get(key, [])]
               for key in ("started", "errors", "first_run")}}


def record_or_exit(stck, ids: list[str], with_snapshot: bool) -> Before:
    """`release.before_stop` for a restart of `ids`, before it stops them.
    `with_snapshot` is `stack restart --with-snapshot`; without it the
    restart takes no snapshot and drops the kept record of a failed one.
    Exits 1 with the cause
    and the two ways on when the record fails. In that case nothing has
    stopped.
    Names each stacklet whose commit is unknown, which gets no snapshot.

        record_or_exit(stck, ["docs"], with_snapshot=True)   # Before(stacklets={"docs": …}, …)
    """
    try:
        before = release.before_stop(stck, ids, skip=not with_snapshot)
    except pending.Unreadable as error:
        _exit(stck, [error.stacklet], str(error), _unreadable_lines(error))
    except SnapshotError as error:
        _exit(stck, ids, str(error), _refused_lines(str(error), [], ids))
    if before.unknown:
        print("\n".join(_unknown_lines(before.unknown)), file=sys.stderr)
    return before


def take_or_exit(stck, before: Before) -> Taken | None:
    """`release.after_stop` between the stop and the start of the
    stacklets `before` recorded: the snapshot, or None when `before` is
    empty. Exits 1 with the cause and the two ways on when the take
    fails. In that case they stay stopped and wait for their snapshot
    (`stack.snapshot.guard.waiting`).

        take_or_exit(stck, before).snapshot.name   # "2026-11-25T2114Z"
    """
    stacklets = list(before.stacklets)
    try:
        return release.after_stop(stck, before)
    except release.StillRunning as error:
        waits = [sid for sid in stacklets if sid not in error.ids]
        _exit(stck, stacklets, str(error), _refused_lines(str(error), waits, error.ids))
    except SnapshotError as error:
        _exit(stck, stacklets, str(error), _refused_lines(str(error), stacklets, []))


def stopped_or_exit(stck, held: list[str], down_result: dict) -> None:
    """Return when the stop of a restart stopped every stacklet. Else
    record the stop's errors as the result of each run of `held`. Then
    print them and exit 1. A start would only be refused
    (`stack.snapshot.guard`), because a stacklet that did not stop still
    runs its release. The refusal would name the restart just run as its
    way on.

        stopped_or_exit(stck, ["docs"], {"ok": False, "errors": [
            {"stacklet": "docs", "result": {"error": "container is busy"}}]})
        #   ✗  Some stacklets failed to stop
        #
        #       docs: container is busy
    """
    if down_result.get("ok"):
        return
    error = down_result.get("error") or "Some stacklets failed to stop"
    problems = [problem_line(e) for e in down_result.get("errors", [])]
    for sid in held:
        run_log.record_result(stck.instance_dir, sid,
                              {"error": error, "problems": problems, "stacklet": sid})
    # The layout of `stack.cli.print_error`: the error, a blank line, then
    # one indented line per stacklet.
    print(f"\n  {RED}✗{RESET}  {error}\n", file=sys.stderr)
    for problem in problems:
        print(f"      {problem}", file=sys.stderr)
    sys.exit(1)


def problem_line(failed: dict) -> str:
    """One stacklet's line of a failed stop or start: its id, and its
    error if any. `stack up` of several stacklets prints the same lines.

        problem_line({"stacklet": "docs", "result": {"error": "container is busy"}})
        # "docs: container is busy"
    """
    error = failed.get("result", {}).get("error")
    return f"{failed['stacklet']}: {error}" if error else failed["stacklet"]


def keep_and_say(stck, taken: Taken | None) -> None:
    """After a restart that took the snapshot `taken`: keep the newest
    snapshots (`release.prune`) and print what was taken and removed.
    Says nothing without a snapshot.

        keep_and_say(stck, taken)
        #   ✓ Snapshot 2026-11-25T2114Z: docs
        #     Removed the snapshot 2026-11-01T0900Z; the newest 3 stay.
    """
    if taken is not None:
        print("\n".join(_taken_lines(taken, release.prune(stck.data, taken.snapshot.name))))


# ── What the restart says ────────────────────────────────────────────────

def _refused_lines(cause: str, waiting: list[str], running: list[str]) -> list[str]:
    """What the restart says when it took no snapshot. It names the
    cause and the stacklets that are stopped and wait for their snapshot
    (`waiting`). It names those that still run the release they ran
    (`running`). It also names the two ways on.

        _refused_lines("the disk is full", ["docs"], [])
        #   ✗  No snapshot: the disk is full
        #      docs did not start on the new release, because …
        #      Free space or fix the cause, then: stack restart docs --with-snapshot
        #      Or restart without a snapshot:    stack restart docs
    """
    held = " ".join([*waiting, *running])
    states = []
    if waiting:
        states.append(f"{', '.join(waiting)} did not start on the new release")
    if running:
        states.append(f"{', '.join(running)} still runs the release it ran")
    return [f"\n  {RED}✗{RESET}  No snapshot: {cause}",
            f"     {'; '.join(states)}, because a migration of a release cannot be undone without one.",
            f"     Free space or fix the cause, then: stack restart {held} --with-snapshot",
            f"     Or restart without a snapshot:    stack restart {held}\n"]


def _unreadable_lines(error: pending.Unreadable) -> list[str]:
    """What the restart says when the kept record of a failed snapshot
    cannot be read: the file, and the two ways on.

        _unreadable_lines(Unreadable("docs", Path(".stack/snapshot-pending/docs/MANIFEST.json"), …))
        #   ✗  No snapshot: the record of the failed snapshot of docs cannot be read: …
        #      Restore the file, then:            stack restart docs --with-snapshot
        #      Or restart without a snapshot:     stack restart docs
    """
    return [f"\n  {RED}✗{RESET}  No snapshot: {error}",
            f"     {error.stacklet} waits for that snapshot and did not start.",
            f"     Restore the file from a backup, then: stack restart {error.stacklet} --with-snapshot",
            f"     Or restart without a snapshot:        stack restart {error.stacklet}\n"]


def _unknown_lines(ids: list[str]) -> list[str]:
    """What the restart says of the stacklets that run a commit nobody
    knows (`release.unknown_commits`): it takes no snapshot of them.

        _unknown_lines(["photos"])
        #   ⚠ No snapshot of photos: the commit it runs is unknown, so the
        #     stack cannot tell whether this restart applies a release.
    """
    return [f"  {ORANGE}⚠{RESET} No snapshot of {sid}: the commit it runs is unknown, so the\n"
            f"    stack cannot tell whether this restart applies a release." for sid in ids]


def _taken_lines(taken: Taken, pruned: release.Pruned) -> list[str]:
    """What the restart says after a snapshot: its name, whether it was
    copied, and each older snapshot it removed or could not remove.

        _taken_lines(taken, release.Pruned(removed=["2026-11-01T0900Z"]))
        #   ✓ Snapshot 2026-11-25T2114Z: docs
        #     Removed the snapshot 2026-11-01T0900Z; the newest 3 stay.
    """
    stacklets = ", ".join(taken.snapshot.manifest.stacklets) if taken.snapshot.manifest else ""
    lines = [f"  {GREEN}✓{RESET} Snapshot {taken.snapshot.name}: {stacklets}"]
    if not taken.cloned:
        lines.append(f"    {DIM}The data folder is not on APFS, so the files were copied.{RESET}")
    for name in pruned.removed:
        lines.append(f"    {DIM}Removed the snapshot {name}; the newest {release.KEEP} stay.{RESET}")
    for name, why in pruned.failed.items():
        lines.append(f"    {ORANGE}⚠{RESET} The snapshot {name} was not removed: {why}")
    return [*lines, ""]


# ── Ending a restart without a snapshot ─────────────────────────────────

def _exit(stck, ids: list[str], cause: str, lines: list[str]) -> NoReturn:
    """Record a restart without a snapshot as the result of each run of
    `ids`. Then print `lines` on stderr and exit 1."""
    for sid in ids:
        run_log.record_result(stck.instance_dir, sid,
                              {"error": f"No snapshot: {cause}", "stacklet": sid})
    print("\n".join(lines), file=sys.stderr)
    sys.exit(1)


def confirm_down_all(stck, yes: bool) -> set[str]:
    """Return the running stacklets when `down all` may go on, otherwise exit.

    `down all` asks first when a stacklet in `KEPT_RUNNING` runs, because
    that stacklet serves DNS for the house. `--yes` skips the question.
    With no terminal and no `--yes` it exits 1. A "no" exits 0 with
    nothing stopped.
    """
    running = stck.running_ids()
    serving = sorted(KEPT_RUNNING & set(running))
    if not serving or yes:
        return running
    names = ", ".join(serving)
    print(f"  {ORANGE}\u26a0{RESET}  {names} serves DNS for the home network. "
          f"Devices that use this Mac as their DNS lose name resolution "
          f"until {names} is up again.")
    if not sys.stdin.isatty():
        print("Pass --yes to confirm (non-interactive)", file=sys.stderr)
        sys.exit(1)
    if not confirm("Stop every stacklet?", default=False):
        print(f"  {DIM}Aborted, nothing was stopped{RESET}\n")
        sys.exit(0)
    return running
