"""End-to-end: full lifecycle with Docker containers.

The critical pipeline:
  stack.toml → template vars → [env.defaults] → .env → docker compose → container env

Uses a session-scoped test stack with the test stacklet (Alpine), loaded
as an extension from the repo's one copy (`tests/fixtures/extensions/test`).
Container is reused across tests for speed (~30s total instead of ~3min).
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent.parent
FIXTURES_DIR = REPO_ROOT / "tests" / "unit" / "framework" / "fixtures"
# The test stacklet, as an extension: every temporary stack loads it from here.
EXTENSIONS_DIR = REPO_ROOT / "tests" / "fixtures" / "extensions"

# Skip entire module if Docker is not available
try:
    subprocess.run(["docker", "info"], capture_output=True, timeout=5, check=True)
    HAS_DOCKER = True
except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
    HAS_DOCKER = False

pytestmark = [
    pytest.mark.container_lifecycle,
    pytest.mark.skipif(not HAS_DOCKER, reason="Docker not available"),
]


class IsolatedStack:
    """Test stack environment that can be reused across tests."""

    def __init__(self, root: Path, data: Path):
        self.root = root
        self.data = data
        self._original_config = (root / "stack.toml").read_text()

    def _env(self):
        # No bytecode: the test stacklet's hooks run from the checkout
        # (`EXTENSIONS_DIR`), and a run leaves nothing there.
        return {**os.environ, "PYTHONPATH": str(self.root / "lib"), "PYTHONDONTWRITEBYTECODE": "1"}

    def run(self, *args, timeout=60) -> dict:
        """Run a stack command. Returns parsed result or raw output."""
        cmd = [sys.executable, "-m", "stack"] + list(args)
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, cwd=str(self.root), env=self._env())
        for output in [result.stdout, result.stderr]:
            try:
                data = json.loads(output)
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, ValueError):
                continue
        return {"ok": result.returncode == 0,
                "_raw": result.stdout, "_stderr": result.stderr,
                "_code": result.returncode}

    def run_pretty(self, *args, timeout=60) -> tuple[int, str, str]:
        """Run a stack command. Returns (exit_code, stdout, stderr)."""
        cmd = [sys.executable, "-m", "stack"] + list(args)
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, cwd=str(self.root), env=self._env())
        return result.returncode, result.stdout, result.stderr

    def run_ok(self, *args, timeout=60) -> dict:
        """Run a lifecycle command that must succeed.

        On failure, surface the command's full stdout/stderr in the
        assertion message — otherwise a broken `up`/`down`/`destroy`
        either reads as a bare `assert ok` or gets swallowed entirely and
        only shows up later as an unrelated failure.
        """
        result = self.run(*args, timeout=timeout)
        assert result.get("ok"), (
            f"`stack {' '.join(args)}` failed (exit {result.get('_code')})\n"
            f"--- stdout ---\n{result.get('_raw', '')}\n"
            f"--- stderr ---\n{result.get('_stderr', '')}"
        )
        return result

    def run_pretty_ok(self, *args, timeout=60) -> tuple[str, str]:
        """Run a command that must succeed; return (stdout, stderr).

        Surfaces both streams on failure instead of a bare `assert 1 == 0`,
        so the real traceback or error message is visible in the report.
        """
        code, stdout, stderr = self.run_pretty(*args, timeout=timeout)
        assert code == 0, (
            f"`stack {' '.join(args)}` exited {code}\n"
            f"--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}"
        )
        return stdout, stderr

    def update_config(self, old_value: str, new_value: str):
        """Update a value in stack.toml."""
        config_path = self.root / "stack.toml"
        config = config_path.read_text()
        config_path.write_text(config.replace(old_value, new_value))

    def reset_config(self):
        """Restore original stack.toml."""
        (self.root / "stack.toml").write_text(self._original_config)

    def reset_state(self):
        """Reset state for next test (keep container, reset config)."""
        self.reset_config()
        # Clear setup-done marker so next test can do fresh install
        marker = self.root / ".stack" / "test.setup-done"
        if marker.exists():
            marker.unlink()


@pytest.fixture(scope="module")
def test_stack(tmp_path_factory):
    """Module-scoped test stack. Created once, reused across all tests."""
    tmp_path = tmp_path_factory.mktemp("stack")
    stack_root = tmp_path / "stack"
    stack_root.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    # The test stacklet comes in as an extension (`extension_dirs` below).
    # An empty stacklets/ still makes this a stack root: without one the
    # CLI falls back to the checkout its code comes from.
    (stack_root / "stacklets").mkdir()

    # Symlink lib/ instead of copying (much faster)
    (stack_root / "lib").symlink_to(REPO_ROOT / "lib")

    # Write stack.toml
    (stack_root / "stack.toml").write_text(f'''
[core]
name = "teststack"
domain = ""
data_dir = "{data_dir}"
extension_dirs = ["{EXTENSIONS_DIR}", "{stack_root / "extensions"}"]
timezone = "Europe/Berlin"

[ai]
openai_url = "http://localhost:8000/v1"
openai_key = "local"
default = ""
''')

    # Write users.toml
    (stack_root / "users.toml").write_text('''
[[users]]
name = "Test Admin"
email = "admin@test.local"
password = "testpass"
role = "admin"
''')

    # Create .stack dir
    stack_dir = stack_root / ".stack"
    stack_dir.mkdir()
    (stack_dir / "secrets.toml").write_text('global__ADMIN_PASSWORD = "testpass"\n')

    # Ensure network exists
    subprocess.run(["docker", "network", "create", "stack"],
                   capture_output=True, timeout=10)

    stack = IsolatedStack(stack_root, data_dir)

    yield stack

    # Module teardown: destroy container
    stack.run("destroy", "test", "--yes")
    subprocess.run(["docker", "rm", "-f", "stack-test"],
                   capture_output=True, timeout=10)


@pytest.fixture
def isolated_stack(test_stack):
    """Per-test fixture that resets state but reuses the container."""
    yield test_stack
    test_stack.reset_state()


def docker_env(container_name: str) -> dict:
    """Read environment variables from a running container."""
    for _ in range(5):
        result = subprocess.run(
            ["docker", "exec", container_name, "env"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            break
        time.sleep(0.5)
    else:
        return {}

    env = {}
    for line in result.stdout.strip().split("\n"):
        if "=" in line:
            k, v = line.split("=", 1)
            env[k] = v
    return env


def container_running(name: str, retries=5) -> bool:
    """Check if a container is running, with retries for startup lag."""
    for _ in range(retries):
        result = subprocess.run(
            ["docker", "ps", "--filter", f"name=^{name}$",
             "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=10,
        )
        if name in result.stdout:
            return True
        time.sleep(0.5)
    return False


def wait_for_stop(name: str, timeout=10) -> bool:
    """Wait for a container to stop. Returns True if stopped."""
    for _ in range(timeout * 2):
        result = subprocess.run(
            ["docker", "ps", "--filter", f"name=^{name}$",
             "--format", "{{.Names}}"],
            capture_output=True, text=True, timeout=10,
        )
        if name not in result.stdout:
            return True
        time.sleep(0.5)
    return False


# ── Config → Container pipeline ──────────────────────────────────────────

class TestConfigToContainer:
    """Config values from stack.toml reach the running container as env vars."""

    def test_timezone_reaches_container(self, isolated_stack):
        """TZ from stack.toml appears in the container's environment."""
        isolated_stack.run_ok("up", "test")

        env = docker_env("stack-test")
        assert env.get("TZ") == "Europe/Berlin", \
            f"Expected TZ=Europe/Berlin, got: {env.get('TZ')}"

    def test_config_change_propagates_on_restart(self, isolated_stack):
        """Changing stack.toml and re-running stack up updates the container."""
        isolated_stack.run_ok("up", "test")
        env_before = docker_env("stack-test")
        assert env_before.get("TZ") == "Europe/Berlin"

        isolated_stack.update_config("Europe/Berlin", "America/New_York")
        isolated_stack.run_ok("up", "test")

        env_after = docker_env("stack-test")
        assert env_after.get("TZ") == "America/New_York", \
            f"Expected America/New_York, got: {env_after.get('TZ')}"


# ── Stop / Restart ────────────────────────────────────────────────────────

class TestStopAndRestart:

    def test_down_stops_container(self, isolated_stack):
        isolated_stack.run_ok("up", "test")
        assert container_running("stack-test")

        isolated_stack.run_ok("down", "test")
        assert wait_for_stop("stack-test"), "Container did not stop in time"

    def test_up_after_down_brings_it_back(self, isolated_stack):
        isolated_stack.run_ok("up", "test")
        isolated_stack.run_ok("down", "test")
        isolated_stack.run_ok("up", "test")
        assert container_running("stack-test")


# ── Destroy / Recreate ───────────────────────────────────────────────────

class TestDestroyAndRecreate:

    def test_destroy_removes_container_and_data(self, isolated_stack):
        isolated_stack.run_ok("up", "test")
        assert container_running("stack-test")

        isolated_stack.run_ok("destroy", "test", "--yes")
        assert wait_for_stop("stack-test"), "Container did not stop in time"
        assert not (isolated_stack.data / "test").exists()

    def test_up_after_destroy_is_first_run(self, isolated_stack):
        isolated_stack.run_ok("up", "test")
        isolated_stack.run_ok("destroy", "test", "--yes")

        isolated_stack.run_ok("up", "test")
        assert container_running("stack-test")


# ── Output quality ────────────────────────────────────────────────────────

class TestOutputBehavior:
    """Verify the CLI produces clean, readable output during lifecycle ops."""

    def test_up_shows_stacklet_name(self, isolated_stack):
        """'stack up test' output includes the stacklet name."""
        stdout, stderr = isolated_stack.run_pretty_ok("up", "test")
        combined = stdout + stderr
        assert "Test" in combined

    def test_up_shows_lifecycle_steps(self, isolated_stack):
        """Framework reports progress steps during up."""
        stdout, stderr = isolated_stack.run_pretty_ok("up", "test")
        combined = stdout + stderr
        assert "Rendering environment" in combined
        assert "Writing .env" in combined

    def test_up_shows_success_banner(self, isolated_stack):
        """Successful up shows the result banner with URL and hints."""
        stdout, stderr = isolated_stack.run_pretty_ok("up", "test")
        combined = stdout + stderr
        assert "is running" in combined
        assert "42099" in combined

    def test_up_shows_hints(self, isolated_stack):
        """Hints from stacklet.toml are rendered in the success banner."""
        stdout, stderr = isolated_stack.run_pretty_ok("up", "test")
        combined = stdout + stderr
        assert "Test service running" in combined

    def test_no_garbled_output(self, isolated_stack):
        """Output should not have overlapping/garbled lines from spinners."""
        stdout, stderr = isolated_stack.run_pretty_ok("up", "test")
        combined = stdout + stderr
        cr_lines = [line for line in combined.split("\n") if "\r" in line and line.strip()]
        assert not cr_lines, \
            f"Carriage returns in output (spinner leaked): {cr_lines[:3]}"

    def test_destroy_output_is_clean(self, isolated_stack):
        """Destroy output doesn't have garbled lines."""
        isolated_stack.run_pretty_ok("up", "test")
        stdout, stderr = isolated_stack.run_pretty_ok("destroy", "test", "--yes")
        combined = stdout + stderr
        assert "destroyed" in combined
        cr_lines = [line for line in combined.split("\n") if "\r" in line and line.strip()]
        assert not cr_lines, \
            f"Carriage returns in output (spinner leaked): {cr_lines[:3]}"


# ── Config propagation ───────────────────────────────────────────────────

class TestConfigPropagation:
    """Env vars from stack.toml, secrets, and users.toml reach the container."""

    def test_secret_in_env_reaches_container(self, isolated_stack):
        """A generated secret appears in the container's environment."""
        isolated_stack.run_ok("up", "test")
        env = docker_env("stack-test")
        assert env.get("TEST_SECRET"), \
            f"TEST_SECRET not in container env. Got: {sorted(env.keys())}"

    def test_admin_username_reaches_container(self, isolated_stack):
        """Tech admin username reaches the container via template vars."""
        isolated_stack.run_ok("up", "test")
        env = docker_env("stack-test")
        assert env.get("TEST_ADMIN") == "stackadmin", \
            f"Expected TEST_ADMIN='stackadmin', got: {env.get('TEST_ADMIN')}"

    def test_config_change_visible_on_next_env(self, isolated_stack):
        """Writing to stack.toml is picked up by the next 'stack env' command."""
        isolated_stack.run_ok("up", "test")
        isolated_stack.update_config("Europe/Berlin", "Asia/Tokyo")

        stdout, stderr = isolated_stack.run_pretty_ok("env", "test")
        assert "Asia/Tokyo" in stdout, \
            f"Expected Asia/Tokyo in env output, got: {stdout[:300]}"

    def test_config_change_reaches_container_on_restart(self, isolated_stack):
        """Changing stack.toml and re-running stack up updates the container."""
        isolated_stack.run_ok("up", "test")
        env_before = docker_env("stack-test")
        assert env_before.get("TZ") == "Europe/Berlin"

        isolated_stack.update_config("Europe/Berlin", "America/New_York")
        isolated_stack.run_ok("up", "test")

        env_after = docker_env("stack-test")
        assert env_after.get("TZ") == "America/New_York", \
            f"Expected America/New_York after restart, got: {env_after.get('TZ')}"

    def test_secret_change_reaches_container_on_restart(self, isolated_stack):
        """Changing a secret and re-running stack up updates the container."""
        import sys
        sys.path.insert(0, str(isolated_stack.root / "lib"))
        from stack.secrets import TomlSecretStore

        isolated_stack.run_ok("up", "test")
        env_before = docker_env("stack-test")
        old_secret = env_before.get("TEST_SECRET")
        assert old_secret, "TEST_SECRET should exist after first up"

        # Write a new secret value directly
        secrets = TomlSecretStore(isolated_stack.root / ".stack" / "secrets.toml")
        secrets.set("test", "TEST_SECRET", "changed-value-123")

        isolated_stack.run_ok("up", "test")

        env_after = docker_env("stack-test")
        assert env_after.get("TEST_SECRET") == "changed-value-123", \
            f"Expected 'changed-value-123' after restart, got: {env_after.get('TEST_SECRET')}"


# ── Stacklets outside the repo ───────────────────────────────────────────

@pytest.fixture(scope="module")
def guest_stacklet(test_stack):
    """A stacklet installed the way a user installs one: outside the repo.

    Copied into the instance's extensions dir rather than `stacklets/`,
    so everything below runs through the same discovery a private or
    third-party stacklet gets. Torn down like the module's own stacklet,
    plus the directory the user would have created by hand.
    """
    target = test_stack.root / "extensions" / "guest"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(FIXTURES_DIR / "guest", target)

    yield target

    test_stack.run("destroy", "guest", "--yes")
    subprocess.run(["docker", "rm", "-f", "stack-guest"],
                   capture_output=True, timeout=10)
    shutil.rmtree(target.parent, ignore_errors=True)


class TestExtensionStackletLifecycle:
    """A stacklet in the extensions dir gets the whole lifecycle.

    These assertions are deliberately about internal state rather than
    output: which tree the runtime resolved the stacklet from, where the
    derived `.env` landed, where the secret and the setup marker went,
    what reached the container, and what `destroy` takes with it. A
    stacklet outside the repo that only *looks* installed is the failure
    this class exists to catch.
    """

    def test_up_starts_a_container_from_the_extensions_dir(self, test_stack, guest_stacklet):
        test_stack.run_ok("up", "guest")

        assert container_running("stack-guest")
        assert not (test_stack.root / "stacklets" / "guest").exists(), \
            "the stacklet ran without ever being in the repo"

    def test_env_is_rendered_outside_of_the_extensions_folder(self, test_stack, guest_stacklet):
        """The rendered settings are in the instance's `.stack/env/`. Nothing is
        written to the user's folder, because the bot runner mounts it."""
        test_stack.run_ok("up", "guest")

        rendered = {}
        for line in (test_stack.root / ".stack" / "env" / "guest.env").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                rendered[key] = value.strip('"')
        assert rendered["GUEST_DATA_DIR"] == str(test_stack.data / "guest")
        assert rendered["TZ"] == "Europe/Berlin"
        assert not (guest_stacklet / ".env").exists()

    def test_first_run_state_is_keyed_by_id_not_location(self, test_stack, guest_stacklet):
        """Hooks, secrets and the setup marker all resolve by id, so an
        extension is installed in exactly the same places as a shipped
        stacklet: data under the data dir, state under .stack/."""
        test_stack.run_ok("up", "guest")

        assert (test_stack.data / "guest" / ".install-marker").read_text() == "installed"
        assert (test_stack.root / ".stack" / "guest.setup-done").exists()
        assert "guest__GUEST_SECRET" in (
            test_stack.root / ".stack" / "secrets.toml").read_text()

    def test_the_rendered_env_reaches_the_container(self, test_stack, guest_stacklet):
        """The whole pipeline, for a stacklet the release never saw:
        stack.toml and users.toml to template vars to .env to compose."""
        test_stack.run_ok("up", "guest")

        env = docker_env("stack-guest")
        assert env.get("TZ") == "Europe/Berlin"
        assert env.get("GUEST_ADMIN") == "stackadmin"
        assert env.get("GUEST_SECRET"), "generated secret should reach the container"

    def test_list_reports_where_it_came_from(self, test_stack, guest_stacklet):
        test_stack.run_ok("up", "guest")

        listing = test_stack.run("list", "--json")
        guest = next(s for s in listing["stacklets"] if s["id"] == "guest")
        assert guest["source"] == "extension"
        assert guest["stage"] == "incubating"
        assert Path(guest["path"]) == guest_stacklet
        assert guest["online"] is True
        assert listing["extension_dirs"] == [str(EXTENSIONS_DIR), str(test_stack.root / "extensions")]

    def test_every_up_repeats_the_stage_warning(self, test_stack, guest_stacklet):
        """Not a first-run notice. Whoever runs it, whenever, is told."""
        test_stack.run_ok("up", "guest")
        stdout, stderr = test_stack.run_pretty_ok("up", "guest")

        combined = stdout + stderr
        assert "incubating" in combined
        assert "Not for production" in combined

    def test_the_repo_wins_a_name_clash(self, test_stack, guest_stacklet):
        """An extension cannot shadow a stacklet the instance ships, and
        the proof is the path the runtime resolved, not the name.

        The one place the test stacklet is copied into `stacklets/`: the
        clash needs a shipped stacklet with the extension's id."""
        shipped = test_stack.root / "stacklets" / "test"
        shutil.copytree(EXTENSIONS_DIR / "test", shipped)
        try:
            listing = test_stack.run("list", "--json")
            entries = [s for s in listing["stacklets"] if s["id"] == "test"]

            assert len(entries) == 1
            assert entries[0]["source"] == "repo"
            assert Path(entries[0]["path"]) == shipped
        finally:
            shutil.rmtree(shipped)

    def test_down_keeps_everything_but_the_container(self, test_stack, guest_stacklet):
        test_stack.run_ok("up", "guest")
        test_stack.run_ok("down", "guest")

        assert wait_for_stop("stack-guest"), "Container did not stop in time"
        assert (test_stack.data / "guest").exists()
        assert (test_stack.root / ".stack" / "guest.setup-done").exists()

    def test_destroy_removes_the_state_and_leaves_the_stacklet(self, test_stack, guest_stacklet):
        """The source is the user's, not ours. Destroy clears what the
        runtime created and leaves the stacklet where they put it, so it
        goes back to available rather than disappearing."""
        test_stack.run_ok("up", "guest")
        test_stack.run_ok("destroy", "guest", "--yes")

        assert wait_for_stop("stack-guest"), "Container did not stop in time"
        assert not (test_stack.data / "guest").exists()
        assert not (test_stack.root / ".stack" / "guest.setup-done").exists()
        assert "guest__GUEST_SECRET" not in (
            test_stack.root / ".stack" / "secrets.toml").read_text()

        assert (guest_stacklet / "stacklet.toml").exists()
        listing = test_stack.run("list", "--json")
        guest = next(s for s in listing["stacklets"] if s["id"] == "guest")
        assert guest["enabled"] is False
