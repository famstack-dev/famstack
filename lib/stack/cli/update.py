"""`./stack update`: move the checkout to a release and restart what it changes.

    ./stack update                   # the newest release, after one question
    ./stack update v0.5.0 --dry-run  # the plan for one release, and stop

The command reads as four steps: pick the release, show the plan, move, and
restart. What git answers is in `stack.updater`, and the restart is in
`stack.update_restart`.
"""

from __future__ import annotations

import sys
from typing import NamedTuple

from .. import app as menubar_app, runs, update_restart
from ..prompt import BOLD, DIM, GREEN, ORANGE, RED, RESET, TEAL, confirm
from ..updater import (
    Checkout, latest_tag, migrations_in, migrations_left_behind, offered_tag,
    restart_targets, version_key,
)
from .common import _waiting, refuse
from .report import running_version_of


class Plan(NamedTuple):
    """What a move to `target` does, read from git before anything moves.

        plan = _plan(stck, checkout, "v0.5.0")
        plan.targets    # ["core", "photos"], the stacklets to restart
    """

    target: str
    current: str | None    # the release the checkout is on, if it is on one
    branch: str | None
    changed: list[str]     # paths the release changes
    subjects: list[str]    # its commits
    targets: list[str]
    dirty: list[str]       # paths with local edits
    collisions: list[str]  # local edits to a path the release changes too
    arriving: list         # data migrations it brings
    left_behind: list      # data migrations it does not know


def handle_update(stck, args):
    """Move the checkout to a release, then restart what it changes.

    The plan names the restarts. The admin's confirmation covers them,
    because the household loses those services for the restart.
    `--no-restart` only moves. `--with-snapshot` passes on to the restart
    (`stack.update_restart`).

    The move is a transaction. Local edits are set aside and put back.
    If they collide with the release, everything winds back to where it
    started. Conflict markers would break files that have to parse.
    """
    if refused := update_restart.refused(args):
        refuse(refused)
    checkout = Checkout(stck.root)
    if not checkout.is_git():
        refuse("This is not a git checkout, so there is no release to move to",
               hint="Run first: git clone https://github.com/famstack-dev/famstack.git")

    # The same line doctor opens with, because both commands answer "what
    # am I running". The positions themselves are in the plan below.
    # flush: the progress lines below go to stderr unbuffered, and this
    # one would otherwise arrive after them whenever output is piped.
    print(f"\n  {ORANGE}{BOLD}{stck.product_name()}{RESET} "
          f"{DIM}{running_version_of(stck)}{RESET}", flush=True)

    _fetch_releases(checkout)
    target = _release_to_move_to(checkout, args.tag)
    if _nothing_to_move(checkout, target, args.tag):
        return
    plan = _plan(stck, checkout, target)
    _print_plan(stck, checkout, plan, args)
    if getattr(args, "dry_run", False) or not _confirmed(target, args):
        return
    _move_and_restart(stck, checkout, plan, args)


# ── Pick the release ───────────────────────────────────────────────────────

def _fetch_releases(checkout) -> None:
    """Fetch the tags. Without the remote, say so and go on with those here."""
    print("  Fetching releases...", file=sys.stderr)
    fetched, fetch_err = checkout.fetch_tags()
    if not fetched:
        print(f"  {ORANGE}⚠{RESET}  Could not reach the remote. Working from the tags already here.",
              file=sys.stderr)
        if fetch_err:
            print(f"      {DIM}{fetch_err.splitlines()[-1]}{RESET}", file=sys.stderr)


def _release_to_move_to(checkout, asked: str | None) -> str:
    """The release `asked` for, or the one to offer. Exits 1 without one."""
    # Without a tag argument, a pre-release is offered only to a checkout
    # already on one. `latest is` below names the newest of all, because
    # whoever types a tag chooses among all of them.
    tags = checkout.tags()
    target = asked or offered_tag(tags, checkout.describe())
    if not target:
        refuse("No releases found in this checkout", problems=[
            f"tags come from: {', '.join(checkout.remotes()) or 'no remotes'}",
            "on a fork, add the project as a remote: "
            "git remote add upstream <url>",
        ])
    if target not in tags:
        refuse(f"No such release: {target}", problems=[f"latest is {latest_tag(tags)}"])
    return target


def _nothing_to_move(checkout, target: str, asked: str | None) -> bool:
    """Whether the checkout is on `target` or past it, and then say so."""
    if checkout.current_tag() == target:
        print(f"\n  {GREEN}✓{RESET}  Already on {TEAL}{target}{RESET}\n")
        return True

    # Working past the newest release: a branch, main, or a tag with
    # commits after it. Moving "up" to that release would move backwards
    # and stash whatever is in progress to do it.
    if asked or not checkout.contains(target):
        return False
    distance = _count(checkout.commits_ahead_of(target), "commit")
    print(f"\n  {GREEN}✓{RESET}  Your checkout is {TEAL}{distance} "
          f"ahead{RESET} of {target}, the newest release.")
    if branch := checkout.branch():
        print(f"  {DIM}You are on {branch}, which is development.{RESET}")
    print(f"  {DIM}To move onto that release anyway: "
          f"stack update {target}{RESET}")
    if len(checkout.remotes()) > 1:
        print(f"  {DIM}Tags came from: {', '.join(checkout.remotes())}{RESET}")
    print()
    return True


def _count(number: int, noun: str) -> str:
    """`_count(2, "file")` is "2 files"."""
    return f"{number} {noun}" + ("s" if number != 1 else "")


# ── Show the plan ──────────────────────────────────────────────────────────

def _plan(stck, checkout, target: str) -> Plan:
    """Read what the move to `target` does. Changes nothing."""
    current = checkout.current_tag()
    base = current or "HEAD"
    changed = checkout.changed_paths(base, target)
    dirty = checkout.dirty_paths()
    return Plan(
        target=target, current=current, branch=checkout.branch(), changed=changed,
        subjects=checkout.log_subjects(base, target),
        targets=restart_targets(changed, stck.running_ids()),
        dirty=dirty, collisions=sorted(set(dirty) & set(changed)),
        arriving=migrations_in(checkout.added_paths(base, target)),
        left_behind=migrations_left_behind(
            checkout.removed_paths(base, target), lambda sid: _applied_migrations(stck, sid)))


def _print_plan(stck, checkout, plan: Plan, args) -> None:
    """The plan, before the question."""
    target, branch = plan.target, plan.branch
    print(f"\n  {BOLD}Update{RESET}  {DIM}{checkout.describe()}{RESET} → {TEAL}{target}{RESET}\n")
    _print_way_back(stck, plan)
    if plan.subjects:
        print(f"  {_count(len(plan.subjects), 'commit')}, {_count(len(plan.changed), 'file')}")
        for line in plan.subjects[:5]:
            print(f"  {DIM}• {line}{RESET}")
        if len(plan.subjects) > 5:
            print(f"  {DIM}  ... and {len(plan.subjects) - 5} more{RESET}")
    if plan.dirty:
        print(f"\n  Your edits to {_count(len(plan.dirty), 'file')} are set aside for the move, then put back:")
        for path in plan.dirty[:5]:
            print(f"  {DIM}• {path}{RESET}")
        for path in plan.collisions:
            print(f"  {ORANGE}⚠{RESET}  {path} is also changed by this release. "
                  f"If they collide, the update winds back and changes nothing.")
    if branch:
        print(f"\n  {DIM}This leaves {branch} for the tag, which detaches HEAD. "
              f"Your work stays on {branch}; git switch {branch} goes back.{RESET}")
    update_restart.print_plan(plan.targets, plan.changed, args)
    if plan.arriving:
        # Never run from here: a migration needs the new code running.
        print(f"  Data migrations that run when their stacklet next starts: "
              f"{', '.join(f'{sid}/{number} {name}' for sid, number, name in plan.arriving)}")
    print(f"  {DIM}Release notes: "
          f"https://github.com/famstack-dev/famstack/releases/tag/{target}{RESET}")


def _print_way_back(stck, plan: Plan) -> None:
    """The warnings of a move to an older release: its data does not go back."""
    target, current = plan.target, plan.current
    if current and version_key(target) < version_key(current):
        print(f"  {ORANGE}⚠{RESET}  {target} is older than {current}. Data does not downgrade.")
    if plan.left_behind:
        print(f"  {ORANGE}⚠{RESET}  {target} predates data migrations this instance has had:")
        for sid, number, name in plan.left_behind:
            print(f"     {sid}/{number} {DIM}{name}{RESET}")
        print(f"  {DIM}Its code reads the migrated data as it finds it. The way back is "
              f"restoring {stck.data} from a backup made before they ran.{RESET}")


def _confirmed(target: str, args) -> bool:
    """Whether the admin said yes, or passed `--yes`. Exits 1 without a terminal."""
    if getattr(args, "yes", False):
        return True
    if not sys.stdin.isatty():
        refuse("Pass --yes to confirm (non-interactive)")
    if confirm(f"Update to {target}?"):
        return True
    print(f"  {DIM}Aborted{RESET}\n")
    return False


# ── Move and restart ───────────────────────────────────────────────────────

def _move_and_restart(stck, checkout, plan: Plan, args) -> None:
    """Move the checkout, then restart what the release changes. Exits with
    the restart's code when a restart failed."""
    # As one run of the stack (`stack.runs`). A start going on reads its
    # code to its end, and none may start during the move.
    # It waits for the run that holds the stack, and refuses while any
    # other stacklet's run is held.
    with runs.hold(stck.instance_dir, [], waiting=_waiting(stck)):
        # A start waiting at its setup questions holds its stacklet's lock,
        # not the stack's: it is refused here, as a second run would be.
        for stacklet, holder in runs.held_elsewhere(stck.instance_dir):
            raise runs.AlreadyRunning(stacklet, holder)
        _move_to(stck, checkout, plan.target, plan.dirty, plan.collisions)
        # Asked again now that the turn came: the runs it waited for may
        # have started or stopped stacklets since the plan above.
        running = stck.running_ids()
        targets = restart_targets(plan.changed, running)

    print(f"\n  {GREEN}✓{RESET}  Updated to {TEAL}{plan.target}{RESET}")
    if targets != plan.targets:
        # The plan above was printed before the wait. Say what it is now.
        print(f"  {DIM}What runs changed while this waited.{RESET}")
        update_restart.print_plan(targets, plan.changed, args)
    code = update_restart.apply(stck, targets, plan.changed, running, args)
    # The app is built from the checkout. Moving the checkout leaves the
    # installed one behind until it is built again.
    if menubar_app.installed():
        print(f"  {DIM}The menu bar app is built from the checkout:{RESET} "
              f"{TEAL}./stack app install{RESET} {DIM}updates it.{RESET}\n")
    if code:
        sys.exit(code)


def _move_to(stck, checkout, target: str, dirty: list[str], collisions: list[str]) -> None:
    """Move the checkout to `target`, local edits set aside and put back;
    exits with 1 when the move or the edits' return fails, and then the
    checkout is where it was."""
    was = checkout.position()
    stashed = checkout.stash() if dirty else False
    if stashed:
        print(f"  {GREEN}\u2713{RESET}  Your edits set aside")

    moved, err = checkout.checkout(target)
    if not moved:
        if stashed:
            checkout.stash_pop()
        refuse(f"Could not move to {target}", problems=err.splitlines()[:4])

    # Announced only once the edits are back, because a failed restore
    # winds the move back and "now on <tag>" would be a lie by then.
    if stashed and not _restore_edits(checkout, was, target, collisions):
        sys.exit(1)
    print(f"  {GREEN}\u2713{RESET}  Now on {target}")


def _applied_migrations(stck, stacklet_id) -> set[str]:
    """The migration numbers recorded as applied in a stacklet's data."""
    migrations = stck.migrations(stacklet_id)
    return set(migrations.record().applied) if migrations else set()


def _restore_edits(checkout, was, target, collisions) -> bool:
    """Put the admin's edits back, or wind the whole update back.

    git keeps the stash entry when a pop conflicts, so both sides of the
    collision still exist: the release is the tag, the edits are the
    stash. That makes undoing safe, and undoing is the right default. A
    tree carrying conflict markers in a compose file is not something to
    hand back to someone who typed one command.
    """
    restored, _ = checkout.stash_pop()
    if restored:
        print(f"  {GREEN}\u2713{RESET}  Your edits put back")
        return True

    checkout.force_checkout(was)
    recovered, err = checkout.stash_pop()
    print(f"\n  {ORANGE}\u26a0{RESET}  Your edits collide with {target}. Nothing changed.")

    if not recovered:
        print(f"      {RED}The wind-back did not finish.{RESET} Your edits are still "
              f"in the stash:")
        print(f"      {DIM}git stash list && git stash pop{RESET}")
        if err:
            print(f"      {DIM}{err.splitlines()[-1]}{RESET}\n")
        return False

    print(f"      Back on {TEAL}{checkout.describe()}{RESET} with your edits where they were.")
    if collisions:
        print("      The collision is in:")
        for path in collisions:
            print(f"      {DIM}\u2022 {path}{RESET}")
    print("      To take the release anyway, deal with that file first:")
    print(f"      {DIM}git checkout -- <file>   drop your version for the release's{RESET}")
    print(f"      {DIM}git stash                keep it, then pop and merge by hand{RESET}")
    print(f"      then run {TEAL}./stack update{RESET} again.\n")
    return False
