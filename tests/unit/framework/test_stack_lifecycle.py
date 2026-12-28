"""Stack lifecycle: up, down, destroy.

These tests verify the lifecycle orchestration — the order in which
hooks fire, secrets generate, env renders, and markers get written.
No Docker — we test the framework logic, not container management.

The Stack class coordinates:
  up:      check deps → render env → on_install (first) → write .env → on_start
  down:    on_stop
  destroy: on_stop → on_destroy → clear secrets → delete marker → delete data

First-run setup is two-phase: up() runs on_install but does NOT promote the
setup-done marker. The CLI calls run_on_install_success() after the health
check passes, and that promotes the marker so later ups skip the first-run
chain. Tests that need a "fully installed" stacklet must do the same.
"""

import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent / "lib"))


@pytest.fixture(autouse=True)
def isolated_env():
    """Override conftest — lifecycle tests manage their own state."""
    yield


def _make_stack(tmp_path, stacklets=None, config_extra=""):
    """Create a Stack with optional stacklets and config.

    Each stacklet in the dict is {id: {hooks: {name: content}, ...}}.
    """
    from stack import Stack

    # Write config
    (tmp_path / "stack.toml").write_text(f"""
[core]
domain = ""
data_dir = "{tmp_path / 'data'}"
timezone = "Europe/Berlin"
{config_extra}
""")

    # Create .stack
    stack_dir = tmp_path / ".stack"
    stack_dir.mkdir(exist_ok=True)
    (stack_dir / "secrets.toml").write_text('global__ADMIN_PASSWORD = "test"\n')

    # Create stacklets
    for sid, spec in (stacklets or {}).items():
        sdir = tmp_path / "stacklets" / sid
        hooks_dir = sdir / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)

        manifest = spec.get("manifest", "")
        if not manifest:
            manifest = f"""
id = "{sid}"
name = "{sid.title()}"
version = "0.1.0"
category = "test"
"""
            if spec.get("requires"):
                requires = ", ".join(f'"{r}"' for r in spec["requires"])
                manifest += f"requires = [{requires}]\n"

            if spec.get("generate"):
                keys = ", ".join(f'"{k}"' for k in spec["generate"])
                manifest += f"\n[env]\ngenerate = [{keys}]\n"

            if spec.get("env_defaults"):
                manifest += "\n[env.defaults]\n"
                for k, v in spec["env_defaults"].items():
                    manifest += f'{k} = "{v}"\n'

        (sdir / "stacklet.toml").write_text(manifest)

        for hook_name, hook_content in spec.get("hooks", {}).items():
            (hooks_dir / hook_name).write_text(hook_content)
            if hook_name.endswith(".sh"):
                (hooks_dir / hook_name).chmod(0o755)

    return Stack(root=tmp_path, data=tmp_path / "data")


# ── Stack.up ──────────────────────────────────────────────────────────────

class TestStackUp:
    """stack.up() brings a stacklet from available to running."""

    def test_renders_env(self, tmp_path):
        """up() returns rendered env vars."""
        s = _make_stack(tmp_path, {"myapp": {
            "env_defaults": {"TZ": "{timezone}", "DATA": "{data_dir}/myapp"},
        }})
        result = s.up("myapp")
        assert result["ok"]
        assert result["env"]["TZ"] == "Europe/Berlin"

    def test_the_browser_address_is_localhost_in_port_mode(self, tmp_path):
        """A browser runs Element only over HTTPS or on localhost; the LAN
        address in port mode is plain HTTP, so the browser gets localhost."""
        manifest = ('id = "web"\nname = "Web"\nversion = "0.1.0"\ncategory = "test"\n'
                    'port = 42030\n\n[env.defaults]\nOPEN = "{browser_url}"\nLAN = "{url}"\n')
        s = _make_stack(tmp_path, {"web": {"manifest": manifest}})
        env = s.up("web")["env"]
        assert env["OPEN"] == "http://localhost:42030"
        assert env["LAN"] != env["OPEN"]

    @pytest.mark.usefixtures("docker_with_no_containers")
    def test_the_browser_address_is_the_public_one_in_domain_mode(self, tmp_path):
        manifest = ('id = "web"\nname = "Web"\nversion = "0.1.0"\ncategory = "test"\n'
                    'port = 42030\n\n[env.defaults]\nOPEN = "{browser_url}"\nLAN = "{url}"\n')
        s = _make_stack(tmp_path, {"web": {"manifest": manifest}})
        toml = tmp_path / "stack.toml"
        toml.write_text(toml.read_text().replace('domain = ""', 'domain = "home.example.family"'))
        env = s.up("web")["env"]
        assert env["OPEN"] == env["LAN"]
        assert "home.example.family" in env["OPEN"]

    def test_generates_secrets(self, tmp_path):
        """up() generates declared secrets on first run."""
        s = _make_stack(tmp_path, {"myapp": {"generate": ["DB_PASSWORD"]}})
        s.up("myapp")
        assert s.secrets.get("myapp", "DB_PASSWORD") is not None

    def test_runs_on_install_hook(self, tmp_path):
        """on_install fires on first up. We verify by checking the marker
        it writes."""
        marker = tmp_path / "installed"
        s = _make_stack(tmp_path, {"myapp": {
            "hooks": {
                "on_install.py": textwrap.dedent(f"""
                    from pathlib import Path
                    def run(ctx):
                        Path("{marker}").write_text("yes")
                """),
            },
        }})
        s.up("myapp")
        assert marker.read_text() == "yes"

    def test_on_install_runs_only_once(self, tmp_path):
        """on_install doesn't fire on subsequent ups — gated by setup-done marker."""
        counter = tmp_path / "count"
        counter.write_text("0")
        s = _make_stack(tmp_path, {"myapp": {
            "hooks": {
                "on_install.py": textwrap.dedent(f"""
                    from pathlib import Path
                    def run(ctx):
                        p = Path("{counter}")
                        p.write_text(str(int(p.read_text()) + 1))
                """),
            },
        }})
        s.up("myapp")
        s.run_on_install_success("myapp")  # promotes the marker, as the CLI does
        s.up("myapp")
        assert counter.read_text() == "1"

    def test_creates_setup_done_marker(self, tmp_path):
        """After first up + on_install_success, the setup-done marker exists."""
        s = _make_stack(tmp_path, {"myapp": {}})
        s.up("myapp")
        s.run_on_install_success("myapp")
        assert (tmp_path / ".stack" / "myapp.setup-done").exists()

    def test_first_run_flag(self, tmp_path):
        """First up returns first_run=True; once setup completes, the next is False."""
        s = _make_stack(tmp_path, {"myapp": {}})
        r1 = s.up("myapp")
        s.run_on_install_success("myapp")  # promotes the marker, as the CLI does
        r2 = s.up("myapp")
        assert r1["first_run"] is True
        assert r2["first_run"] is False

    def test_writes_env_file(self, tmp_path):
        """up() writes the rendered settings to the instance's `.stack/env/`."""
        s = _make_stack(tmp_path, {"myapp": {
            "env_defaults": {"TZ": "{timezone}"},
        }})
        s.up("myapp")
        env_file = tmp_path / ".stack" / "env" / "myapp.env"
        assert env_file.exists()
        assert "Europe/Berlin" in env_file.read_text()

    def test_unknown_stacklet_fails(self, tmp_path):
        s = _make_stack(tmp_path, {})
        result = s.up("nope")
        assert "error" in result


# ── Dependencies ──────────────────────────────────────────────────────────

class TestStackUpDependencies:
    """up() checks requires before doing any work."""

    def test_fails_when_dependency_missing(self, tmp_path):
        s = _make_stack(tmp_path, {
            "base": {},
            "app": {"requires": ["base"]},
        })
        result = s.up("app")
        assert "error" in result
        assert "base" in result["error"].lower()

    def test_passes_when_dependency_is_up(self, tmp_path):
        """If the dependency has been up'd, the requires check passes."""
        s = _make_stack(tmp_path, {
            "base": {},
            "app": {"requires": ["base"]},
        })
        s.up("base")
        s.run_on_install_success("base")  # base must be fully set up to satisfy requires
        result = s.up("app")
        assert result.get("ok"), f"Should pass: {result}"


# ── Stack.down ────────────────────────────────────────────────────────────

class TestStackDown:
    """stack.down() stops a stacklet. Data and setup state preserved."""

    def test_runs_on_stop_hook(self, tmp_path):
        marker = tmp_path / "stopped"
        s = _make_stack(tmp_path, {"myapp": {
            "hooks": {
                "on_stop.sh": f"#!/bin/bash\ntouch {marker}\n",
            },
        }})
        s.up("myapp")
        s.down("myapp")
        assert marker.exists()

    def test_preserves_setup_done_marker(self, tmp_path):
        """down doesn't remove the setup-done marker — up won't re-install."""
        s = _make_stack(tmp_path, {"myapp": {}})
        s.up("myapp")
        s.run_on_install_success("myapp")
        s.down("myapp")
        assert (tmp_path / ".stack" / "myapp.setup-done").exists()


# ── Stack.destroy ─────────────────────────────────────────────────────────

class TestStackDestroy:
    """stack.destroy() removes everything — back to available state."""

    def test_runs_on_destroy_hook(self, tmp_path):
        marker = tmp_path / "destroyed"
        s = _make_stack(tmp_path, {"myapp": {
            "hooks": {
                "on_destroy.py": textwrap.dedent(f"""
                    from pathlib import Path
                    def run(ctx):
                        Path("{marker}").write_text("gone")
                """),
            },
        }})
        s.up("myapp")
        s.destroy("myapp")
        assert marker.read_text() == "gone"

    def test_clears_stacklet_secrets(self, tmp_path):
        s = _make_stack(tmp_path, {"myapp": {"generate": ["DB_PASSWORD"]}})
        s.up("myapp")
        assert s.secrets.get("myapp", "DB_PASSWORD") is not None

        s.destroy("myapp")
        assert s.secrets.get("myapp", "DB_PASSWORD") is None

    def test_preserves_global_secrets(self, tmp_path):
        s = _make_stack(tmp_path, {"myapp": {"generate": ["DB_PASSWORD"]}})
        s.up("myapp")
        s.destroy("myapp")
        # global__ADMIN_PASSWORD was written by _make_stack
        assert s.secrets.get("myapp", "ADMIN_PASSWORD") == "test"

    def test_removes_setup_done_marker(self, tmp_path):
        s = _make_stack(tmp_path, {"myapp": {}})
        s.up("myapp")
        s.run_on_install_success("myapp")
        assert (tmp_path / ".stack" / "myapp.setup-done").exists()

        s.destroy("myapp")
        assert not (tmp_path / ".stack" / "myapp.setup-done").exists()

    def test_deletes_data_directory(self, tmp_path):
        s = _make_stack(tmp_path, {"myapp": {
            "hooks": {
                "on_install.py": textwrap.dedent(f"""
                    from pathlib import Path
                    def run(ctx):
                        d = Path("{tmp_path / 'data' / 'myapp'}")
                        d.mkdir(parents=True, exist_ok=True)
                        (d / "stuff.db").write_text("data")
                """),
            },
        }})
        s.up("myapp")
        assert (tmp_path / "data" / "myapp" / "stuff.db").exists()

        s.destroy("myapp")
        assert not (tmp_path / "data" / "myapp").exists()

    def test_removes_env_file(self, tmp_path):
        s = _make_stack(tmp_path, {"myapp": {
            "env_defaults": {"TZ": "{timezone}"},
        }})
        s.up("myapp")
        env_file = tmp_path / ".stack" / "env" / "myapp.env"
        assert env_file.exists()

        s.destroy("myapp")
        assert not env_file.exists()

    def test_up_after_destroy_is_fresh(self, tmp_path):
        """After destroy, the next up is first_run again."""
        s = _make_stack(tmp_path, {"myapp": {}})
        s.up("myapp")
        s.destroy("myapp")
        result = s.up("myapp")
        assert result["first_run"] is True


# ── A hook that stops the command on purpose ─────────────────────────────

_ASK_AND_DECLINE = textwrap.dedent("""
    from stack.hooks import Cancelled
    def run(ctx):
        raise Cancelled("Cancelled. Nothing changed.")
""")


class TestAHookCanCancel:
    """A hook that asked the admin and got a no stops `stack up` without
    it being a failure: nothing is reported as broken, and the family
    room is not told a stacklet failed to start."""

    def test_up_says_cancelled_not_error(self, tmp_path):
        s = _make_stack(tmp_path, {"myapp": {"hooks": {"on_start.py": _ASK_AND_DECLINE}}})

        result = s.up("myapp")

        assert result == {"cancelled": "Cancelled. Nothing changed."}

    def test_a_no_before_installing_installs_nothing(self, tmp_path):
        marker = tmp_path / "installed"
        s = _make_stack(tmp_path, {"myapp": {"hooks": {
            "on_configure.py": _ASK_AND_DECLINE,
            "on_install.py": textwrap.dedent(f"""
                from pathlib import Path
                def run(ctx):
                    Path("{marker}").write_text("yes")
            """),
        }}})

        assert "cancelled" in s.up("myapp")
        assert not marker.exists()

    def test_the_cli_says_it_once_and_tells_nobody(self, tmp_path, capsys, monkeypatch):
        import argparse
        from stack import cli

        s = _make_stack(tmp_path, {"myapp": {"hooks": {"on_start.py": _ASK_AND_DECLINE}}})
        told = []
        monkeypatch.setattr(cli, "_notify", lambda _stck, msg: told.append(msg))

        with pytest.raises(SystemExit) as exit_:
            cli.handle_up(s, argparse.Namespace(stacklet=["myapp"], no_voice=False))

        output = capsys.readouterr()
        text = output.out + output.err
        assert exit_.value.code == 1
        assert text.count("Cancelled. Nothing changed.") == 1
        assert "failed" not in text
        assert told == []
