"""A stacklet's setup: its questions, its preparation, its setup hook.

    ./stack configure photos --answer key=value   # answer its questions
    ./stack ai prepare                            # its installs and downloads
    ./stack setup photos                          # run its setup hook again

`stack up` does these three as well. It reads its answers with
`given_answers` and records a preparation that failed with
`ended_before_the_turn`.
"""

from __future__ import annotations

import contextlib
import json
import sys

from .. import run_log, runs
from ..configure import nobody
from ..prompt import DIM, GREEN, RESET
from ..secrets import hide_credentials
from .common import print_error, print_json, read_input, refuse


# ── Questions and answers ─────────────────────────────────────────────────────

def given_answers(args) -> tuple[dict, str]:
    """The setup answers given on the command line, and what is wrong with
    them ("" when nothing is).

    `--answers <file>` (`-` reads stdin) is a JSON object of field name to
    answer. Each `--answer key=value` is one more, and wins over the file.
    A secret belongs in the file or on stdin: arguments are visible to
    every process on the Mac.
    """
    answers: dict = {}
    source = getattr(args, "answers", None)
    if source:
        try:
            answers = json.loads(read_input(source))
        except (OSError, json.JSONDecodeError) as e:
            return {}, f"Could not read the answers in {source}: {e}"
        if not isinstance(answers, dict):
            return {}, f"The answers in {source} are not a JSON object of field to answer"
    for pair in getattr(args, "answer", None) or []:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            return {}, f"--answer takes key=value, not {pair.split('=')[0]!r}"
        answers[key.strip()] = value
    return answers, ""


def handle_configure(stck, args):
    """`stack configure <id>`: ask, or answer, a stacklet's setup questions.

    The same walk as a first `stack up` (`stack.configure`), and nothing
    else: no install, no start. With `--json` nothing is asked. Stdout is
    then one of:

      - `{"form": ...}`, the next form, exit 0
      - `{"ready": true}`, once the answers are applied, exit 0
      - `{"error": ...}`, exit 1. A refusal has its `reason` beside it.

    Without `--json`, a terminal is asked, and a configured stacklet says
    what is set.
    """
    as_json = getattr(args, "json", False)
    answers, problem = given_answers(args)
    if problem:
        _configure_failed(as_json, {"error": problem})
    with contextlib.redirect_stdout(sys.stderr) if as_json else contextlib.nullcontext():
        result = stck.configure(args.stacklet, answers, ask=nobody if as_json else None,
                                forms_only=as_json)

    if as_json and ("form" in result or result.get("ready")):
        shown = {"form": result["form"]} if "form" in result else {"ready": True}
        print_json(shown)
        return
    if "cancelled" in result and as_json:
        _configure_failed(as_json, {"error": result["cancelled"]})
    if "cancelled" in result:
        print(f"  {DIM}{result['cancelled']}{RESET}", file=sys.stderr)
        sys.exit(1)
    if "error" in result:
        _configure_failed(as_json, result)
    stacklet = stck._find_stacklet(args.stacklet) or {}
    name = stacklet.get("name", args.stacklet)
    if result.get("applied"):
        print(f"  {GREEN}\u2713{RESET}  {name} is configured.")
        return
    _print_settings(name, stck.config.get(args.stacklet, {}))


def _configure_failed(as_json: bool, result: dict) -> None:
    if as_json:
        # A refusal's `reason` goes along, for a screen's own words.
        shown = {k: result[k] for k in ("error", "reason") if k in result}
        print_json(shown)
    else:
        print_error(result)
    sys.exit(1)


def _print_settings(name: str, section: dict) -> None:
    """What a configured stacklet has in stack.toml, credentials hidden."""
    print(f"  {name} is configured. Nothing to ask.")
    rows = _flatten(hide_credentials(section))
    if not rows:
        print(f"  {DIM}It has no settings in stack.toml.{RESET}")
        return
    print()
    for key, value in rows:
        print(f"  {DIM}{key:<24}{RESET}  {value}")


def _flatten(section, prefix: str = "") -> list[tuple[str, str]]:
    """`{"targets": {"vault": {"disk": "x"}}}` as `[("targets.vault.disk", "x")]`."""
    rows = []
    for key, value in section.items():
        if isinstance(value, dict):
            rows += _flatten(value, f"{prefix}{key}.")
        else:
            rows.append((f"{prefix}{key}", str(value)))
    return rows


# ── Preparation and setup hook ────────────────────────────────────────────────

def ended_before_the_turn(stck, sid: str, result: dict) -> tuple[dict, int]:
    """Record `result` in the run log of `sid` and say it. Returns the
    command's end, `(result, 1)`."""
    run_log.record_result(stck.instance_dir, sid, result)
    if "cancelled" in result:
        print(f"  {DIM}{result['cancelled']}{RESET}", file=sys.stderr)
    else:
        print_error(result)
    return result, 1


def prepare(stck, stacklet_id: str, as_json: bool) -> None:
    """`stack <id> prepare`: the stacklet's preparation on its own.

    It holds only the stacklet's run lock (`runs.claim`), because every
    other stacklet may start meanwhile. A second run of the stacklet is
    refused with `AlreadyRunning`. Exits 1 when the preparation failed or
    refused.

    The run log of the stacklet gets its steps and its result. The
    dashboard and the host API follow it there, as they follow a start.
    """
    with runs.claim(stck.instance_dir, [stacklet_id]):
        result = stck.prepare(stacklet_id)
        if "ok" not in result:
            ended_before_the_turn(stck, stacklet_id, result)
        else:
            run_log.record_result(stck.instance_dir, stacklet_id, result)
    if as_json:
        print_json(result, default=str)
    elif "ok" in result:
        print(f"  {GREEN}✓{RESET} {result['name']}: prepared")
    if "ok" not in result:
        sys.exit(1)


def handle_setup(stck, args):
    """`stack setup <id>`: run a running stacklet's setup again, after a
    setting it reads changed (`[ai] default` for the AI). Its preparation
    runs first (`prepare`), because the setup hooks install and download
    nothing themselves. A failed preparation exits 1 before them."""
    stacklet = stck._find_stacklet(args.stacklet)
    if not stacklet:
        refuse(f"'{args.stacklet}' not found")

    if not stck.is_running(args.stacklet):
        refuse(f"'{args.stacklet}' is not running. Run './stack up {args.stacklet}' first.")

    if stck.prepares(args.stacklet):
        prepare(stck, args.stacklet, as_json=False)
    print(f"\n  Re-running setup for {args.stacklet}...\n", file=sys.stderr)
    ok = stck.run_on_install_success(args.stacklet, step_fn=stck.output.step)
    if not ok:
        refuse(f"Setup hook failed for '{args.stacklet}'")
    print(f"\n  {GREEN}✓{RESET}  Setup complete", file=sys.stderr)
