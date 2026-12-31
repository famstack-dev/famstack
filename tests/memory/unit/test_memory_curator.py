"""The curator's loop: when it works, and what it survives.

The quiet period, the nightly gate and the sleep are pure decisions and are
tested as such. The rest is what the loop owes its container. A command that
hangs or cannot start ends as False and not as a crash. The module loads in
a process of its own. Nothing is written before memory's migrations ran.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

import pytest
from werkzeug import Response

from stack.forgejo import ForgejoClient
from stacklets.memory.bot import curator
from stacklets.memory.bot.curator import Debounce, nightly_due, request_push, sleep_until_tick
from stacklets.memory.cards_api import CardsAPI
from stacklets.memory.http_server import serve
from stacklets.memory.lib import CURATOR_PUSH_URL, ensure_push_webhook
from tests.memory.unit.tokens import TOKENS
from tests.springfield import REPO


def _local(hhmm: str) -> time.struct_time:
    """A struct_time for today at HH:MM local — enough for nightly_due."""
    return time.strptime(f"2026-06-11 {hhmm}", "%Y-%m-%d %H:%M")


# ── The quiet period ─────────────────────────────────────────────────────


class TestDebounce:
    def test_new_head_never_fires_immediately(self):
        d = Debounce(quiet_secs=180)
        assert d.observe("aaa", now=1000.0) is False

    def test_fires_after_quiet_window(self):
        d = Debounce(quiet_secs=180)
        assert d.observe("aaa", now=1000.0) is False
        assert d.observe("aaa", now=1100.0) is False
        assert d.observe("aaa", now=1180.0) is True

    def test_burst_restarts_the_window(self):
        # Each new commit during an ingest moves HEAD. The window restarts
        # and the AI waits for the burst to settle.
        d = Debounce(quiet_secs=180)
        assert d.observe("aaa", now=1000.0) is False
        assert d.observe("bbb", now=1170.0) is False
        assert d.observe("bbb", now=1340.0) is False
        assert d.observe("bbb", now=1350.0) is True


# ── nightly_due ──────────────────────────────────────────────────────────


class TestNightlyDue:
    def test_due_after_configured_time(self):
        assert nightly_due("03:30", "", _local("03:31")) is True

    def test_not_due_before_configured_time(self):
        assert nightly_due("03:30", "", _local("02:59")) is False

    def test_runs_once_per_day(self):
        assert nightly_due("03:30", "2026-06-11", _local("04:00")) is False
        assert nightly_due("03:30", "2026-06-10", _local("04:00")) is True

    def test_empty_or_garbage_disables(self):
        assert nightly_due("", "", _local("12:00")) is False
        assert nightly_due("never", "", _local("12:00")) is False
        assert nightly_due("3x:99y", "", _local("12:00")) is False


# ── Learning of a push ───────────────────────────────────────────────────


class TestSleepUntilTick:
    async def test_a_push_that_waits_ends_the_sleep_at_once_and_only_once(self, tmp_path):
        request_push(tmp_path)

        assert await _seconds(sleep_until_tick(5.0, tmp_path, slice_secs=0.02)) < 1.0
        assert await _seconds(sleep_until_tick(0.1, tmp_path, slice_secs=0.02)) >= 0.1

    async def test_a_push_during_the_sleep_ends_it(self, tmp_path):
        asyncio.get_running_loop().call_later(0.05, request_push, tmp_path)

        assert await _seconds(sleep_until_tick(5.0, tmp_path, slice_secs=0.02)) < 1.0

    async def test_a_push_whose_notice_never_came_is_found_by_the_poll(self, tmp_path):
        assert await _seconds(sleep_until_tick(0.2, tmp_path)) >= 0.2

    async def test_forgejos_notice_wakes_the_curator(self, tmp_path):
        server = serve(CardsAPI(vault=tmp_path), tokens=TOKENS, host="127.0.0.1", port=0,
                       on_push=lambda: request_push(tmp_path))
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_address[1]}/push",
                data=b'{"ref": "refs/heads/main"}', method="POST")
            with urllib.request.urlopen(request) as answer:
                assert answer.status == 204
        finally:
            server.shutdown()

        assert await _seconds(sleep_until_tick(30, tmp_path)) < 1.0


async def _seconds(waiting) -> float:
    """How many seconds `waiting` took."""
    start = time.monotonic()
    await waiting
    return time.monotonic() - start


def test_the_memory_repo_is_set_up_to_notify_the_curator_once(httpserver):
    hooks: list[dict] = []
    route = "/api/v1/repos/family/memory/hooks"
    httpserver.expect_request(route, method="GET").respond_with_handler(
        lambda request: Response(json.dumps(hooks), content_type="application/json"))

    def create(request):
        hooks.append(json.loads(request.data))
        return Response(json.dumps(hooks[-1]), status=201, content_type="application/json")
    httpserver.expect_request(route, method="POST").respond_with_handler(create)
    forgejo = ForgejoClient(url=httpserver.url_for(""), admin_user="admin", admin_password="duff")

    assert ensure_push_webhook(forgejo) is True
    assert ensure_push_webhook(forgejo) is False
    [hook] = hooks
    assert hook["config"]["url"] == CURATOR_PUSH_URL and hook["events"] == ["push"]


# ── A command of the night ───────────────────────────────────────────────
#
# The loop calls these with nothing wrapped around them. A command that
# hangs and one that never starts both come back as False, and a hung child
# is killed.


class TestACommandOfTheNight:
    async def test_a_wedged_command_is_killed_not_abandoned(
        self, tmp_path, monkeypatch,
    ):
        marker = tmp_path / "child-ran-to-completion"
        script = tmp_path / "hang.py"
        script.write_text(
            "import time\n"
            "time.sleep(1.0)\n"
            f"open({str(marker)!r}, 'w').close()\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(curator, "ENTRYPOINT", str(script))
        monkeypatch.setattr(curator, "COMMAND_TIMEOUT_SECS", 0.3)

        start = time.monotonic()
        assert await curator.archive_lists() is False
        # Back on the timeout, not on the child's own schedule.
        assert time.monotonic() - start < 1.0

        # Past when the child would have finished had it survived the kill.
        await asyncio.sleep(1.2)
        assert not marker.exists()

    async def test_a_child_that_cannot_start_is_false_not_a_crash(
        self, monkeypatch,
    ):
        monkeypatch.setattr(curator.sys, "executable", "/nonexistent/python")
        assert await curator.archive_lists() is False

    async def test_the_command_it_runs_records_its_model_calls_in_the_state_dir(
        self, tmp_path, monkeypatch,
    ):
        """Given a curator whose environment names no record file. When it
        runs a command, then the command is told where to record its model
        calls. That is a file in the curator's state dir. Every instance
        therefore has the record without a setting.
        """
        seen = tmp_path / "seen"
        script = tmp_path / "command.py"
        script.write_text(
            "import os, sys\n"
            f"open({str(seen)!r}, 'w').write(os.environ.get('WIKI_CALLS_LOG', ''))\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(curator, "ENTRYPOINT", str(script))
        monkeypatch.setenv("CURATOR_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.delenv("WIKI_CALLS_LOG", raising=False)

        assert await curator.compile_diary() is True

        assert Path(seen.read_text()).parent == tmp_path / "state"

    def test_the_curator_and_the_bot_runner_record_into_one_file(self, monkeypatch):
        """Given the curator's own state dir. When it and core's bot runner
        each name the file for the model calls, then they name the same
        file.

        `stack memory diary` runs in the bot runner and the nightly pass in
        the curator's child. One record holds both.
        """
        monkeypatch.delenv("CURATOR_STATE_DIR", raising=False)
        monkeypatch.delenv("WIKI_CALLS_LOG", raising=False)
        core = tomllib.loads((REPO / "stacklets/core/stacklet.toml").read_text(encoding="utf-8"))

        assert curator.calls_log() == core["env"]["defaults"]["WIKI_CALLS_LOG"]


def test_the_curator_loads_in_a_process_of_its_own():
    """The curator's container runs `python /stacklets/memory/bot/curator.py`:
    only the script's directory and what `curator.py` adds are on its path.
    This test process shares one path across every test module, which hides
    an import that resolves only because another module was loaded first,
    so the module is loaded here as the container loads it."""
    bot = REPO / "stacklets" / "memory" / "bot"
    load = ("import runpy, sys\n"
            f"sys.path[:0] = [{str(bot)!r}, {str(REPO / 'lib')!r}]\n"
            f"runpy.run_path({str(bot / 'curator.py')!r}, run_name='curator')\n")

    loaded = subprocess.run([sys.executable, "-I", "-c", load], capture_output=True, text=True,
                            timeout=60)

    assert loaded.returncode == 0, loaded.stderr.strip().splitlines()[-1:]


class TestTheCuratorWaitsForMemorysMigrations:
    """The curator starts with the memory stacklet, before `stack up` runs
    memory's migrations, and its own loop writes the memory (card ids). So
    the loop touches nothing until memory's data has had every migration
    the release ships, and with that done it starts at once. Its API
    answers all along: `stack up memory` is ready when it does, and the
    install and the migrations write through it.

    Its log is what the admin reads (`docker logs stack-memory-curator`):
    held, it says what it waits for; not held, it goes on to its clone.
    """

    def _start(self, tmp_path, monkeypatch, record: dict | None) -> str:
        from loguru import logger

        data = tmp_path / "data" / "memory"
        data.mkdir(parents=True)
        if record is not None:
            (data / ".migrations.json").write_text(json.dumps(record))
        monkeypatch.setenv("MEMORY_DATA", str(data))
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(tmp_path / "no-vault-yet"))
        monkeypatch.setattr(curator, "POLL_SECS", 0.01)
        monkeypatch.setattr(curator, "MIGRATIONS_POLL_SECS", 0.01)
        for key in ("CODE_URL", "MATRIX_ADMIN_USER", "MATRIX_ADMIN_PASSWORD"):
            monkeypatch.delenv(key, raising=False)
        lines: list[str] = []
        # The API's server, which would bind the curator's port: recorded.
        monkeypatch.setattr(curator, "_serve_cards", lambda *args: lines.append("API served\n"))
        sink = logger.add(lambda m: lines.append(str(m)), format="{message}")
        try:
            with pytest.raises(asyncio.TimeoutError):
                asyncio.run(asyncio.wait_for(curator.main(), 0.2))
        finally:
            logger.remove(sink)
        return "".join(lines)

    def test_with_a_migration_pending_it_waits_and_says_which(self, tmp_path, monkeypatch):
        said = self._start(tmp_path, monkeypatch, record=None)

        assert said.index("API served") < said.index("waiting for the migrations: memory/0001, memory/0002")
        assert "to clone the memory" not in said

    def test_with_every_migration_run_it_goes_on_at_once(self, tmp_path, monkeypatch):
        from stack.migrations import discover

        shipped = discover("memory", REPO / "stacklets" / "memory")
        record = {"applied": {m.number: {"name": m.name} for m in shipped}, "failed": {}}

        said = self._start(tmp_path, monkeypatch, record=record)

        assert "API served" in said
        assert "no Forgejo address or admin credentials here to clone the memory" in said
        assert "waiting for the migrations" not in said
