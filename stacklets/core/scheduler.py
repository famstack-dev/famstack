"""The stack's scheduler: runs stack commands when their entries say.

Runs on the host inside core's API process (`famstack-api.py`), which
launchd keeps alive. That process is the one host service that runs the
stack CLI, on request and on time. Every `TICK` seconds the scheduler
reads the entries and `stack.toml` fresh and runs what is due. It records
what happened (`stack.schedule`) and notes the check in a heartbeat that
`stack doctor` reads. Entries are edited with `stack core schedule`.

A run is the stack CLI in text mode. Each run has its own thread and the
entry's time limit. An entry never overlaps itself: still running at its
next due time, that due time is skipped. A one-off leaves the schedule when
its run ends with exit 0. After a failed run or a timeout it stays for the
next check, until its grace has passed.

What a run does is the command's business. The scheduler keeps the first
lines of its output in the run log.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import threading
import tomllib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from stack.plugins import stacklet_commands
from stack.schedule import OUTPUT_LINES, Entry, Schedule, decide, refusal
from stack.config_file import read_stack_toml
from stack.stack import Stack

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

STACK_BIN = REPO_ROOT / "stack"
# Seconds between checks: a run starts at most this late.
TICK = 30
# Run results that keep a one-off on the schedule for the next check.
RETRIED = ("failed", "timeout")


class Scheduler:
    """One instance's scheduler: what is due, and the runs in flight.

        scheduler = Scheduler(instance_dir=Path("~/famstack"), data_dir=Path("~/famstack-data"))
        scheduler.check()            # once; the service calls it every TICK seconds
    """

    def __init__(self, instance_dir: Path, data_dir: Path, *, stack_bin: Path = STACK_BIN):
        self.instance_dir, self.data_dir, self.stack_bin = instance_dir, data_dir, stack_bin
        self.schedule = Schedule(data_dir / "core" / "schedule")
        self._running: set[str] = set()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

    def check(self, now: datetime | None = None) -> None:
        tz = self._timezone()
        now = now or datetime.now(tz)
        last_due = self.schedule.last_due()
        entries = self.schedule.entries()
        finished = []
        for name, entry in entries.items():
            if self._retrying(entry):
                continue
            try:
                decision = decide(entry, last_due.get(name), now, tz)
            except ValueError as e:
                self._record(entry, now, "refused", output=str(e))
                continue
            for due in decision.missed:
                self._record(entry, due, "missed")
            if decision.last:
                last_due[name] = decision.last
            if decision.run_for:
                self._start(entry, decision.run_for)
            if decision.finished:
                finished.append(name)
        self.schedule.save_last_due(last_due)
        self._remove([entries[n] for n in finished])

    def wait(self) -> None:
        """Until the runs started so far are done (for tests and shutdown)."""
        for thread in list(self._threads):
            thread.join()

    def run_now(self, entry: Entry, due: datetime) -> dict:
        """Run an entry in this thread and return its record (`schedule run`)."""
        return self._run(entry, due)

    # ── Running ───────────────────────────────────────────────────────────

    def _start(self, entry: Entry, due: datetime) -> None:
        with self._lock:
            busy = entry.name in self._running
            gone = entry.once and not busy and self._removed(entry)
            if not busy and not gone:
                self._running.add(entry.name)
        if gone or (busy and entry.once):
            return
        if busy:
            self._record(entry, due, "skipped", output="the run before is still going")
            return
        thread = threading.Thread(target=self._attempt, args=(entry, due), daemon=True,
                                  name=f"schedule-{entry.name}")
        self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()

    def _retrying(self, entry: Entry) -> bool:
        """Whether `entry` is a one-off with a run still going. Its due time
        is not remembered, so every check would find it due again; it waits
        for the run to end instead of logging a skip on every tick."""
        with self._lock:
            running = entry.name in self._running
        return running and entry.once

    def _attempt(self, entry: Entry, due: datetime) -> None:
        """Run `entry` for the service. A one-off leaves the schedule unless
        the run failed or timed out: then the next check tries again."""
        try:
            record = self._run(entry, due)
            if entry.once and record["status"] not in RETRIED:
                self._remove([entry])
        finally:
            # Only now: a check between the run's end and the removal would send it again.
            with self._lock:
                self._running.discard(entry.name)

    def _removed(self, entry: Entry) -> bool:
        """Whether a one-off left the schedule since the check read it: its
        run before ended with exit 0 in between, so it was sent already."""
        current = self.schedule.entries().get(entry.name)
        return current is None or current.when != entry.when

    def _remove(self, done: list[Entry]) -> None:
        """Take finished one-offs off the schedule. Read again first: the CLI
        may have changed an entry meanwhile, and a changed one stays."""
        if not done:
            return
        with self._lock:
            current = self.schedule.entries()
            self.schedule.save({n: e for n, e in current.items()
                                if not any(n == d.name and e.when == d.when for d in done)})

    def _run(self, entry: Entry, due: datetime) -> dict:
        started = datetime.now(due.tzinfo)
        words = shlex.split(entry.run)
        if why := refusal(words, stacklet_commands(self._stack())):
            return self._record(entry, due, "refused", started=started, output=why)
        env = {**os.environ, "STACK_SCHEDULE_NAME": entry.name,
               "STACK_SCHEDULE_FOR": entry.person, "STACK_DIR": str(self.instance_dir)}
        try:
            done = subprocess.run([str(self.stack_bin), *words], cwd=str(self.instance_dir),
                                  env=env, capture_output=True, text=True,
                                  timeout=entry.timeout)
        except subprocess.TimeoutExpired:
            return self._record(entry, due, "timeout", started=started,
                                output=f"stopped after {entry.timeout} s")
        output = (done.stdout or done.stderr or "").strip()
        return self._record(entry, due, "ok" if done.returncode == 0 else "failed",
                            started=started, exit=done.returncode, output=output)

    def _record(self, entry: Entry, due: datetime, status: str, *, started=None, exit=None,
                output: str = "") -> dict:
        run = {"name": entry.name, "due": due.isoformat(), "status": status, "run": entry.run,
               "started": started.isoformat() if started else None,
               "ended": datetime.now(due.tzinfo).isoformat() if started else None,
               "exit": exit, "output": "\n".join(output.splitlines()[:OUTPUT_LINES])}
        with self._lock:
            self.schedule.record(**run)
        return run

    # ── The instance, read fresh ─────────────────────────────────────────

    def _config(self) -> dict:
        try:
            return tomllib.loads((self.instance_dir / "stack.toml").read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return {}

    def _timezone(self) -> ZoneInfo:
        try:
            return ZoneInfo(self._config().get("core", {}).get("timezone") or "UTC")
        except (KeyError, ValueError):
            return ZoneInfo("UTC")

    def _stack(self) -> Stack:
        return Stack(REPO_ROOT, self.data_dir, instance_dir=self.instance_dir)


    @classmethod
    def for_instance(cls, instance_dir: Path) -> "Scheduler":
        """The scheduler of the instance at `instance_dir`, its data dir read
        from `stack.toml` the way the CLI reads it. A stack.toml that does not
        parse raises `StackTomlUnreadable`: the default data dir would run the
        schedule against the wrong folder."""
        core = read_stack_toml(instance_dir / "stack.toml").get("core", {})
        name = core.get("name", "stack")
        return cls(instance_dir, Path(core.get("data_dir", f"~/{name}-data")).expanduser())

    def serve(self, stop: threading.Event) -> None:
        """Check every TICK seconds until `stop` is set; one bad check never
        stops the clock."""
        print(f"scheduler: checking {self.schedule.dir} every {TICK} s", file=sys.stderr, flush=True)
        while not stop.is_set():
            try:
                self.check()
                self.schedule.beat()
            except Exception as e:
                print(f"scheduler: check failed: {e}", file=sys.stderr, flush=True)
            stop.wait(TICK)


def start(instance_dir: Path) -> threading.Event:
    """Run the instance's scheduler in a background thread; set the returned
    event to stop it."""
    stop = threading.Event()
    scheduler = Scheduler.for_instance(instance_dir)
    threading.Thread(target=scheduler.serve, args=(stop,), daemon=True, name="scheduler").start()
    return stop
