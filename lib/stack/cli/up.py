"""`./stack up`: start stacklets and say how it went.

    ./stack up photos         # one stacklet, with its banner at the end
    ./stack up photos docs    # several, one line each
    ./stack up all            # each one that is set up
    ./stack up                # each one that `stack down` stopped

What happens before the start has its turn is in `turns.py`. The start itself
is `CLI` in `orchestrate.py`.
"""

from __future__ import annotations

import os
import sys

from .. import output, runs, stopped
from ..prompt import DIM, GREEN, RESET, TEAL
from ..snapshot import guard as snapshot_guard
from .common import _many_ids, _notify, _notify_up, _server_room_lines, print_error
from .orchestrate import CLI, refresh_core
from .setup import given_answers
from .turns import counting, ended_with, failed_to_start, its_run, left, print_up_success


def handle_up(stck, args):
    """`stack up`: start what the command line names and say how it went.

    With `--events` the run is also reported on stdout as it happens, as one
    JSON object per line. One `result` ends it (ADR-020). Everything people
    read goes to stderr then. The exit code is the same either way.
    """
    up = _up_reporting_events if getattr(args, "events", False) else _up
    _, code = up(stck, args)
    if code:
        sys.exit(code)


def _up_reporting_events(stck, args) -> tuple[dict, int]:
    """`_up`, with each step as an event on stdout and the result last.

    A crash still writes a result, before its traceback, so a caller
    reading the stream learns the run is over.
    """
    terminal = stck.output
    with output.events_on_stdout(terminal) as events:
        stck.output = events
        try:
            result, code = _up(stck, args)
        except runs.AlreadyRunning as busy:
            events.result(busy.as_result())
            raise
        except Exception as e:
            events.result({"error": str(e) or type(e).__name__})
            raise
        finally:
            stck.output = terminal
        events.result(result)
    return result, code


def _listed_to_start(stck, cli) -> list[str]:
    """The ids `stack down` stopped that still name a stacklet: what a
    bare `stack up` starts (`stack.stopped`)."""
    listed = stopped.read(stck.instance_dir)
    known = cli._known(listed)
    # An id that names no stacklet any more would stay on the list forever.
    stopped.remove(stck.instance_dir, [sid for sid in listed if sid not in known])
    return known


def _up(stck, args) -> tuple[dict, int]:
    """Bring up what `args` names and tell the terminal: (result, exit code)."""
    cli = CLI(stck)

    # --no-voice is the flag form of STACK_AI_NO_VOICE=1. The ai stacklet
    # reads it to leave the speech functions off for this run
    # (`stacklets/ai/speech_setting.py`). Other stacklets do not read it.
    if getattr(args, "no_voice", False):
        os.environ["STACK_AI_NO_VOICE"] = "1"

    answers, problem = given_answers(args)
    if problem:
        print_error({"error": problem})
        return {"error": problem}, 1

    if not args.stacklet:
        listed = _listed_to_start(stck, cli)
        if not listed:
            print(f"  {DIM}Nothing to start. Name stacklets or run stack up all.{RESET}")
            return {"ok": True, "started": [], "errors": []}, 0
        args.stacklet = listed
    ids = _many_ids(args)
    everything = not ids and args.stacklet == "all"
    targets = (cli.installed() if everything
               else cli._known(ids or [args.stacklet]))
    # A refused start (`stack.snapshot.guard`) ends before the setup
    # questions and the preparation, because it must ask and download
    # nothing. The others go on. The refused ones fail the command, as a
    # failed preparation does.
    refused, targets = snapshot_guard.split(stck, targets)
    if refused and not targets:
        if ids or everything:
            return failed_to_start(counting({"ok": False, "started": [], "errors": []}, refused))
        print_error(refused[args.stacklet])
        return refused[args.stacklet], 1
    # `up all` starts what is set up, which has nothing to ask: it only
    # claims its list before its turn.
    with its_run(stck, targets, [] if everything else targets, answers) as turn:
        if turn.ended:
            return turn.ended
        return _up_in_its_run(stck, cli, args, ids, answers, targets,
                              {**refused, **turn.unprepared})


def _up_in_its_run(stck, cli, args, ids, answers, targets,
                   unprepared: dict[str, dict]) -> tuple[dict, int]:
    """`_up` once its run holds its locks: (result, exit code). `up all`
    starts `targets`, the list its run claimed. A stacklet in `unprepared`
    is not started, and fails the command."""
    if ids:
        return _up_named(stck, cli, ids, answers, unprepared)
    if args.stacklet == "all":
        return _up_all(stck, cli, targets, unprepared)
    return _up_one(stck, cli, args.stacklet, answers)


def _up_named(stck, cli, ids: list[str], answers, unprepared) -> tuple[dict, int]:
    """`stack up photos docs`: one line for each that started."""
    result = cli.up_many(left(ids, unprepared), answers)
    if not result.get("ok"):
        return failed_to_start(counting(result, unprepared))
    for sid in result["started"]:
        print(f"  {GREEN}✓{RESET} {sid}: started")
    # Also when core is among them, because core started before the
    # others were set up. Its env does not name them yet.
    refresh_core(stck, "all", first_run=bool(result.get("first_run")))
    return ended_with(result, unprepared)


def _up_all(stck, cli, targets: list[str], unprepared) -> tuple[dict, int]:
    """`stack up all`: each stacklet that is set up."""
    print(f"\n  Bringing up {TEAL}all installed stacklets{RESET}...\n",
          file=sys.stderr)
    result = cli.up_many(left(targets, unprepared))
    started = result.get("started", [])
    if not result.get("ok"):
        return failed_to_start(counting(result, unprepared))
    if not started and not unprepared:
        print(f"  {DIM}Nothing is installed yet — run `stack install` first.{RESET}")
        return result, 0
    for sid in started:
        print(f"  {GREEN}✓{RESET} {sid}: started")
    refresh_core(stck, "all", first_run=bool(result.get("first_run")))
    return ended_with(result, unprepared)


def _up_one(stck, cli, sid: str, answers) -> tuple[dict, int]:
    """`stack up photos`: the banner, or why it did not start."""
    name = (stck._find_stacklet(sid) or {}).get("name", sid)
    print(f"\n  Bringing up {TEAL}{name}{RESET}...\n", file=sys.stderr)
    result = cli.up(sid, answers)
    if "cancelled" in result:
        print(f"  {DIM}{result['cancelled']}{RESET}", file=sys.stderr)
        return result, 1
    if result.get("ok"):
        print_up_success(result, stck)
        _notify_up(stck, result)
        refresh_core(stck, sid, first_run=bool(result.get("first_run")))
        return result, 0
    print_error(result)
    # Three results are no failed start. A failed migration leaves the
    # stacklet running. At an open setup question nothing started, and only
    # the answer is missing. After a refusal of `stack.snapshot.guard` the
    # stacklet runs as it did.
    if (sid != "messages" and "migrations" not in result and "form" not in result
            and not result.get("refused")):
        _notify(stck, _server_room_lines(stck)["failed"].format(name=name))
    return result, 1
