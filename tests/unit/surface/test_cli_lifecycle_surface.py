"""`./stack down`, `destroy`, `restart` and `uninstall`, as the admin runs them.

Each test runs one command on a small checkout whose `kettle` and `toaster`
run (`small_checkout.py`). It reads what the admin and the Server room see.
It also reads what is left in Docker, in the data folder and in the secrets.

Other files hold the rest of these commands:

- `down all` and its question about DNS: `test_down_all_asks_for_dns.py`.
- What `down` remembers for a bare `up`: `test_up_restarts_what_down_stopped.py`.
- The data question of `uninstall`: `test_uninstall_keeps_data.py`.
- `destroy` of a stacklet that is not set up:
  `test_destroy_asks_before_leftover_data.py`.
- A restart with infra, and one with a failed build: `test_restart_keeps_dns.py`.
"""

from __future__ import annotations

import subprocess

import pytest


def _untouched(house) -> bool:
    """No container was started or stopped, no data is gone and the Server
    room heard nothing."""
    return (house.steps() == [] and house.room.heard == []
            and all((house.data / sid).is_dir() for sid in ("kettle", "toaster")))


# ── What names no stacklet changes nothing ───────────────────────────────

@pytest.mark.parametrize("argv", [
    ["down", "teapot"], ["down", "kettle", "teapot"],
    ["destroy", "teapot", "--yes"], ["destroy", "kettle", "teapot", "--yes"],
    ["restart", "teapot"], ["restart", "kettle", "teapot"],
], ids=" ".join)
def test_an_unknown_id_is_named_and_nothing_changes(house, argv):
    """There is no stacklet teapot. A command that names it is refused
    before anything stops. An id that exists beside it changes
    nothing about that."""
    ran = house.stack(*argv)

    assert ran.code == 1
    assert "teapot" in ran.err
    assert _untouched(house)


@pytest.mark.parametrize("command", ["down", "restart", "destroy"])
def test_all_beside_an_id_is_refused(house, command):
    """Another id beside `all` is a mistake, because `all` names every
    stacklet already. The command changes nothing."""
    ran = house.stack(command, "all", "kettle")

    assert ran.code == 1
    assert "'all'" in ran.err
    assert _untouched(house)


# ── down ─────────────────────────────────────────────────────────────────

def test_down_of_one_stops_it_and_tells_the_server_room(house):
    """When the admin stops the kettle, then only its containers stop and
    its data stays. The Server room hears which one it was."""
    ran = house.stack("down", "kettle")

    assert ran.code == 0, ran.err
    assert house.steps() == [("stop", "kettle")]
    assert (house.data / "kettle").is_dir()
    assert "kettle: stopped" in ran.out
    [told] = house.room.heard
    assert "kettle" in told


def test_down_of_several_stops_what_needs_the_others_first(house):
    """The toaster stops first, because it needs the kettle. The order on
    the command line does not matter. A comma separates ids as a space does."""
    ran = house.stack("down", "kettle,toaster")

    assert ran.code == 0, ran.err
    assert house.steps() == [("stop", "toaster"), ("stop", "kettle")]


def test_a_stop_that_fails_exits_1(house):
    """Given Docker refuses the stop, then the admin reads its reason and
    the Server room does not hear that the kettle stopped."""
    house.docker.fail("stop", "the daemon is busy")

    ran = house.stack("down", "kettle")

    assert ran.code == 1
    assert "the daemon is busy" in ran.err
    assert house.room.heard == []


# ── destroy ──────────────────────────────────────────────────────────────

def _toasters_secret(house) -> bool:
    """Whether the secrets still hold the one the toaster's env generated."""
    return "toaster__CRUMBS" in (house.instance / ".stack" / "secrets.toml").read_text()


def test_destroy_removes_what_the_stacklet_had_and_nothing_else(house):
    """The toaster is set up and has a generated secret. A destroy takes its
    containers, data, secret and setup marker.
    The kettle is as it was. The Server room hears of it."""
    house.stack("env", "toaster")
    assert _toasters_secret(house)

    ran = house.stack("destroy", "toaster", "--yes")

    assert ran.code == 0, ran.err
    assert house.steps() == [("down", "toaster")]
    assert not (house.data / "toaster").exists()
    assert not _toasters_secret(house)
    assert not (house.instance / ".stack" / "toaster.setup-done").exists()
    assert (house.data / "kettle").is_dir()
    assert (house.instance / ".stack" / "kettle.setup-done").exists()
    [told] = house.room.heard
    assert "toaster" in told


def test_destroy_of_several_takes_what_needs_the_others_first(house):
    ran = house.stack("destroy", "kettle", "toaster", "--yes")

    assert ran.code == 0, ran.err
    assert house.steps() == [("down", "toaster"), ("down", "kettle")]
    assert len(house.room.heard) == 2


def test_destroy_without_a_terminal_needs_yes(house):
    """The command names `--yes` and deletes nothing, because without a
    terminal nobody can confirm."""
    ran = house.stack("destroy", "kettle")

    assert ran.code == 1
    assert "--yes" in ran.err
    assert _untouched(house)


# ── restart ──────────────────────────────────────────────────────────────

def test_restart_of_one_stops_it_and_starts_it(house):
    ran = house.stack("restart", "kettle")

    assert ran.code == 0, ran.err
    assert house.steps() == [("stop", "kettle"), ("up", "kettle")]
    assert "kettle is running" in ran.out


def test_restart_of_several_stops_all_before_it_starts_one(house):
    """The kettle starts before the toaster that needs it, and only once
    both are down."""
    ran = house.stack("restart", "kettle", "toaster")

    assert ran.code == 0, ran.err
    assert house.steps() == [("stop", "toaster"), ("stop", "kettle"),
                             ("up", "kettle"), ("up", "toaster")]
    assert "kettle: restarted" in ran.out and "toaster: restarted" in ran.out


def _git(house, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                           "-C", str(house.root), *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def _commit(house) -> str:
    _git(house, "add", "stacklets", "stack")
    _git(house, "commit", "-qm", "a release")
    return _git(house, "rev-parse", "HEAD")


def test_a_bare_restart_takes_only_what_the_checkout_moved_past(house):
    """Both run the first release. The second release changes only the
    toaster. A bare `stack restart` then restarts only the toaster. A second one finds nothing to do."""
    _git(house, "init", "-q")
    first = _commit(house)
    house.docker.commits(kettle=first, toaster=first)
    manifest = house.root / "stacklets" / "toaster" / "stacklet.toml"
    manifest.write_text(manifest.read_text().replace("CRUMBS = ", "SLOTS = \"2\"\nCRUMBS = "))
    _commit(house)

    ran = house.stack("restart", "--yes")

    assert ran.code == 0, ran.err
    assert house.steps() == [("stop", "toaster"), ("up", "toaster")]
    assert "toaster: restarted" in ran.out

    house.docker.forget()
    assert house.stack("restart", "--yes").code == 0
    assert house.steps() == []


def test_a_bare_restart_names_what_it_cannot_tell(house):
    """Given containers without a commit stamp, then a bare restart leaves
    them running. It names them, because an admin would take silence for
    "applied"."""
    ran = house.stack("restart")

    assert ran.code == 0, ran.err
    assert "kettle, toaster" in ran.out
    assert _untouched(house)


# ── uninstall ────────────────────────────────────────────────────────────

def test_uninstall_of_one_stacklet_names_destroy(house):
    """`stack uninstall kettle` would remove the whole stack. It is refused,
    also with `--yes`, and names the command that removes one stacklet."""
    ran = house.stack("uninstall", "kettle", "--yes")

    assert ran.code == 1
    assert "stack destroy kettle" in ran.out
    assert (house.instance / "stack.toml").exists()
    assert _untouched(house)


def test_uninstall_without_a_terminal_needs_yes(house):
    ran = house.stack("uninstall")

    assert ran.code == 1
    assert "--yes" in ran.err
    assert (house.instance / "stack.toml").exists()
    assert _untouched(house)


def test_uninstall_leaves_an_excluded_stacklet_running(house):
    """When the admin uninstalls all but the kettle, then the toaster's
    containers and the config are gone. The kettle still runs and keeps its
    setup marker and its data."""
    ran = house.stack("uninstall", "--yes", "--not", "kettle")

    assert ran.code == 0, ran.err
    assert house.steps() == [("down", "toaster")]
    assert not (house.instance / "stack.toml").exists()
    assert not (house.instance / ".stack" / "toaster.setup-done").exists()
    assert (house.instance / ".stack" / "kettle.setup-done").exists()
    assert (house.data / "kettle").is_dir()
