"""The commands an admin reads the stack with and sets it up with.

    errors  host  logs  config  env  init  setup  app  version

The refusals of `install`, `update` and `extensions` are here too.

Each test runs one command on a small checkout whose `kettle` and `toaster`
run (`small_checkout.py`). The output for a person and the one for `--json`
are separate tests where the code takes separate ways.

Other files hold the rest of these commands:

- `install --family`: `test_install_from_file.py`.
- `update` to a release: `test_update_offers_a_release.py` and
  `test_update_restarts.py`.
- `extensions list` and `add`: `test_extensions.py`.
- `configure`: `test_stack_configure.py`.
- What `config --json` hides: `test_config_report.py`.
- An `app install` that succeeds has no test, because it builds the app and
  writes to `/Applications`.
"""

from __future__ import annotations

import pytest

KETTLE = "stack-kettle-main"


@pytest.fixture
def kettle_container(house):
    """The kettle has a container whose log holds one error, and which uses
    512 MiB."""
    house.docker.runs_image("kettle", "main", "busybox:1", "sha256:1", "busybox@sha256:2")
    house.docker.logged(KETTLE,
                        "2026-11-02T09:00:00.000000000Z INFO: the water is cold",
                        "2026-11-02T09:01:00.000000000Z ERROR: the water boils over",
                        "2026-11-02T09:02:00.000000000Z INFO: the kettle is off")
    house.docker.uses(KETTLE, "512MiB", "1.50%")


# ── errors ───────────────────────────────────────────────────────────────

def test_errors_shows_the_error_and_where_to_read_more(house, kettle_container):
    ran = house.stack("errors")

    assert ran.code == 0, ran.err
    assert KETTLE in ran.out
    assert "the water boils over" in ran.out
    assert "the water is cold" not in ran.out
    assert "./stack logs kettle" in ran.out


def test_errors_as_json(house, kettle_container):
    ran = house.stack("errors", "--since", "30m", "--json")

    assert ran.answer == {
        "since": "30m", "scanned": 1,
        "containers": [{"stacklet": "kettle", "container": KETTLE, "count": 1,
                        "last_at": "2026-11-02T09:01:00.000000000Z",
                        "lines": [{"at": "2026-11-02T09:01:00.000000000Z",
                                   "text": "ERROR: the water boils over"}]}]}


def test_errors_without_any_says_how_much_it_read(house):
    """Resting state: no container has an error."""
    ran = house.stack("errors")

    assert ran.code == 0
    assert "24h" in ran.out and "0 containers" in ran.out


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["text", "json"])
def test_errors_refuses_what_is_no_duration(house, flags):
    """The refusal is on stderr with `--json` too, and stdout stays empty."""
    ran = house.stack("errors", "--since", "yesterday", *flags)

    assert ran.code == 1
    assert "yesterday" in ran.err
    assert ran.out == ""


# ── host ─────────────────────────────────────────────────────────────────

def test_host_as_json_adds_up_what_each_stacklet_uses(house, kettle_container):
    """Only the keys of the Mac's own numbers are read, because the numbers
    differ on every machine. The kettle's are the ones Docker gave."""
    answer = house.stack("host", "--json").answer

    assert {"disk_total_gb", "disk_free_gb", "disk_used_pct", "uptime_seconds"} <= set(answer)
    assert answer["stacklets"] == [
        {"id": "kettle", "memory_bytes": 512 * 1024 ** 2, "cpu_pct": 1.5, "containers": 1}]


def test_host_lists_the_stacklets_by_memory(house, kettle_container):
    ran = house.stack("host")

    assert ran.code == 0, ran.err
    [kettle] = [line for line in ran.out.splitlines() if "kettle" in line]
    assert "0.50 GB" in kettle and "1.5%" in kettle


# ── logs ─────────────────────────────────────────────────────────────────

def test_logs_prints_the_last_lines_of_a_stacklet(house, kettle_container):
    ran = house.stack("logs", "kettle", "--tail", "2")

    assert ran.code == 0, ran.err
    assert "the water boils over" in ran.out and "the kettle is off" in ran.out
    assert "the water is cold" not in ran.out


def test_logs_as_json_with_a_filter(house, kettle_container):
    answer = house.stack("logs", "kettle", "--grep", "ERROR", "--json").answer

    assert answer["ok"] is True and answer["count"] == 1
    assert "the water boils over" in answer["lines"][0]


@pytest.mark.parametrize("argv", [["logs", "teapot"], ["setup", "teapot"], ["configure", "teapot"]],
                         ids=" ".join)
def test_an_unknown_stacklet_is_refused_by_name(house, argv):
    ran = house.stack(*argv)

    assert ran.code == 1
    assert "teapot" in ran.err


# ── config, env ──────────────────────────────────────────────────────────

def test_config_prints_the_file_as_written(house):
    ran = house.stack("config")

    assert ran.code == 0
    assert (house.instance / "stack.toml").read_text() in ran.out


def test_config_as_json_names_both_files_and_the_people(house):
    answer = house.stack("config", "--json").answer

    assert answer["stack_toml"] == str(house.instance.resolve() / "stack.toml")
    assert answer["users_toml"] == str(house.instance.resolve() / "users.toml")
    assert answer["config"]["core"]["timezone"] == "America/Chicago"
    assert [person["id"] for person in answer["users"]] == ["homer"]


def test_config_admin_prints_only_the_password_without_a_terminal(house):
    """Nothing else is on stdout, because a script reads the password there."""
    ran = house.stack("config", "admin")

    assert (ran.code, ran.out) == (0, "donuts\n")


def test_config_admin_without_a_password_says_what_to_run(house):
    (house.instance / ".stack" / "secrets.toml").write_text("")

    ran = house.stack("config", "admin")

    assert ran.code == 1
    assert "stack install" in ran.err


def test_env_prints_the_same_values_for_a_person_and_as_json(house):
    """The toaster's env holds a generated secret. Both forms hide it, and
    with `--show` both print the same one, because it is made once."""
    hidden = house.stack("env", "toaster", "--json").answer
    answer = house.stack("env", "toaster", "--json", "--show").answer
    ran = house.stack("env", "toaster", "--show")

    assert hidden["env"]["CRUMBS"] == "(hidden)"
    assert answer["stacklet"] == "toaster"
    assert len(answer["env"]["CRUMBS"]) > 8
    assert ran.code == 0
    assert {line.strip() for line in ran.out.splitlines() if line.strip()} == \
        {f"{key}={value}" for key, value in answer["env"].items()}


def test_env_of_an_unknown_stacklet_is_an_error_with_exit_0(house):
    """Both forms name the stacklet and exit 0: stderr for a person, the
    answer on stdout for `--json`."""
    text, as_json = house.stack("env", "teapot"), house.stack("env", "teapot", "--json")

    assert (text.code, text.out) == (0, "") and "teapot" in text.err
    assert as_json.code == 0 and "teapot" in as_json.answer["error"]


# ── init, setup, app ─────────────────────────────────────────────────────

def test_init_makes_the_folders_the_stack_needs(house, tmp_path):
    """Given a data folder that does not exist yet, then `stack init` makes
    it and the checkout's folder for runtime state."""
    config = house.instance / "stack.toml"
    config.write_text(config.read_text().replace(str(house.data), str(tmp_path / "new-disk")))

    ran = house.stack("init")

    assert ran.code == 0, ran.err
    assert (tmp_path / "new-disk").is_dir()
    assert (house.root / ".stack").is_dir()


def test_init_without_docker_says_how_to_get_it(house):
    house.docker.daemon_down()

    ran = house.stack("init")

    assert ran.code == 1
    assert "brew install orbstack" in ran.out
    assert not (house.root / ".stack").exists()


def _setup_hook(house, body: str) -> None:
    hooks = house.root / "stacklets" / "kettle" / "hooks"
    hooks.mkdir()
    (hooks / "on_install_success.py").write_text(f"def run(ctx):\n    {body}\n")


def test_setup_runs_the_setup_hook_of_a_running_stacklet_again(house):
    _setup_hook(house, 'ctx.secret("DESCALED", "yes")')

    ran = house.stack("setup", "kettle")

    assert ran.code == 0, ran.err
    assert "kettle__DESCALED" in (house.instance / ".stack" / "secrets.toml").read_text()


def test_setup_whose_hook_fails_exits_1(house):
    _setup_hook(house, 'raise RuntimeError("no water")')

    ran = house.stack("setup", "kettle")

    assert ran.code == 1
    assert "kettle" in ran.err


def test_setup_of_a_stopped_stacklet_names_stack_up(house):
    house.docker.running(toaster="running", kettle="stopped")
    _setup_hook(house, 'ctx.secret("DESCALED", "yes")')

    ran = house.stack("setup", "kettle")

    assert ran.code == 1
    assert "./stack up kettle" in ran.err
    assert "DESCALED" not in (house.instance / ".stack" / "secrets.toml").read_text()


def test_app_without_a_verb_lists_the_verbs(house):
    assert "./stack app install" in house.stack("app").out
    assert list(house.stack("app", "--json").answer["commands"]) == ["install"]


def test_app_install_refuses_a_checkout_without_the_app(house):
    """Nothing is built, because the small checkout has no `apps/macos`."""
    ran = house.stack("app", "install", "--json")

    assert ran.code == 1
    assert "apps/macos" in ran.err
    assert ran.out == ""


def test_app_refuses_a_verb_it_does_not_have(house):
    ran = house.stack("app", "launch")

    assert ran.code == 1
    assert "launch" in ran.err and "install" in ran.err


# ── version ──────────────────────────────────────────────────────────────

def test_every_surface_names_the_same_version(house):
    """`stack version`, `stack --version` and `stack status --json` agree.
    The number is not pinned, because it changes with every release."""
    ran = house.stack("version")
    product, version = ran.out.split()

    assert (ran.code, product) == (0, "stack")
    assert house.stack("--version").out.split()[:2] == [product, version]
    assert house.stack("status", "--json").answer["version"] == version


# ── install, update, extensions: refused before anything happens ─────────

def test_install_with_yes_needs_a_family_file(house):
    ran = house.stack("install", "--yes")

    assert ran.code == 1
    assert "--family" in ran.err
    assert house.steps() == []


def test_update_outside_a_git_checkout_says_how_to_get_one(house):
    ran = house.stack("update", "--dry-run")

    assert ran.code == 1
    assert "git clone" in ran.err


def test_extensions_without_a_verb_lists_the_verbs(house):
    ran = house.stack("extensions")

    assert ran.code == 0
    assert "list" in ran.out and "add <id>" in ran.out
