"""A start before its turn in the queue of runs, and how it ended.

    with its_run(stck, ["ai", "docs"], ["ai"], answers) as turn:
        turn.ended        # the command's end, when it stops before the turn
        turn.unprepared   # {"ai": {"error": "...needs 6.2 GB..."}}

`stack up` and `stack restart` ask the setup questions and prepare first,
holding only their stacklets' locks. Then they wait for their turn. One
failed preparation leaves the other stacklets to start. `left` and `counting`
keep it out of the run and in the result.

`print_up_success` is the banner of one stacklet that started.
`failed_to_start` and `ended_with` say it for several.
"""

from __future__ import annotations

import contextlib
import sys
from typing import NamedTuple

from .. import passwords, render, run_log, runs, users
from ..prompt import BOLD, DIM, GREEN, RED, RESET, TEAL, short_path
from ..snapshot import restart_cli
from .common import _waiting, print_error
from .setup import ended_before_the_turn


class BeforeTheTurn(NamedTuple):
    """What a run learned before its turn (`its_run`).

    `ended` is the `(result, 1)` the command ends with, or None when it goes
    on. `unprepared` maps each stacklet whose preparation failed to that
    preparation's result. The run starts and stops none of them.

        BeforeTheTurn(None, {"ai": {"error": "...needs 6.2 GB..."}})   # the others start
    """

    ended: tuple[dict, int] | None
    unprepared: dict[str, dict]


@contextlib.contextmanager
def its_run(stck, held: list[str], starts: list[str], answers: dict | None):
    """The run of a command that starts stacklets, from its claim to its
    end. Yields a `BeforeTheTurn` once the run has its turn. When the
    command ends before any turn, its `ended` is set. Two things end it: an
    open setup question, or a failed preparation of every stacklet in `held`.

    Before the turn, only the run locks of `held` are taken. The first starts
    among `starts` get their setup questions (`_ask_first`). Then each
    stacklet in `held` is prepared (`_prepare_first`). A person can take
    hours to answer, and a download half an hour. A run with the turn would
    hold up every other run meanwhile.

    After that, one run goes on at a time (`stack.runs`). It lasts to the
    end of core's refresh. A run that queues says so in its events.

    One failed preparation among several ends only that stacklet's part:
    `up all` or a restart starts the others, and leaves out each one in
    `unprepared` (`left`, `counting`).
    """
    with runs.claim(stck.instance_dir, held):
        ended = _ask_first(stck, starts, answers)
        unprepared = {} if ended else _prepare_first(stck, held)
        if unprepared and set(held) <= set(unprepared):
            ended = (counting({"ok": False, "started": [], "errors": [],
                                "error": "; ".join(r.get("error", "") for r in unprepared.values())},
                               unprepared)
                     if len(unprepared) > 1 else next(iter(unprepared.values())), 1)
        if ended:
            yield BeforeTheTurn(ended, unprepared)
            return
        with runs.hold(stck.instance_dir, held, waiting=_waiting(stck)):
            yield BeforeTheTurn(None, unprepared)


@contextlib.contextmanager
def restart_run(stck, held: list[str], starts: list[str]):
    """`its_run` for a restart, which takes no answers. Yields the
    stacklets whose preparation failed (`BeforeTheTurn.unprepared`).

    Exits with 1 when the command ended before its turn. `_ask_first` or
    `_prepare_first` has then said why, in the run log and on stderr. The
    host API reads a failed command's error there."""
    with its_run(stck, held, starts, None) as turn:
        if turn.ended:
            sys.exit(1)
        yield turn.unprepared


def _ask_first(stck, stacklet_ids: list[str], answers: dict | None) -> tuple[dict, int] | None:
    """Ask the setup questions of each first start among `stacklet_ids`,
    before the run queues; None when every one is answered.

    As the first run itself asks them (`Stack.configure`): in the terminal,
    or from `answers`, and without a terminal a form a screen can answer.
    The run that follows does not ask them again. A stacklet whose start
    is refused for a requirement someone has to set up first is left to
    the run, which says so without asking anything. An open form, an error
    or an answer of no ends the command here, as it would end the run:
    `(result, 1)`, recorded in the stacklet's run log for the screens.
    """
    for sid in stacklet_ids:
        if not stck._is_first_run(sid) or stck.waits_for(sid):
            continue
        result = stck.configure(sid, answers)
        if "error" not in result and "cancelled" not in result:
            continue
        name = (stck._find_stacklet(sid) or {}).get("name", sid)
        result = {**result, "stacklet": sid, "name": name}
        run_log.record_result(stck.instance_dir, sid, result)
        if "cancelled" in result:
            print(f"  {DIM}{result['cancelled']}{RESET}", file=sys.stderr)
        else:
            print_error(result)
        return result, 1
    return None


def _prepare_first(stck, stacklet_ids: list[str]) -> dict[str, dict]:
    """Run the preparation of each stacklet among `stacklet_ids` that has
    one (`Stack.prepare`), before the run queues. Returns each stacklet
    whose preparation failed or refused, with its result; empty when each
    is done.

    A preparation that is done skips what it did, so a start whose
    preparation ran before takes its turn after a few checks. A stacklet
    whose start waits for a requirement is left to the run, as
    `_ask_first` leaves it. A failed preparation is that stacklet's
    failure only: it is said and recorded in its run log for the screens,
    and the preparations after it still run.

        _prepare_first(stck, ["ai", "docs"])   # {"ai": {"error": "...6.2 GB..."}}
    """
    unprepared = {}
    for sid in stacklet_ids:
        if not stck.prepares(sid) or stck.waits_for(sid):
            continue
        result = stck.prepare(sid)
        if "ok" not in result:
            ended_before_the_turn(stck, sid, result)
            unprepared[sid] = result
    return unprepared


# ── How a start ended ──────────────────────────────

def left(stacklet_ids, unprepared: dict[str, dict]) -> list[str]:
    """The stacklets among `stacklet_ids` the run starts or stops: those
    whose preparation did not fail.

        left(["ai", "docs"], {"ai": {"error": "..."}})    # ["docs"]
    """
    return [sid for sid in stacklet_ids if sid not in unprepared]


def counting(result: dict, unprepared: dict[str, dict]) -> dict:
    """`result` of `up_many` with each failed preparation added to its
    errors, because the command fails and names them. `result` itself when
    every preparation succeeded.

        counting({"ok": True, "started": ["docs"], "errors": []},
                  {"ai": {"error": "..."}})
        # {"ok": False, "started": ["docs"], "errors": [{"stacklet": "ai", ...}]}
    """
    if not unprepared:
        return result
    failed = [{"stacklet": sid, "result": r} for sid, r in unprepared.items()]
    return {**result, "ok": False, "errors": [*result.get("errors", []), *failed]}


def failed_to_start(result: dict) -> tuple[dict, int]:
    """Say which stacklets of a multi-stacklet start failed. Returns
    `(result, 1)`. Each is named with its error, because a refusal names the
    command that goes on."""
    print_error({"error": result.get("error") or "Some stacklets failed to start",
                 "problems": [restart_cli.problem_line(e) for e in result.get("errors", [])]})
    return result, 1


def ended_with(result: dict, unprepared: dict[str, dict]) -> tuple[dict, int]:
    """The end of a start whose stacklets all started: `(result, 0)`, or
    `(result, 1)` with each failed preparation or refused start counted
    (`counting`) and named once more after the lines of what started."""
    if not unprepared:
        return result, 0
    print_error({"error": "Some stacklets did not start",
                 "problems": [restart_cli.problem_line({"stacklet": sid, "result": r})
                              for sid, r in unprepared.items()]})
    return counting(result, unprepared), 1


def print_up_success(result: dict, stck) -> None:
    """Welcome screen after a successful `stack up` or `stack restart`.

    The AI (`is_the_ai`) is called running only when its health checks
    answered. A start that ended with a failed check names each such
    check with its hint instead. The bots and the agent depend on the AI,
    and its admin acts on that line. The exit code stays 0, as for
    every stacklet that started but does not answer.
    """
    name = result.get("name", result.get("stacklet", ""))
    sid = result.get("stacklet", "")
    port = result.get("port")
    description = result.get("description", "")

    w = 60
    print("  " + "\u2500" * w)
    unanswered = result.get("unanswered") or []
    if unanswered and result.get("manifest", {}).get("is_the_ai"):
        print(f"  {RED}\u2717{RESET}  {BOLD}{name}{RESET} started, but does not answer")
        for check in unanswered:
            print(f"       {check['name']}: {check['hint'] or 'no answer'}")
    else:
        print(f"  {GREEN}\u2713{RESET}  {BOLD}{name}{RESET} is running")
    if description:
        print(f"       {DIM}{description}{RESET}")
    print()

    if port:
        url = render.public_url(stck, sid, port)
        print(f"  {'URL':<14}  {TEAL}{url}{RESET}")

    if login := _login_of(stck, result.get("manifest", {})):
        print(f"  {'Login':<14}  {TEAL}{login[0]}{RESET} / {TEAL}{login[1]}{RESET}")

    for svc_name, svc_status in result.get("native_services", []):
        print(f"  {svc_name:<14}  {svc_status}")

    print(f"  {'Your data':<14}  {DIM}{short_path(stck.data / sid)}/{RESET}")
    print()

    # The output adapter streams warnings as they happen. That is before
    # the containers start, and it covers `up all`, which has no banner.
    # The result still carries them for API callers.

    # Next steps, rendered from manifest hints with credentials
    hints = result.get("hints", [])
    if hints:
        print(f"  {BOLD}Next steps{RESET}")
        for hint in hints:
            print(f"  {DIM}\u2022{RESET} {hint}")
        print()

    print("  " + "\u2500" * w)
    print()


def _login_of(stck, manifest: dict) -> tuple[str, str] | None:
    """The admin's login and password for a stacklet that has a
    `login_field`, or None."""
    login_field = manifest.get("login_field")
    admin = users.get_admin_user(stck.instance_dir) if login_field else None
    if not admin:
        return None
    login = admin.get("email", "") if login_field == "email" else users.user_id(admin)
    return login, passwords.stored(stck, users.user_id(admin)) or ""
