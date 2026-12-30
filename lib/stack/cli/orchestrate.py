"""The start and the stop of a stacklet: the framework's part and Docker's.

    cli = CLI(stck)
    cli.up("photos")                    # {"ok": True, "healthy": True, ...}
    cli.down_many(["photos", "docs"])   # {"ok": True, "stopped": [...], ...}
    refresh_core(stck, "photos")        # core reads what photos just wrote

`Stack` has the framework's part: hooks, the rendered env, secrets and markers. `CLI`
adds the images, the containers and the health checks. It also runs the
migrations and holds the run locks. It returns results and prints no
command's answer.

The commands that use it are in `up.py`, `restart.py`, `stack.stopped.down`,
`stack.removal` and `stack.installer`. They import this
module at their top. It imports only `common.py` of `stack.cli`.
"""

from __future__ import annotations

import time
from pathlib import Path

from .. import caddy, compose_images, core_refresh, docker, env_file, render, run_log, runs, stopped
from ..hooks import HookResolver, build_hook_ctx
from ..snapshot import guard as snapshot_guard
from ..stack import Stack
from ..updater import Checkout, stale_stacklets
from .common import _dependency_order, _reverse_dependency_order, _wait_for_health, _waiting


class CLI:
    """Orchestrates Stack lifecycle with Docker container management.

    Stack.up() handles framework logic (env, hooks, secrets).
    CLI.up() adds Docker operations (network, pull, compose, health).

    `up`, `down`, `destroy` and their many-stacklet forms hold each
    stacklet's run lock for the whole run (`stack.runs`). A second run of
    one stacklet from another process raises `runs.AlreadyRunning` before
    it changes anything.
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
        first_run = result.get("first_run", False)

        _, net_err = docker.ensure_network()
        if net_err:
            return {"error": f"Docker network error: {net_err}"}

        failed = self._start_containers(stacklet_id, stacklet_dir, manifest, result.get("env", {}))
        if failed:
            return failed

        self._reload_proxy()

        # Health checks run first, because hooks assume that the service is
        # healthy. Also without containers: on_start started the services.
        unanswered = _wait_for_health(self.stack, manifest)
        healthy = not unanswered

        if first_run:
            # A hook that fails must fail the start, because the stacklet is
            # only half set up then (no admin, no rooms). The marker stays
            # absent for a retry.
            success = self.stack.run_on_install_success(
                stacklet_id, step_fn=self.stack.output.step)
            if not success:
                return {"error": "on_install_success hook failed"}

        self._run_start_ready(stacklet_id, stacklet_dir)

        result["name"] = stacklet.get("name", stacklet_id)
        result["port"] = stacklet.get("port")
        result["description"] = stacklet.get("description", "")
        result["manifest"] = manifest
        result["healthy"] = healthy
        result["unanswered"] = unanswered
        return result

    def _start_containers(self, stacklet_id: str, stacklet_dir: Path, manifest: dict,
                          env: dict) -> dict | None:
        """Pull, build and start the containers of a stacklet that has a
        compose file. None when they started, else the error's result."""
        compose_file = docker.find_compose_file(stacklet_dir)
        if not compose_file:
            return None
        compose_env = compose_images.compose_env(self.stack, env)
        # A restart pulls and builds before it stops anything
        # (`prepare_images`). Its starts do not do that again.
        if stacklet_id not in self._images_ready:
            failed = compose_images.pull_and_build(
                self.stack, compose_file, compose_env, bool(manifest.get("build")))
            if failed:
                return failed

        with self.stack.output.spinner("Starting containers"):
            code, err = docker.compose_up(
                compose_file, env_file.located(self.stack.instance_dir, stacklet_dir), env=compose_env)
        if code != 0:
            return {"error": "Failed to start services", "output": err}
        return None

    def _run_start_ready(self, stacklet_id: str, stacklet_dir: Path) -> None:
        """Run the stacklet's `on_start_ready` hook, if it has one.

        It runs on every up, after the health checks. The service then
        accepts API calls, which seeding data and syncing accounts need.
        Hooks here are idempotent.
        """
        ready_resolver = HookResolver(stacklet_dir)
        if ready_resolver.resolve("on_start_ready"):
            # Rendered again, not the env from the start of this run:
            # on_install_success may have written secrets since (tokens,
            # seeds) that templates reference. The containers keep the
            # env they were started with. This hook reads the current one.
            ready_ctx = build_hook_ctx(
                stacklet_id, env=render.env(self.stack, stacklet_id),
                step_fn=self.stack.output.step, stack=self.stack,
            )
            ready_resolver.run("on_start_ready", ready_ctx)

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
            # the whole file before it acts. A stale .env can miss a new
            # variable, for example after a merge that adds a mount. Every
            # command is then invalid, stop included.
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

        Every id is checked before anything stops, because a typo in one
        must not leave half the list stopped.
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
        # Each stacklet's lock is taken again around its own part, because
        # its steps and its result belong in its own run log.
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
        caddy.load_caddyfile(self.stack)


# ── Core reads what a start wrote ─────────────────────────────────────────────

def refresh_core(stck, stacklet_id, first_run=False):
    """Render core's env again and recreate the containers whose values
    changed. After a stacklet's first run, recreate the bot runner too.

    Called at the end of `stack up <id>`, `stack down <id>` and `stack
    destroy <id>` for any stacklet but core. Core's env reads secrets other stacklets write in their first run, and compose
    does not see a changed env file on its own. `stack.core_refresh` decides
    which containers are recreated, and keeps the tools server running. A
    second `stack up photos` leaves core running: the rendered env file
    equals the one core was started with, and Docker is asked nothing.

    Between an update and its `stack restart`, core's containers run code
    the checkout has moved past. Core and its env file are then left as they
    are, and the admin is told to run `stack restart`. Core's new compose
    can publish a port that an old container of another stacklet still
    holds. A recreate of core alone would then fail and leave the dashboard
    down. `stack restart` stops every stale stacklet before it starts any,
    and applies core's new code and env together. A running infra is the
    exception: it stays up and is recreated last (`restart_cli.KEPT_RUNNING`).

    It runs inside the command's run (`runs.hold`), because a run that used
    core during the recreate would fail. An example is memory's migrations,
    which write through core's card door.

    The refresh ends only once everything that answered before the recreate
    answers again. That is core's dashboard and the health checks that go
    through core. Memory's is one: it asks the curator through core's card
    door. Core's own health check answers within a second of the recreate,
    before the rest of core is back. A check that did not answer before is not waited for.

    Changes on disk: core's env file. A failed recreate puts the previous
    one back, because the file must say what core runs. The next start sees
    the difference again and retries. A render error
    raises, as before, and recreates nothing. A failed recreate is
    reported as a step, not raised: the stacklet the admin started is up.
    """
    if stacklet_id == "core":
        return
    # A "core" compose project on the same Docker daemon can belong to a
    # different stack. Tests run against the host daemon, and a host can
    # carry a second install. Only a stack that ships a core stacklet is
    # refreshed, because refresh_env("core") raises on one that has none.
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
# together. A recreate takes seconds. Past this, something else is wrong.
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
    commit = stck.started_commits().get("core")
    if not commit:
        return False
    checkout = Checkout(stck.root)
    if not checkout.is_git():
        return False
    return bool(stale_stacklets(
        {"core": commit}, {"core"},
        lambda since: checkout.changed_paths(since, "HEAD")))

