"""Stack CLI: manage your stacklets.

Entry point: main(). Invoked by the ./stack shell wrapper.

This module parses the arguments and runs the command (`DISPATCH`). It
finds the stacklets' own commands. It also has the commands that start
and restart stacklets, and the class `CLI` they use.

The other commands have their own modules:

  - `report.py`: status, list, version, env, logs, init, app
  - `doctor.py`, with `findings.py`: doctor
  - `config.py`: config
  - `host.py`: errors, host
  - `setup.py`: configure, setup, and a stacklet's `prepare`
  - `admin.py`: install, family
  - `update.py` and `extensions.py`: update, extensions

They import `common.py` and each other, never this module, because this
module imports them. `common.py` also serves `stack.removal`,
`stack.installer` and `stack.stopped`.

All framework logic lives in the Stack class. Docker operations use
the docker module.

Stacklet commands (`stacklets/<id>/cli/<cmd>.py`) follow the command
rules in docs/stack-reference.md § CLI Commands. They are named for what
the admin wants, as nouns with verbs. A flag has one meaning. They apply
by default, wait with progress and return a dict.

Debt: this file is past 800 code lines, because it holds the lifecycle
commands and their output. The restart's snapshot is wired the same way at
four sites in `handle_restart` and `_restart_stale` (record, take, keep
and say). One context manager in `stack.snapshot.restart_cli` would
replace them. Trigger: the next change to the lifecycle commands moves
them into modules of their own.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from pathlib import Path
from typing import NamedTuple

from .. import compose_images, docker, env_file, passwords, render, run_log, runs, stopped
from ..config_file import StackTomlUnreadable
from ..devices import cli as devices_cli
from ..plugins import plugin_help, plugin_words, stacklet_commands
from ..prompt import ORANGE, TEAL, GREEN, RED, DIM, BOLD, RESET
from ..removal import handle_destroy, handle_uninstall
from ..secrets import SecretsUnreadable
from ..snapshot import cli as snapshot_cli, guard as snapshot_guard, lifecycle, restart_cli, rollback_cli
from ..stack import Stack
from ..stopped.down import handle_down
from ..version import VERSION
from .admin import handle_family, handle_install, installing
from .common import (
    _dependency_order, _many_ids, _notify, _notify_up, _reverse_dependency_order, _server_room_lines,
    _stacklet_ids,  # noqa: F401 (imported from here by its test)
    _wait_for_health, _waiting, create_stack, find_instance_dir, find_repo_root, print_error,
)
from .config import config_report, handle_config  # noqa: F401 (config_report: imported from here by its test)
from .doctor import handle_doctor
from .extensions import handle_extensions
from .host import handle_errors, handle_host
from .report import (
    env_result, handle_app, handle_env, handle_init, handle_list, handle_logs, handle_status,
    handle_version, print_status, running_version_of,
    print_list,  # noqa: F401 (imported from here by its test)
)
from .setup import ended_before_the_turn, given_answers, handle_configure, handle_setup, prepare
from .update import handle_update


def _refresh_core(stck, stacklet_id, first_run=False):
    """Re-render core's env, and recreate the containers of core whose
    values changed, and the bot runner after a stacklet's first run.

    Called at the end of `stack up <id>`, `stack down <id>` and `stack
    destroy <id>` for any stacklet but core. Core's
    env reads secrets other stacklets write in their first run, and compose
    does not see a changed env file on its own. Which containers are
    recreated, and why the tools server is kept running, is in
    `stack.core_refresh`. Nothing is asked of Docker when the rendered
    `.env` equals the one core was started with and the start was no
    first run: a second `stack up photos` leaves core running.

    While core's containers run code the checkout has moved past (after
    an update, before `stack restart`), a recreate is not done: core and
    its `.env` are left as they are, and the
    admin is told to run `stack restart`. Core's new compose can publish a
    port an old container of another stacklet still holds, so a recreate
    of core alone would fail to bind and leave the dashboard down.
    `stack restart` stops every stale stacklet before it starts any, and
    applies core's new code and env together. A running infra is the
    exception: it stays up and is recreated last (`restart_cli.KEPT_RUNNING`).

    Runs inside the command's run (`runs.hold`), so no other run is going
    on: one that used core during the recreate (memory's migrations write
    through core's card door) would fail. The refresh, and so the run, ends
    only once everything that answered before the recreate answers again:
    core's dashboard, and the health checks that go through core, such as
    memory's, which asks the curator through core's card door. Core's own
    health check answers within a second of the recreate, before the rest
    of core is back. A check that did not answer before is not waited for.

    Changes on disk: core's `.env`. When the recreate fails, the previous
    `.env` is put back, so the next start sees the difference again and
    retries; what core runs is always what its `.env` says. A render error
    raises, as before, and recreates nothing. A failed recreate is
    reported as a step, not raised: the stacklet the admin started is up.
    """
    if stacklet_id == "core":
        return
    # A "core" compose project may be running on the same Docker daemon yet
    # belong to a different stack — tests run against the host daemon, and a
    # host can carry a second install. Only refresh when THIS stack actually
    # ships a core stacklet; otherwise refresh_env("core") raises on a stack
    # that has none.
    if not (stck.root / "stacklets" / "core").is_dir():
        return
    if "core" not in docker.running_project_ids():
        return
    core_dir = stck.root / "stacklets" / "core"
    started_with = env_file.text_of(stck.instance_dir, core_dir)
    stck.refresh_env("core")
    if not first_run and env_file.text_of(stck.instance_dir, core_dir) == started_with:
        return
    if _core_runs_old_code(stck):
        env_file.put_back(stck.instance_dir, core_dir, started_with)
        stck.output.warn(UPDATE_NOT_APPLIED)
        return
    core_compose = docker.find_compose_file(core_dir)
    if not core_compose:
        return
    from .. import core_refresh
    rendered = env_file.located(stck.instance_dir, core_dir)
    services = core_refresh.stale_services(core_compose, rendered, first_run)
    if services == []:
        return
    answering = _answering_checks(stck)
    code, err = docker.compose_up(core_compose, rendered, services=services)
    if code != 0:
        env_file.put_back(stck.instance_dir, core_dir, started_with)
        reason = err.strip().splitlines()[-1] if err and err.strip() else "unknown error"
        stck.output.error(f"core refresh failed: {reason}")
        return
    _wait_until_core_is_back(stck, answering)


# How long a recreate of core may take to answer again, every check
# together: a recreate takes seconds; past this something else is wrong.
CORE_BACK_SECS = 120


def _wait_until_core_is_back(stck, checks: list[dict]) -> None:
    """Wait until each of `checks` answers again after core's recreate,
    all within one `CORE_BACK_SECS`.

    One step about core, the thing this run recreated: a check of another
    stacklet that does not answer in time is named in one warning about
    core, never as that stacklet's failure in this run's output.
    """
    if not checks:
        return
    deadline = time.monotonic() + CORE_BACK_SECS
    silent = []
    with stck.output.spinner("Waiting until core answers again"):
        for check in checks:
            left = max(deadline - time.monotonic(), 0.1)
            status = docker.wait_for_health(check["url"], headers=check.get("headers", {}),
                                            timeout=left)
            if status not in ("ready", "auth"):
                silent.append(check.get("name") or check["url"])
    if silent:
        stck.output.warn(f"core did not answer again within {CORE_BACK_SECS} s "
                         f"through: {', '.join(silent)}")


def _answering_checks(stck) -> list[dict]:
    """The health checks of the running stacklets that answer now, core's
    among them: what a recreate of core waits for before its run ends.

    Each is asked once, as `Stack.is_healthy` asks (5 s at most). One that
    does not answer now is left out, so a stacklet that was down already
    adds no wait to the recreate.
    """
    template_vars = render.template_vars(stck)
    answering = []
    for sid in sorted(stck.running_ids()):
        manifest = (stck._find_stacklet(sid) or {}).get("manifest", {})
        for check in render.health_checks(stck, manifest, template_vars):
            if check["url"] and docker.probe_health(
                    check["url"], headers=check.get("headers", {}), timeout=5) in ("ready", "auth"):
                answering.append(check)
    return answering


# The line a start prints instead of recreating core on old code.
UPDATE_NOT_APPLIED = "The update is not applied yet. Run: ./stack restart"


def _core_runs_old_code(stck) -> bool:
    """Whether core's containers started from code the checkout has moved
    past, by the rule `stack restart` uses to pick what it restarts.

    False when core's containers carry no commit stamp or the checkout is
    not a git tree: an unknown answer keeps today's refresh. Core's host
    API is not asked, because a recreate of the containers does not touch it.
    """
    from ..updater import Checkout, stale_stacklets

    commit = stck.started_commits().get("core")
    if not commit:
        return False
    checkout = Checkout(stck.root)
    if not checkout.is_git():
        return False
    return bool(stale_stacklets(
        {"core": commit}, {"core"},
        lambda since: checkout.changed_paths(since, "HEAD")))




# ── Stack + Docker orchestration ──────────────────────────────────────────

class CLI:
    """Orchestrates Stack lifecycle with Docker container management.

    Stack.up() handles framework logic (env, hooks, secrets).
    CLI.up() adds Docker operations (network, pull, compose, health).

    `up`, `down`, `destroy` and their many-stacklet forms hold each
    stacklet's run lock for the whole run (`stack.runs`), so a second run
    of one stacklet from another process raises `runs.AlreadyRunning`
    before it changes anything.
    """

    def __init__(self, stack: Stack):
        self.stack = stack
        # The stacklets whose images `prepare_images` pulled and built in
        # this process. Their starts skip both steps.
        self._images_ready: set[str] = set()

    def prepare_images(self, stacklet_ids: list[str]) -> dict:
        """Pull and build the images of `stacklet_ids` before a restart
        stops them. Their starts in this process then skip both steps.
        The result is that of `compose_images.prepare`: `ok`,
        `prepared`, `errors`.
        """
        result = compose_images.prepare(self.stack, stacklet_ids)
        self._images_ready.update(result["prepared"])
        return result

    def up(self, stacklet_id: str, answers: dict | None = None) -> dict:
        """Full up: Stack.up() + Docker compose + health check.

        Special case: stacklet_id == "all" brings up every installed
        stacklet in forward dependency order (deps before dependents).
        `answers` settle a first run's setup questions (`stack.configure`).
        """
        if stacklet_id == "all":
            return self._up_all()

        with self._run(stacklet_id):
            return self._ended(stacklet_id, self._up_one(stacklet_id, answers))

    def _up_one(self, stacklet_id: str, answers: dict | None) -> dict:
        """`up` of one stacklet, inside its run lock."""
        self._say_bots_wait()
        result = self._start(stacklet_id, answers)
        if "error" in result or "cancelled" in result:
            return result
        stopped.remove(self.stack.instance_dir, [stacklet_id])
        result = self._migrate(stacklet_id, result)
        if "migrations" in result:
            self._say_bots_wait(still=True)
        return result

    def _run(self, *stacklet_ids: str):
        """The run locks of `stacklet_ids` and the stack's lock for a `with`
        block; refuses with `runs.AlreadyRunning` when another process runs
        one of them, and waits, saying so, while another run goes on."""
        return runs.hold(self.stack.instance_dir, stacklet_ids, waiting=_waiting(self.stack))

    def holding(self, stacklet_ids: list[str]):
        """`_run` for a whole command, the core refresh at its end included:
        the ids that name a stacklet, or only the stack's lock for none."""
        return self._run(*self._known(stacklet_ids))

    def _ended(self, stacklet_id: str, result: dict) -> dict:
        """`result`, recorded as the result of the stacklet's run: its run
        log ends with it (`stack.run_log`). The last one recorded wins."""
        run_log.record_result(self.stack.instance_dir, stacklet_id, result)
        return result

    def _say_bots_wait(self, still: bool = False) -> None:
        """Say which migrations the bots wait for, if any.

        Before anything starts, because the bot runner holds its bots from
        its start until no installed stacklet has a migration left to run
        (stacklets/core/bot-runner/main.py), and so do the memory curator
        and the agent's commands. `still` is after the run: one that failed
        keeps them waiting until a `stack up` gets it through. With nothing
        pending it says nothing.
        """
        keys = self.stack.unmigrated()
        if not keys:
            return
        if still:
            self.stack.output.warn(
                f"Bots keep waiting until these migrations have run: {', '.join(keys)}")
        else:
            self.stack.output.step(f"Bots wait until these migrations have run: {', '.join(keys)}")

    def _start(self, stacklet_id: str, answers: dict | None = None) -> dict:
        """Everything `up` does short of the migrations: framework, Docker,
        health, `on_install_success` on a first run, `on_start_ready`.

        `healthy` in the result says whether every health check passed,
        which decides whether the migrations may run.

        A requirement not set up that asks nothing is started first
        (`_start_requirements`); `Stack.up` refuses for any other.
        `stack.snapshot.guard` refuses a start that would lose the way
        back: a stacklet whose last snapshot failed, or whose rollback
        stopped halfway.
        """
        failed = (snapshot_guard.starting(self.stack, stacklet_id)
                  or self._start_requirements(stacklet_id))
        if failed:
            return failed
        result = self.stack.up(stacklet_id, answers)
        if "error" in result or "cancelled" in result:
            return result

        stacklet = self.stack._find_stacklet(stacklet_id)
        if not stacklet:
            return result

        stacklet_dir = Path(stacklet["path"])
        manifest = stacklet.get("manifest", {})
        env_dict = result.get("env", {})
        first_run = result.get("first_run", False)

        _, net_err = docker.ensure_network()
        if net_err:
            return {"error": f"Docker network error: {net_err}"}

        compose_file = docker.find_compose_file(stacklet_dir)
        if compose_file:
            compose_env = compose_images.compose_env(self.stack, env_dict)
            # A restart pulls and builds before it stops anything
            # (`prepare_images`). Its starts do not do that again.
            if stacklet_id not in self._images_ready:
                failed = compose_images.pull_and_build(
                    self.stack, compose_file, compose_env, bool(manifest.get("build")))
                if failed:
                    return failed

            with self.stack.output.spinner("Starting containers"):
                code, err = docker.compose_up(compose_file, Path(stacklet["env_file"]), env=compose_env)
            if code != 0:
                return {"error": "Failed to start services", "output": err}

        self._reload_proxy()

        # Health checks run first, so hooks can assume the service is
        # healthy. Also without containers: on_start started the services.
        unanswered = _wait_for_health(self.stack, manifest)
        healthy = not unanswered

        if first_run:
            # Hook failure must propagate — a silently-failed post-install
            # leaves the stacklet half-bootstrapped (no admin, no rooms)
            # and the marker correctly stays absent for a retry.
            success = self.stack.run_on_install_success(
                stacklet_id, step_fn=self.stack.output.step)
            if not success:
                return {"error": "on_install_success hook failed"}

        # on_start_ready: runs every up, after health checks pass.
        # The service is healthy and accepting API calls. Use this for
        # seeding data, syncing accounts, or anything that needs the
        # service running. Idempotent hooks only.
        from ..hooks import HookResolver, build_hook_ctx
        ready_resolver = HookResolver(stacklet_dir)
        if ready_resolver.resolve("on_start_ready"):
            # Rendered again, not the env from the start of this run:
            # on_install_success may have written secrets since (tokens,
            # seeds) that templates reference. The containers keep the
            # env they were started with; this hook reads the current one.
            ready_ctx = build_hook_ctx(
                stacklet_id, env=render.env(self.stack, stacklet_id),
                step_fn=self.stack.output.step, stack=self.stack,
            )
            ready_resolver.run("on_start_ready", ready_ctx)

        result["name"] = stacklet.get("name", stacklet_id)
        result["port"] = stacklet.get("port")
        result["description"] = stacklet.get("description", "")
        result["manifest"] = manifest
        result["healthy"] = healthy
        result["unanswered"] = unanswered
        return result

    def _start_requirements(self, stacklet_id: str) -> dict | None:
        """Start the requirements of `stacklet_id` that nobody has to
        answer for (`Stack.starts_first`), each as a `stack up` of its own
        would, inside this run: its steps show in this run's output and
        log. None when each is set up afterwards; the failed one's result,
        its error naming it, when one did not start.

        The requirement is started inside its own run lock, so a destroy
        or a start of it cannot act on it meanwhile, and its steps go to
        its run log and to this run's. The lock is not waited for: the run
        that holds it may wait in the queue behind this one (`runs.hold`),
        and then neither would ever go on. A requirement whose lock is held
        stops this start at once: its error names the run that holds it,
        and its `problems` say to start this one again once that run ended.

            cli._start_requirements("memory")   # sets up Code first; None
        """
        name = (self.stack._find_stacklet(stacklet_id) or {}).get("name", stacklet_id)
        for dep in self.stack.starts_first(stacklet_id):
            dep_name = (self.stack._find_stacklet(dep) or {}).get("name", dep)
            try:
                with self._run(dep), run_log.focus(self.stack.instance_dir, [stacklet_id, dep]):
                    if self.stack._is_set_up(dep):
                        continue
                    self.stack.output.step(f"Setting up what {name} needs")
                    result = self._start(dep)
                    if "error" not in result and "cancelled" not in result:
                        result = self._migrate(dep, result)
                    self._ended(dep, result)
            except runs.AlreadyRunning as busy:
                return {"error": f"{dep_name}, which {name} needs, cannot be set up now: {busy}",
                        "running": busy.holder,
                        "problems": [f"When that run has ended: stack up {stacklet_id}"]}
            if "error" in result or "cancelled" in result:
                reason = result.get("error") or result.get("cancelled")
                return {**result, "error": f"{dep_name}, which {name} needs, did not start: {reason}"}
        return None

    def _migrate(self, stacklet_id: str, result: dict) -> dict:
        """Run the stacklet's pending migrations once it is up and healthy.

        A failure turns `result` into an error, with the containers left
        running: new code on unmigrated data is not a success, and the
        exit code is what scripts and agents read. With nothing pending
        nothing is printed and `result` comes back as it was.
        """
        if not result.get("healthy", True):
            migrations = self.stack.migrations(stacklet_id)
            if migrations and migrations.status().pending:
                self.stack.output.warn(
                    f"Migrations of {stacklet_id} wait until its health checks pass")
            return result

        outcome = self.stack.migrate(stacklet_id)
        if not outcome:
            return result
        result["migrations"] = outcome
        if "error" in outcome:
            result.update(ok=False, error=outcome["error"])
        elif outcome.get("failed"):
            key = next(iter(outcome["failed"]))
            result.update(ok=False, error=f"Migration {key} failed",
                          problems=[f"Fix the cause, then: stack up {stacklet_id}"])
        return result

    def down(self, stacklet_id: str) -> dict:
        """Stop: Stack.down() + Docker compose stop.

        Special case: stacklet_id == "all" stops every currently-running
        stacklet in reverse dependency order (dependents first).
        """
        if stacklet_id == "all":
            return self._down_all()
        with self._run(stacklet_id):
            return self._ended(stacklet_id, self._down_one(stacklet_id))

    def _down_one(self, stacklet_id: str) -> dict:
        """`down` of one stacklet, inside its run lock."""
        result = self.stack.down(stacklet_id)
        if "error" in result:
            return result

        stacklet_dir = Path(result.get("path", ""))
        compose_file = docker.find_compose_file(stacklet_dir)
        if compose_file:
            # Always re-render .env first, exactly as up does. compose reads
            # the whole file before it acts, so a stale .env that is missing a
            # newly-added variable (a merge that adds a mount, for example)
            # makes every command invalid, stop included, and the stacklet
            # becomes unstoppable until env is regenerated by hand. Refreshing
            # only when .env is absent left that gap.
            try:
                self.stack.refresh_env(stacklet_id)
            except ValueError:
                pass
            code, output = docker.compose_stop(
                compose_file, env_file.located(self.stack.instance_dir, stacklet_dir))
            self._reload_proxy()
            result = {"stacklet": stacklet_id, "action": "down",
                      "ok": code == 0, "output": output}
            if code != 0:
                # Surface the compose error instead of the caller's generic
                # "unknown error", which hid the real cause.
                result["error"] = output or "docker compose stop failed"
            return result
        self._reload_proxy()
        return {"stacklet": stacklet_id, "action": "down", "ok": True}

    def _down_all(self) -> dict:
        """Stop every running stacklet in reverse dependency order.

        Running is what `Stack.running_ids` says: containers, or up without
        them. Stopped/available stacklets are untouched. Dependents shut
        down before their deps so services making outbound calls don't
        error on a disappearing backend.
        """
        return self._down_ordered(self.stack.running_ids())

    def down_many(self, stacklet_ids: list[str]) -> dict:
        """Stop the named stacklets, dependents first.

        Every id is checked before anything stops, so a typo in one
        leaves the rest running rather than half the list stopped.
        """
        unknown = self._unknown(stacklet_ids)
        if unknown:
            return {"ok": False, "error": f"Unknown stacklet: {', '.join(unknown)}",
                    "stopped": [], "errors": []}
        return self._down_ordered(set(stacklet_ids))

    def _down_ordered(self, include: set[str]) -> dict:
        order = _reverse_dependency_order(self.stack.discover(), include)

        stopped: list[str] = []
        errors: list[dict] = []
        with self._run(*order):
            for sid in order:
                result = self.down(sid)
                if result.get("ok"):
                    stopped.append(sid)
                else:
                    errors.append({"stacklet": sid, "result": result})

        return {"ok": not errors, "stopped": stopped, "errors": errors}

    def _up_all(self) -> dict:
        """Bring up every installed stacklet in forward dependency order.

        Symmetric peer to `_down_all`. Operates on *installed* stacklets
        (those past on_install_success); a stacklet that has never been
        set up isn't auto-installed here — `stack up all` is a
        refresh-everything verb, not a first-time installer.

        Deps come up before their dependents so the framework's health
        probes have something to talk to.
        """
        return self._up_ordered(set(self.installed()))

    def installed(self) -> list[str]:
        """The ids `up all` starts: every stacklet past its first setup."""
        return [s["id"] for s in self.stack.discover() if self.stack.is_installed(s["id"])]

    def up_many(self, stacklet_ids: list[str], answers: dict | None = None) -> dict:
        """Bring up the named stacklets, dependencies first.

        Checked the same way as `down_many`: an unknown id starts nothing.
        """
        unknown = self._unknown(stacklet_ids)
        if unknown:
            return {"ok": False, "error": f"Unknown stacklet: {', '.join(unknown)}",
                    "started": [], "errors": []}
        return self._up_ordered(set(stacklet_ids), answers)

    def _up_ordered(self, include: set[str], answers: dict | None = None) -> dict:
        """Start every stacklet first, then run their migrations, both in
        dependency order. A migration may need another stacklet's service
        (a bot-runner command needs core), and one that was started later
        in the same command is then already up. Whatever acts on the data
        waits for them meanwhile (`_say_bots_wait`)."""
        order = _dependency_order(self.stack.discover(), include)
        with self._run(*order):
            return self._up_in_order(order, answers)

    def _up_in_order(self, order: list[str], answers: dict | None) -> dict:
        """`_up_ordered` inside the run locks of every stacklet in `order`."""
        self._say_bots_wait()

        started: list[str] = []
        errors: list[dict] = []
        results: dict[str, dict] = {}
        # Each stacklet's lock taken again around its own part, so its
        # steps and its result land in its own run log.
        for sid in order:
            with self._run(sid):
                result = self._start(sid, answers)
            if "error" in result or "cancelled" in result:
                errors.append({"stacklet": sid, "result": self._ended(sid, result)})
            else:
                started.append(sid)
                results[sid] = result
                stopped.remove(self.stack.instance_dir, [sid])

        migrated = False
        for sid in started:
            with self._run(sid):
                result = self._ended(sid, self._migrate(sid, results[sid]))
            migrated = migrated or "migrations" in result
            if "error" in result:
                errors.append({"stacklet": sid, "result": result})
        if migrated:
            self._say_bots_wait(still=True)

        first_runs = [sid for sid in started if results[sid].get("first_run")]
        return {"ok": not errors, "started": started, "errors": errors,
                "first_run": first_runs}

    def _known(self, stacklet_ids: list[str]) -> list[str]:
        """The ids of `stacklet_ids` that name a stacklet; a lock file is
        made only for those."""
        unknown = set(self._unknown(stacklet_ids))
        return [sid for sid in stacklet_ids if sid not in unknown]

    def _unknown(self, stacklet_ids: list[str]) -> list[str]:
        known = {s["id"] for s in self.stack.discover()}
        return [sid for sid in stacklet_ids if sid not in known]

    def destroy(self, stacklet_id: str) -> dict:
        """Destroy: Docker compose down + Stack.destroy(), in its run lock."""
        with self._run(stacklet_id):
            return self._ended(stacklet_id, self._removed(stacklet_id, self.stack.destroy))

    def tear_down(self, stacklet_id: str) -> dict:
        """Docker compose down + Stack.tear_down(), in its run lock: a
        destroy that keeps the stacklet's data folder (`stack uninstall`)."""
        with self._run(stacklet_id):
            return self._ended(stacklet_id, self._removed(stacklet_id, self.stack.tear_down))

    def _removed(self, stacklet_id: str, remove) -> dict:
        """Stop the stacklet's containers, then `remove(stacklet_id)`
        (`Stack.destroy` or `Stack.tear_down`). Containers that do not stop
        end it before `remove` runs."""
        stacklet = self.stack._find_stacklet(stacklet_id)
        if not stacklet:
            return {"error": f"Stacklet '{stacklet_id}' not found"}

        stacklet_dir = Path(stacklet["path"])
        compose_file = docker.find_compose_file(stacklet_dir)
        if compose_file:
            if not env_file.located(self.stack.instance_dir, stacklet_dir).exists():
                try:
                    self.stack.refresh_env(stacklet_id)
                except ValueError:
                    pass
            self.stack.output.step("Stopping containers...")
            code, output = docker.compose_down(
                compose_file, env_file.located(self.stack.instance_dir, stacklet_dir))
            if code != 0:
                return {"error": "Failed to stop containers", "output": output}
            self.stack.output.step("Containers removed")

        result = remove(stacklet_id)
        self._reload_proxy()
        return result

    def _reload_proxy(self) -> None:
        """Have the running proxy load the Caddyfile the framework just wrote.

        Called after every change to which stacklets are up.
        """
        self.stack.load_caddyfile()


# ── Output formatting ────────────────────────────────────────────────────

def print_up_success(result: dict, stck: Stack) -> None:
    """Welcome screen after successful stack up.

    The AI (`is_the_ai`) is called running only when its health checks
    answered. A start that ended with a failed check names each such
    check with its hint instead, because the bots and the agent depend on
    the AI and its admin acts on that line. The exit code stays 0, as for
    every stacklet that started but does not answer.
    """
    from ..prompt import TEAL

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

    # Login credentials for the admin user
    manifest = result.get("manifest", {})
    login_field = manifest.get("login_field")
    if login_field:
        from ..users import get_admin_user, user_id
        admin = get_admin_user(stck.instance_dir)
        if admin:
            login = admin.get("email", "") if login_field == "email" else user_id(admin)
            password = passwords.stored(stck, user_id(admin)) or ""
            print(f"  {'Login':<14}  {TEAL}{login}{RESET} / {TEAL}{password}{RESET}")

    for svc_name, svc_status in result.get("native_services", []):
        print(f"  {svc_name:<14}  {svc_status}")

    data_dir = str(stck.data / sid) + "/"
    home = str(Path.home())
    display = data_dir.replace(home, "~", 1) if data_dir.startswith(home) else data_dir
    print(f"  {'Your data':<14}  {DIM}{display}{RESET}")
    print()

    # Warnings are streamed by the output adapter as they happen, which
    # is before the containers start and also covers `up all`, where no
    # banner is printed. The result still carries them for API callers.

    # Next steps — rendered from manifest hints with credentials
    hints = result.get("hints", [])
    if hints:
        print(f"  {BOLD}Next steps{RESET}")
        for hint in hints:
            print(f"  {DIM}\u2022{RESET} {hint}")
        print()

    print("  " + "\u2500" * w)
    print()


# ── Command handlers ──────────────────────────────────────────────────────

def handle_up(stck, args):
    """`stack up`: start what the command line names and say how it went.

    With `--events` the run is also reported on stdout as it happens, one
    JSON object per line, ending with one `result` (ADR-020); everything
    people read goes to stderr then. The exit code is the same either way.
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
    from ..output import events_on_stdout
    terminal = stck.output
    with events_on_stdout(terminal) as events:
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
    # (`stacklets/ai/speech_setting.py`). Other stacklets don't read it, so
    # setting it here for `up all` is harmless.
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
    # questions and the preparation, so it asks nothing and downloads
    # nothing. The others go on; the refused ones fail the command as a
    # failed preparation does.
    refused, targets = snapshot_guard.split(stck, targets)
    if refused and not targets:
        if ids or everything:
            return _failed_to_start(_counting({"ok": False, "started": [], "errors": []}, refused))
        print_error(refused[args.stacklet])
        return refused[args.stacklet], 1
    # `up all` starts what is set up, which has nothing to ask: it only
    # claims its list before its turn.
    with _its_run(stck, targets, [] if everything else targets, answers) as turn:
        if turn.ended:
            return turn.ended
        return _up_in_its_run(stck, cli, args, ids, answers, targets,
                              {**refused, **turn.unprepared})


class BeforeTheTurn(NamedTuple):
    """What a run learned before its turn (`_its_run`): `ended` is the
    `(result, 1)` the command ends with, or None when it goes on;
    `unprepared` maps each stacklet whose preparation failed to that
    preparation's result. The run starts and stops none of them.

        BeforeTheTurn(None, {"ai": {"error": "...needs 6.2 GB..."}})   # the others start
    """

    ended: tuple[dict, int] | None
    unprepared: dict[str, dict]


@contextlib.contextmanager
def _its_run(stck, held: list[str], starts: list[str], answers: dict | None):
    """The run of a command that starts stacklets, from its claim to its
    end. Yields a `BeforeTheTurn` once the run has its turn, or one whose
    `ended` is set when the command ends before any turn: an open setup
    question, or a failed preparation of every stacklet in `held`.

    In the run locks of `held` only, before the turn: the setup questions
    of the first starts among `starts` (`_ask_first`), then the
    preparation of each stacklet in `held` (`_prepare_first`). A person can
    take hours to answer, a preparation half an hour to download, and a run
    with the turn would hold up every other run meanwhile. Then one run at a time, from the start to the end of core's
    refresh (`stack.runs`); a run that queues says so in its events.

    One failed preparation among several ends only that stacklet's part:
    `up all` or a restart starts the others, and leaves out each one in
    `unprepared` (`_left`, `_counting`).
    """
    with runs.claim(stck.instance_dir, held):
        ended = _ask_first(stck, starts, answers)
        unprepared = {} if ended else _prepare_first(stck, held)
        if unprepared and set(held) <= set(unprepared):
            ended = (_counting({"ok": False, "started": [], "errors": [],
                                "error": "; ".join(r.get("error", "") for r in unprepared.values())},
                               unprepared)
                     if len(unprepared) > 1 else next(iter(unprepared.values())), 1)
        if ended:
            yield BeforeTheTurn(ended, unprepared)
            return
        with runs.hold(stck.instance_dir, held, waiting=_waiting(stck)):
            yield BeforeTheTurn(None, unprepared)


@contextlib.contextmanager
def _restart_run(stck, held: list[str], starts: list[str]):
    """`_its_run` for a restart, which takes no answers; yields the
    stacklets whose preparation failed (`BeforeTheTurn.unprepared`). Exits
    with 1 when the command ended before its turn: `_ask_first` or
    `_prepare_first` has said why on stderr, where the host API reads a
    failed command's error, and in the run log."""
    with _its_run(stck, held, starts, None) as turn:
        if turn.ended:
            sys.exit(1)
        yield turn.unprepared


def _left(stacklet_ids, unprepared: dict[str, dict]) -> list[str]:
    """The stacklets among `stacklet_ids` the run starts or stops: those
    whose preparation did not fail.

        _left(["ai", "docs"], {"ai": {"error": "..."}})    # ["docs"]
    """
    return [sid for sid in stacklet_ids if sid not in unprepared]


def _counting(result: dict, unprepared: dict[str, dict]) -> dict:
    """`result` of `up_many` with each failed preparation added to its
    errors, so the command fails and names them; `result` itself when
    every preparation succeeded.

        _counting({"ok": True, "started": ["docs"], "errors": []},
                  {"ai": {"error": "..."}})
        # {"ok": False, "started": ["docs"], "errors": [{"stacklet": "ai", ...}]}
    """
    if not unprepared:
        return result
    failed = [{"stacklet": sid, "result": r} for sid, r in unprepared.items()]
    return {**result, "ok": False, "errors": [*result.get("errors", []), *failed]}


def _failed_to_start(result: dict) -> tuple[dict, int]:
    """Say which stacklets of a multi-stacklet start failed, each with its
    error, because a refusal names the command that goes on; `(result, 1)`."""
    print_error({"error": result.get("error") or "Some stacklets failed to start",
                 "problems": [restart_cli.problem_line(e) for e in result.get("errors", [])]})
    return result, 1


def _ended_with(result: dict, unprepared: dict[str, dict]) -> tuple[dict, int]:
    """The end of a start whose stacklets all started: `(result, 0)`, or
    `(result, 1)` with each failed preparation or refused start counted
    (`_counting`) and named once more after the lines of what started."""
    if not unprepared:
        return result, 0
    print_error({"error": "Some stacklets did not start",
                 "problems": [restart_cli.problem_line({"stacklet": sid, "result": r})
                              for sid, r in unprepared.items()]})
    return _counting(result, unprepared), 1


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


def _up_in_its_run(stck, cli, args, ids, answers, targets,
                   unprepared: dict[str, dict]) -> tuple[dict, int]:
    """`_up` once its run holds its locks: (result, exit code). `up all`
    starts `targets`, the list its run claimed. A stacklet in `unprepared`
    is not started, and fails the command."""
    from ..prompt import TEAL
    if ids:
        result = cli.up_many(_left(ids, unprepared), answers)
        if not result.get("ok"):
            return _failed_to_start(_counting(result, unprepared))
        for sid in result["started"]:
            print(f"  {GREEN}✓{RESET} {sid}: started")
        # Also when core is among them, because core started before the
        # others were set up. Its env does not name them yet.
        _refresh_core(stck, "all", first_run=bool(result.get("first_run")))
        return _ended_with(result, unprepared)

    if args.stacklet == "all":
        print(f"\n  Bringing up {TEAL}all installed stacklets{RESET}...\n",
              file=sys.stderr)
        result = cli.up_many(_left(targets, unprepared))
        started = result.get("started", [])
        if not result.get("ok"):
            return _failed_to_start(_counting(result, unprepared))
        if not started and not unprepared:
            print(f"  {DIM}Nothing is installed yet — run `stack install` first.{RESET}")
            return result, 0
        for sid in started:
            print(f"  {GREEN}✓{RESET} {sid}: started")
        _refresh_core(stck, "all", first_run=bool(result.get("first_run")))
        return _ended_with(result, unprepared)

    stacklet = stck._find_stacklet(args.stacklet)
    name = stacklet.get("name", args.stacklet) if stacklet else args.stacklet
    print(f"\n  Bringing up {TEAL}{name}{RESET}...\n", file=sys.stderr)
    result = cli.up(args.stacklet, answers)
    if "cancelled" in result:
        print(f"  {DIM}{result['cancelled']}{RESET}", file=sys.stderr)
        return result, 1
    if result.get("ok"):
        print_up_success(result, stck)
        _notify_up(stck, result)
        _refresh_core(stck, args.stacklet, first_run=bool(result.get("first_run")))
        return result, 0
    print_error(result)
    # A failed migration leaves the stacklet running, so it did not
    # fail to start. A setup question left open is not a failure either:
    # nothing started, and the answer is what is missing. A refusal of
    # `stack.snapshot.guard` neither: the stacklet runs as it did.
    if (args.stacklet != "messages" and "migrations" not in result and "form" not in result
            and not result.get("refused")):
        _notify(stck, _server_room_lines(stck)["failed"].format(name=name))
    return result, 1


def handle_restart(stck, args):
    """`stack restart`: down and up, inside the run locks of what it
    restarts, so no other run slips in between the two."""
    cli = CLI(stck)

    # No argument: restart exactly what is running code the checkout has
    # moved past. `all` stays the sledgehammer for when you want the lot.
    with_snapshot = getattr(args, "with_snapshot", False)
    if not args.stacklet:
        _restart_stale(stck, cli, yes=getattr(args, "yes", False), with_snapshot=with_snapshot)
        return

    ids = _many_ids(args)
    if ids:
        # Stop the lot before starting any, as `all` does, so nothing comes
        # back up against a dependency that is about to go down. Infra
        # stays up and is recreated last (`restart_cli.KEPT_RUNNING`).
        with _restart_run(stck, cli._known(ids), cli._known(ids)) as unprepared:
            ids = _left(ids, unprepared)
            compose_images.ready_or_exit(stck, cli, cli._known(ids), ids)
            before = restart_cli.record_or_exit(stck, ids, with_snapshot)
            down_result = restart_cli.stop_all_but_kept(stck, cli, ids, with_snapshot)
            taken = restart_cli.take_or_exit(stck, before)
            restart_cli.stopped_or_exit(stck, cli._known(ids), down_result)
            up_result = restart_cli.start_then_recreate(stck, cli, ids, with_snapshot)
        restart_cli.keep_and_say(stck, taken)
        if not up_result.get("ok"):
            _failed_to_start(_counting(up_result, unprepared))
            sys.exit(1)
        for sid in up_result["started"]:
            print(f"  {GREEN}✓{RESET} {sid}: restarted")
        _tell_how_to_pair(stck, up_result["started"])
        if _ended_with(up_result, unprepared)[1]:
            sys.exit(1)
        return

    if args.stacklet == "all":
        # Whole-stack restart: stop everything running, then bring up
        # every installed stacklet. The two phases use their own
        # dependency orderings (reverse for down, forward for up) so
        # services dance off and back on without talking to dead deps.
        from ..prompt import TEAL
        print(f"\n  Restarting {TEAL}the whole stack{RESET}...\n",
              file=sys.stderr)
        installed = cli.installed()
        # A run of what it stops or starts; the other stacklets held
        # without a run of them (`runs.reserve`), as `down all` does, so
        # their last runs stay as they were.
        touched = sorted(set(installed) | set(stck.running_ids()))
        resting = [st["id"] for st in stck.discover() if st["id"] not in touched]
        with runs.reserve(stck.instance_dir, resting), \
                _restart_run(stck, touched, []) as unprepared:
            compose_images.ready_or_exit(stck, cli, touched, _left(installed, unprepared))
            before = restart_cli.record_or_exit(stck, _left(installed, unprepared), with_snapshot)
            down_result = restart_cli.stop_all_but_kept(stck, cli, _left(sorted(stck.running_ids()), unprepared), with_snapshot)
            taken = restart_cli.take_or_exit(stck, before)
            restart_cli.stopped_or_exit(stck, touched, down_result)
            up_result = restart_cli.start_then_recreate(stck, cli, _left(installed, unprepared), with_snapshot)
        restart_cli.keep_and_say(stck, taken)
        if not up_result.get("ok"):
            _failed_to_start(_counting(up_result, unprepared))
            sys.exit(1)
        for sid in up_result.get("started", []):
            print(f"  {GREEN}✓{RESET} {sid}: restarted")
        _tell_how_to_pair(stck, up_result.get("started", []))
        if _ended_with(up_result, unprepared)[1]:
            sys.exit(1)
        return

    with _restart_run(stck, [args.stacklet], cli._known([args.stacklet])):
        compose_images.ready_or_exit(stck, cli, [args.stacklet], [args.stacklet])
        before = restart_cli.record_or_exit(stck, [args.stacklet], with_snapshot)
        down_result = restart_cli.stop_unless_kept(stck, cli, args.stacklet, with_snapshot)
        taken = restart_cli.take_or_exit(stck, before)
        restart_cli.stopped_or_exit(stck, [args.stacklet], down_result)
        result = cli.up(args.stacklet)
    restart_cli.keep_and_say(stck, taken)
    if "error" in result:
        print_error(result); sys.exit(1)
    else:
        print_up_success(result, stck)
        _tell_how_to_pair(stck, [args.stacklet])


def _restart_stale(stck, cli, yes=False, with_snapshot=False):
    """Restart the stacklets whose containers predate the code on disk.

    Only the ones it can prove: a container stamped with the commit it
    was started from. A stacklet whose containers carry no stamp is left
    running and named, because silently skipping it is how someone
    concludes the update was applied when it was not.
    """
    from ..prompt import TEAL, confirm

    listing = stck.list()
    stale = listing.get("stale", [])
    running = {s["id"] for s in listing["stacklets"] if s.get("online") or s.get("starting")}
    unknown = sorted(running - set(stale) - set(stck.started_commits()))

    if not stale:
        print(f"\n  {GREEN}\u2713{RESET}  Everything running is on the current code.")
        if unknown:
            print(f"  {DIM}Cannot tell for: {', '.join(unknown)}. "
                  f"Run stack up <id> if you changed its config.{RESET}")
        print()
        return

    print(f"\n  {BOLD}Restarting{RESET} {TEAL}{', '.join(stale)}{RESET} "
          f"{DIM}(running code the checkout has moved past){RESET}")
    if unknown:
        print(f"  {DIM}Not touched, no commit stamp to compare: "
              f"{', '.join(unknown)}{RESET}")
    print()

    if not yes and sys.stdin.isatty():
        if not confirm(f"Restart {len(stale)} stacklet(s)?"):
            print(f"  {DIM}Aborted{RESET}\n")
            return

    # Stopped together and started together, as `restart a b` does, so
    # the migrations run after every stale stacklet is back, in
    # dependency order. Infra stays up and is recreated last, after the
    # other stacklets' migrations.
    with _restart_run(stck, stale, stale) as unprepared:
        ids = _left(stale, unprepared)
        compose_images.ready_or_exit(stck, cli, stale, ids)
        before = restart_cli.record_or_exit(stck, ids, with_snapshot)
        down_result = restart_cli.stop_all_but_kept(stck, cli, ids, with_snapshot)
        taken = restart_cli.take_or_exit(stck, before)
        restart_cli.stopped_or_exit(stck, stale, down_result)
        result = _counting(restart_cli.start_then_recreate(stck, cli, ids, with_snapshot), unprepared)
    failed = {e["stacklet"]: e["result"].get("error", "") for e in result["errors"]}
    for sid in stale:
        if sid in failed:
            print(f"  {RED}\u2717{RESET} {sid}: {failed[sid]}")
        else:
            print(f"  {GREEN}\u2713{RESET} {sid}: restarted")

    print()
    restart_cli.keep_and_say(stck, taken)
    _tell_how_to_pair(stck, [sid for sid in stale if sid not in failed])
    if failed:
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
    import html

    from ..devices import first_pairing
    from ..devices import notice as devices_notice
    from ..installer import _pair_the_admins_phone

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
        _pair_the_admins_phone(stck, wait=False)
    else:
        print(f"  {first_pairing.your_phone_line(root)}")
    if others := first_pairing.others_line(root):
        print(f"  {others}")
    print(f"  {first_pairing.ADMIN_LINK_LINE}\n")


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
