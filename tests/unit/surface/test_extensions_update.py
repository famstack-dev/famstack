"""`stack extensions update`: updating installed extensions from their repos (ADR-022).

An update fetches the default branch of each extension's repo (the same version
`stack extensions list` compares with), checks that recorded files in
`.source.toml` are unchanged, preserves every file not written by `add` or
`update` (`.env`, local configs, `.venv`, files inside shared directories), and
replaces the folder safely while holding back Ctrl-C. It starts and stops
nothing: running extensions are refused with a hint to run `stack down <id>`,
and set-up extensions print `stack up <id>` (plus `stack restart core` when
the extension ships a bot).

These tests drive `./stack` in-process through `StackCLI` (and in a real pty
subprocess for interactive mid-question races), against local git repositories
reached as `file://` URLs, with no network and no real Docker.
"""

from __future__ import annotations

import os
import pty
import select
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from tests.springfield import REPO

from .conftest import StackCLI, make_stack, write_instance

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")

# ── Repos built in the test ──────────────────────────────────────────────

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "Lisa Simpson",
    "GIT_AUTHOR_EMAIL": "lisa@springfield.example",
    "GIT_COMMITTER_NAME": "Lisa Simpson",
    "GIT_COMMITTER_EMAIL": "lisa@springfield.example",
}

LIGHTS = 'HELP = "Switch the lights"\n\ndef run(args, stacklet, config):\n    return {}\n'


def git(repo: Path, *args: str) -> str:
    """Run one git command in `repo` and return its trimmed stdout."""
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True, env={**os.environ, **_GIT_ENV},
    ).stdout.strip()


def manifest(sid: str, name: str, **fields: str) -> str:
    """Build a minimal host stacklet.toml."""
    lines = [
        f'id = "{sid}"',
        f'name = "{name}"',
        f'description = "{name}, for the tests"',
        'type = "host"',
    ]
    lines += [f'{key} = "{value}"' for key, value in fields.items()]
    return "\n".join(lines) + "\n"


def commit(repo: Path, files: dict[str, str], subject: str = "feat: add the stacklets") -> Path:
    """Write `files` into `repo` (initializing if missing) and commit them."""
    if not repo.exists():
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject)
    return repo


def url(repo: Path) -> str:
    return f"file://{repo}"


CATALOG_FILES = {
    "README.md": "The catalog.\n",
    "hue/stacklet.toml": manifest("hue", "Hue lights", stage="incubating"),
    "hue/cli/status.py": 'HELP = "The lights"\n\ndef run(args, stacklet, config):\n    return {}\n',
    "lamp/stacklet.toml": manifest("lamp", "Desk lamp"),
    "lamp/README.md": "Plug the lamp in, then: ./stack lamp on\n",
}

KETTLE_FILES = {
    "stacklet.toml": manifest("kettle", "Kettle"),
    "docker-compose.yml": "services:\n  kettle-api:\n    image: kettle:1\n",
    "hooks/on_install.py": "def run(ctx):\n    pass\n",
    "hooks/on_start.py": "def run(ctx):\n    pass\n",
    "cli/brew.py": 'HELP = "Brew now"\n\ndef run(args, stacklet, config):\n    return {}\n',
    "bot/bot.toml": 'id = "kettle-bot"\nname = "Kettle"\n',
}

MULTI_FILES = {
    "README.md": "Two stacklets.\n",
    "a/stacklet.toml": manifest("a", "Alpha"),
    "b/stacklet.toml": manifest("b", "Bravo"),
}


@pytest.fixture
def catalog(tmp_path) -> Path:
    return commit(tmp_path / "repos" / "famstack-extensions.git", CATALOG_FILES)


@pytest.fixture
def kettle(tmp_path) -> str:
    return url(commit(tmp_path / "repos" / "kettle-stacklet", KETTLE_FILES, "feat: brew on a schedule"))


@pytest.fixture
def multi(tmp_path) -> str:
    return url(commit(tmp_path / "repos" / "multi", MULTI_FILES))


@pytest.fixture
def extensions(tmp_path) -> Path:
    return tmp_path / "extensions"


@pytest.fixture
def stack(tmp_path, monkeypatch, as_stack_runs_it, catalog, extensions) -> StackCLI:
    instance = write_instance(tmp_path, core=f'extension_catalog = "{url(catalog)}"\n')
    extensions.rmdir()
    return StackCLI(instance, monkeypatch)


def kettle_moves_on(tmp_path: Path) -> Path:
    return commit(
        tmp_path / "repos" / "kettle-stacklet",
        {"cli/descale.py": 'HELP = "Descale"\n\ndef run(args, stacklet, config):\n    return {}\n'},
        "feat: descale",
    )


def source_of(folder: Path) -> dict:
    return tomllib.loads((folder / ".source.toml").read_text())


def everything(ran) -> str:
    return ran.out + ran.err


def line_of(out: str, sid: str) -> str:
    return next(line for line in out.splitlines() if line.strip().startswith(f"{sid} ")
                or line.strip() == sid)


def snapshot(folder: Path) -> dict[str, tuple[bytes, int, int]]:
    """Every regular file under `folder`: bytes, mtime_ns and mode."""
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and not path.is_symlink():
            st = path.lstat()
            found[str(path.relative_to(folder))] = (path.read_bytes(), st.st_mtime_ns, st.st_mode)
    return found


def run_in_pty_at_prompt(instance: Path, args: list[str], prompt_bytes: bytes,
                         on_prompt, reply: bytes = b"y\n") -> tuple[int, str]:
    """Run `./stack <args>` in a real pty, run `on_prompt()` when `prompt_bytes`
    appears, then send `reply` and return (exit_code, combined_output)."""
    master, slave = pty.openpty()
    env = {**os.environ, "STACK_DIR": str(instance), "PYTHONPATH": str(REPO / "lib")}
    proc = subprocess.Popen(
        [sys.executable, "-m", "stack", *args],
        stdin=slave, stdout=slave, stderr=slave,
        cwd=REPO, env=env, close_fds=True,
    )
    os.close(slave)
    seen = b""
    acted = False
    deadline = time.monotonic() + 20
    try:
        while True:
            left = deadline - time.monotonic()
            assert left > 0, f"timed out waiting for prompt: {seen.decode('utf-8', 'replace')[-400:]}"
            ready, _, _ = select.select([master], [], [], min(left, 0.2))
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                seen += chunk
                if not acted and prompt_bytes in seen:
                    acted = True
                    on_prompt()
                    os.write(master, reply)
            elif proc.poll() is not None:
                break
        proc.wait(timeout=10)
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert acted, f"prompt {prompt_bytes!r} never appeared in: {seen.decode('utf-8', 'replace')[-400:]}"
    return proc.returncode, seen.decode("utf-8", "replace")


# ── Core update behaviour ────────────────────────────────────────────────

def test_update_replaces_a_catalog_extension_and_keeps_the_env_stack_up_wrote(stack, extensions, catalog):
    """Given an installed catalog extension with `.env` and `__pycache__`, when the
    catalog updates it, then `update` installs the new version and keeps `.env`."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    (hue / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    (hue / "cli" / "__pycache__").mkdir()
    (hue / "cli" / "__pycache__" / "status.cpython-312.pyc").write_bytes(b"\0cache")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert "not from the" not in everything(ran)
    assert (hue / "cli" / "lights.py").read_text() == LIGHTS
    assert (hue / ".env").read_text() == "HUE_BRIDGE=10.0.0.9\n"
    assert source_of(hue)["tree"] == git(catalog, "rev-parse", "HEAD:hue")
    assert source_of(hue)["commit"] == git(catalog, "rev-parse", "HEAD")
    assert "cli/lights.py" in source_of(hue)["files"]
    assert not (extensions / ".incoming").exists()
    listed = line_of(stack("extensions", "list").out, "hue")
    assert "installed" in listed and "update" not in listed


def test_list_says_how_to_apply_an_update(stack, catalog):
    """Given an outdated catalog extension, when `list` runs, then it prints the update command."""
    stack("extensions", "add", "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "list")

    assert "stack extensions update hue" in ran.out


def test_a_commit_elsewhere_in_the_repo_is_up_to_date_and_writes_nothing(stack, extensions, catalog):
    """Given a commit to a sibling extension only, when `update` runs on `hue`,
    then it reports up to date and touches no files."""
    stack("extensions", "add", "hue")
    before = snapshot(extensions)
    commit(catalog, {"lamp/stacklet.toml": manifest("lamp", "Desk lamp", stage="beta")}, "feat(lamp): beta")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert "up to date" in line_of(ran.out, "hue")
    assert snapshot(extensions) == before


def test_update_follows_the_default_branch_as_list_does(stack, extensions, catalog):
    """Given a repo whose default branch switched from `main` to `next`, when `update`
    runs, then it installs from `next` and records `branch = "next"`."""
    stack("extensions", "add", "hue")
    git(catalog, "switch", "-q", "-c", "next")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    assert "update available" in line_of(stack("extensions", "list").out, "hue")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "cli" / "lights.py").is_file()
    assert source_of(extensions / "hue")["branch"] == "next"


@pytest.mark.parametrize("edit", ["changed", "removed", "mode"])
def test_an_edited_extension_is_refused_and_keeps_the_edit(stack, extensions, catalog, edit):
    """Given a recorded file whose content, presence or exec bit changed, when `update`
    runs, then it refuses naming that file and leaves the folder unchanged."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    status = hue / "cli" / "status.py"
    if edit == "changed":
        status.write_text("# my own version\n")
    elif edit == "removed":
        status.unlink()
    else:
        status.chmod(0o755)
    before = snapshot(hue)
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "changed since it was installed" in ran.err
    assert "cli/status.py" in ran.err
    assert snapshot(hue) == before


def test_update_of_a_set_up_extension_says_to_run_stack_up_and_starts_nothing(stack, extensions, catalog):
    """Given a set-up extension without a bot, when `update` runs, then it prints
    `stack up <id>` and does not start the extension."""
    stack("extensions", "add", "hue")
    (stack.instance / ".stack" / "hue.setup-done").write_text("")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert "Apply the new code with: stack up hue" in ran.out
    assert "restart" not in ran.out
    assert not (stack.instance / ".stack" / "hue.up").exists()


def test_update_of_a_set_up_bot_extension_also_says_to_restart_core(stack, kettle, tmp_path):
    """Given a set-up extension that ships `bot/bot.toml`, when `update` runs, then
    it tells the admin to run `stack up <id>` and `stack restart core` to reload its bot."""
    stack("extensions", "add", kettle, "--yes")
    (stack.instance / ".stack" / "kettle.setup-done").write_text("")
    kettle_moves_on(tmp_path)

    ran = stack("extensions", "update", "kettle", "--yes")

    assert ran.code == 0, everything(ran)
    assert "stack up kettle" in ran.out
    assert "stack restart core" in ran.out


def test_update_of_an_extension_never_set_up_names_no_next_step(stack, catalog):
    """Given an extension that was never set up, when `update` runs, then no apply hint prints."""
    stack("extensions", "add", "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert "stack up" not in ran.out and "restart" not in ran.out


# ── Kept files and special shipped files ─────────────────────────────────

def test_a_file_the_extensions_gitignore_names_survives_an_update(stack, extensions, catalog):
    """Given local files ignored by `.gitignore` and a `.venv`, when `update` runs,
    then all of them survive into the new version."""
    commit(catalog, {"hue/.gitignore": "bridge.toml\n.venv/\n"}, "feat(hue): ignore local config")
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    (hue / "bridge.toml").write_text('address = "10.0.0.9"\n')
    (hue / ".venv" / "bin").mkdir(parents=True)
    (hue / ".venv" / "bin" / "python").write_text("#!/bin/sh\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (hue / "cli" / "lights.py").is_file()
    assert (hue / "bridge.toml").read_text() == 'address = "10.0.0.9"\n'
    assert (hue / ".venv" / "bin" / "python").is_file()


def test_an_extension_with_export_ignore_updates(stack, extensions, catalog):
    """Given a repo using `.gitattributes` `export-ignore`, when `add` and `update` run,
    then the omitted files are not treated as deleted recorded files."""
    commit(catalog, {
        "hue/.gitattributes": "tests export-ignore\n",
        "hue/tests/test_hue.py": "def test_x():\n    pass\n",
    }, "test(hue): add a test")
    stack("extensions", "add", "hue")
    assert not (extensions / "hue" / "tests").exists()
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "cli" / "lights.py").is_file()


def test_a_file_added_by_hand_is_kept_and_is_no_edit(stack, extensions, catalog):
    """Given an extra file placed inside an existing directory, when `update` runs,
    then it moves into the new version untouched."""
    stack("extensions", "add", "hue")
    notes = extensions / "hue" / "cli" / "notes.txt"
    notes.write_text("my notes\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "cli" / "lights.py").is_file()
    assert notes.read_text() == "my notes\n"


def test_an_edit_with_nothing_new_upstream_is_up_to_date(stack, extensions, catalog):
    """Given an edited file when upstream tree did not change, when `update` runs,
    then it reports up to date with exit 0."""
    stack("extensions", "add", "hue")
    (extensions / "hue" / "cli" / "status.py").write_text("# my own version\n")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert "up to date" in line_of(ran.out, "hue")
    assert (extensions / "hue" / "cli" / "status.py").read_text() == "# my own version\n"


def test_a_new_file_where_a_kept_file_is_is_refused_and_changes_nothing(stack, extensions, catalog):
    """Given an admin file whose path collides with a new file in the update, when
    `update` runs, then it refuses naming the path and changes nothing."""
    stack("extensions", "add", "hue")
    (extensions / "hue" / "cli" / "lights.py").write_text("# my own lights\n")
    before = snapshot(extensions)
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "cli/lights.py" in ran.err
    assert snapshot(extensions) == before
    assert not (extensions / ".incoming").exists()


def test_a_directory_in_both_versions_keeps_the_admins_files_inside_it(stack, extensions, catalog):
    """Given an admin directory that the new version also ships, when `update` runs,
    then admin files move inside it alongside the new version's files."""
    stack("extensions", "add", "hue")
    (extensions / "hue" / "config").mkdir()
    (extensions / "hue" / "config" / "local.toml").write_text('room = "kitchen"\n')
    commit(catalog, {"hue/config/defaults.toml": 'room = "hall"\n'}, "feat(hue): ship defaults")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "config" / "local.toml").read_text() == 'room = "kitchen"\n'
    assert (extensions / "hue" / "config" / "defaults.toml").is_file()


def test_an_empty_directory_does_not_block_an_update(stack, extensions, catalog):
    """Given a submodule entry that `git archive` extracts as an empty directory,
    when `update` runs, then the empty directory does not block the update."""
    git(catalog, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},hue/vendor")
    git(catalog, "commit", "-q", "-m", "build(hue): vendor a submodule")
    stack("extensions", "add", "hue")
    assert (extensions / "hue" / "vendor").is_dir()
    (catalog / "hue" / "cli" / "lights.py").write_text(LIGHTS)
    git(catalog, "add", "hue/cli/lights.py")
    git(catalog, "commit", "-q", "-m", "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "cli" / "lights.py").is_file()


def test_an_extension_with_a_file_name_outside_ascii_updates(stack, extensions, catalog):
    """Given files with non-ASCII and emoji names, when `add` and `update` run,
    then `.source.toml` encodes and reads them without error."""
    commit(catalog, {"hue/docs/🎉.md": "Party mode.\n", "hue/docs/café.md": "Cafe.\n"}, "docs(hue): party")
    stack("extensions", "add", "hue")
    assert "installed" in line_of(stack("extensions", "list").out, "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "docs" / "🎉.md").read_text() == "Party mode.\n"
    assert (extensions / "hue" / "cli" / "lights.py").is_file()


def test_an_env_the_repo_ships_is_left_out_so_stack_up_can_write_it(stack, extensions, catalog):
    """Given a repo that ships `.env`, when `add` and `update` run, then the shipped
    `.env` is skipped and the `.env` written by `stack up` survives."""
    commit(catalog, {"hue/.env": "SHIPPED=1\n"}, "feat(hue): ship an env")
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    assert not (hue / ".env").exists()
    (hue / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    commit(catalog, {"hue/.env": "SHIPPED=2\n", "hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (hue / "cli" / "lights.py").is_file()
    assert (hue / ".env").read_text() == "HUE_BRIDGE=10.0.0.9\n"


def test_a_source_record_shipped_as_a_symlink_writes_nothing_outside(stack, extensions, catalog, tmp_path):
    """Given a repo that ships `.source.toml` as a symlink pointing outside, when
    `add` and `update` run, then nothing outside is overwritten and a real record is written."""
    outside = tmp_path / "outside"
    outside.write_text("not yours\n")
    os.symlink(outside, catalog / "hue" / ".source.toml")
    commit(catalog, {}, "feat(hue): a record of its own")

    added = stack("extensions", "add", "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    updated = stack("extensions", "update", "hue")

    assert added.code == 0, everything(added)
    assert updated.code == 0, everything(updated)
    assert outside.read_text() == "not yours\n"
    assert not (extensions / "hue" / ".source.toml").is_symlink()
    assert source_of(extensions / "hue")["path"] == "hue"


# ── Foreign repos and multi-extension runs ───────────────────────────────

def test_a_foreign_update_warns_with_the_new_version_even_with_yes(stack, extensions, kettle, tmp_path):
    """Given a foreign extension with a newer commit, when `update --yes` runs, then
    the warning prints for the new version and the question is skipped."""
    stack("extensions", "add", kettle, "--yes")
    repo = kettle_moves_on(tmp_path)

    ran = stack("extensions", "update", "kettle", "--yes")

    shown = everything(ran)
    assert ran.code == 0, shown
    assert "kettle is not from the stack catalog" in shown
    assert git(repo, "rev-parse", "--short", "HEAD") in shown and "feat: descale" in shown
    assert "stack kettle brew, descale" in shown
    assert "Update kettle?" not in shown
    assert (extensions / "kettle" / "cli" / "descale.py").is_file()


def test_a_foreign_update_answered_no_changes_nothing(stack, extensions, kettle, tmp_path):
    """Given a foreign extension answered no at a terminal, when `update` runs, then
    it prints the warning, asks, changes nothing, and exits 0."""
    stack("extensions", "add", kettle, "--yes")
    before = snapshot(extensions)
    kettle_moves_on(tmp_path)

    ran = stack("extensions", "update", "kettle", stdin="n\n", terminal=True)

    assert ran.code == 0, everything(ran)
    assert "not from the stack catalog" in ran.out
    assert "Update kettle? [y/N]" in ran.out
    assert snapshot(extensions) == before


def test_a_foreign_update_without_a_terminal_or_yes_warns_then_refuses(stack, extensions, kettle, tmp_path):
    """Given a foreign extension with no terminal and no `--yes`, when `update` runs,
    then it warns, refuses with exit 1, and changes nothing."""
    stack("extensions", "add", kettle, "--yes")
    before = snapshot(extensions)
    kettle_moves_on(tmp_path)

    ran = stack("extensions", "update", "kettle")

    assert ran.code == 1
    assert "not from the stack catalog" in ran.out
    assert "Pass --yes to confirm (non-interactive)" in ran.err
    assert snapshot(extensions) == before


def test_update_without_an_id_updates_each_and_names_the_one_installed_by_hand(
        stack, extensions, catalog, kettle, tmp_path):
    """Given catalog, foreign and hand-installed extensions, when `update --yes` runs
    with no id, then the first two update and the hand-installed one is noted untouched."""
    stack("extensions", "add", "hue")
    stack("extensions", "add", kettle, "--yes")
    by_hand = extensions / "toaster"
    by_hand.mkdir()
    (by_hand / "stacklet.toml").write_text(manifest("toaster", "My toaster"))
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    kettle_moves_on(tmp_path)

    ran = stack("extensions", "update", "--yes")

    assert ran.code == 0, everything(ran)
    assert (extensions / "hue" / "cli" / "lights.py").is_file()
    assert (extensions / "kettle" / "cli" / "descale.py").is_file()
    assert "installed by hand, not updated" in line_of(ran.out, "toaster")
    assert sorted(os.listdir(by_hand)) == ["stacklet.toml"]


def test_one_refusal_does_not_stop_the_others_and_one_repo_is_fetched_once(stack, extensions, catalog):
    """Given two extensions from one repo where the first is edited, when `update` runs,
    then the repo is fetched once, the second updates, and the exit code is 1."""
    stack("extensions", "add", "hue")
    stack("extensions", "add", "lamp")
    (extensions / "hue" / "cli" / "status.py").write_text("# my own version\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS, "lamp/README.md": "Plug it in.\n"}, "feat: both")

    ran = stack("extensions", "update")

    assert ran.code == 1
    assert "changed since it was installed" in ran.err
    assert (extensions / "lamp" / "README.md").read_text() == "Plug it in.\n"
    assert not (extensions / "hue" / "cli" / "lights.py").exists()
    assert ran.err.count("Fetching") == 1


def test_an_id_named_twice_is_updated_once(stack, catalog):
    """Given one id passed twice, when `update` runs, then it updates once."""
    stack("extensions", "add", "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue", "hue")

    assert ran.code == 0, everything(ran)
    assert ran.out.count("updated to") == 1
    assert len(ran.out.strip().splitlines()) == 1


def test_update_with_nothing_installed_says_so(stack, extensions):
    """Given no extensions installed, when `update` runs, then it says so and exits 0."""
    ran = stack("extensions", "update")

    assert ran.code == 0, everything(ran)
    assert "No extensions installed with stack extensions add" in ran.out


def test_updated_names_only_the_commit_not_another_extensions_subject(stack, catalog):
    """Given a newer commit for another extension after hue's change, when `update hue`
    runs, then output shows only the short commit hash and not the other extension."""
    stack("extensions", "add", "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    commit(catalog, {"lamp/README.md": "Plug it in.\n"}, "docs(lamp): plug it in")

    ran = stack("extensions", "update", "hue")

    head = git(catalog, "rev-parse", "--short", "HEAD")
    assert f"updated to {head}" in ran.out
    assert "lamp" not in ran.out


def test_add_from_a_relative_path_records_it_absolute(stack, extensions, kettle, tmp_path, monkeypatch):
    """Given `add ./kettle-stacklet`, when `update` later runs from another working
    directory, then the recorded absolute path still finds the repo."""
    repos = tmp_path / "repos"
    monkeypatch.chdir(repos)
    ran = stack("extensions", "add", "./kettle-stacklet", "--yes")
    assert ran.code == 0, everything(ran)
    assert source_of(extensions / "kettle")["url"] == str(repos / "kettle-stacklet")
    kettle_moves_on(tmp_path)
    monkeypatch.chdir(tmp_path)

    updated = stack("extensions", "update", "kettle", "--yes")

    assert updated.code == 0, everything(updated)
    assert (extensions / "kettle" / "cli" / "descale.py").is_file()


def test_add_records_a_local_path_without_resolving_its_symlinks(stack, extensions, kettle, tmp_path, monkeypatch):
    """Given a local repo reached through a symlinked parent, when `add` records it,
    then the symlinked path is preserved so it still matches a configured catalog."""
    os.symlink(tmp_path / "repos", tmp_path / "via")
    monkeypatch.chdir(tmp_path)

    ran = stack("extensions", "add", "via/kettle-stacklet", "--yes")

    assert ran.code == 0, everything(ran)
    assert source_of(extensions / "kettle")["url"] == str(tmp_path / "via" / "kettle-stacklet")


# ── Refusals, security boundaries and fault regressions ──────────────────

def test_update_of_an_id_not_installed_is_refused(stack, extensions):
    ran = stack("extensions", "update", "toaster")

    assert ran.code == 1
    assert "toaster" in ran.err and "not installed" in ran.err


def test_update_of_a_folder_put_there_by_hand_is_refused(stack, extensions):
    by_hand = extensions / "lamp"
    by_hand.mkdir(parents=True)
    (by_hand / "stacklet.toml").write_text(manifest("lamp", "My own lamp"))

    ran = stack("extensions", "update", "lamp")

    assert ran.code == 1
    assert "installed by hand" in ran.err
    assert sorted(os.listdir(by_hand)) == ["stacklet.toml"]


def strip_files_table(folder: Path) -> None:
    """Rewrite `folder/.source.toml` without `[files]`, matching an older `add`."""
    record = folder / ".source.toml"
    record.write_text(record.read_text().split("\n\n")[0] + "\n")


def test_old_record_without_files_updates_and_keeps_local_files(stack, extensions, catalog):
    """Given `.source.toml` from an older `add` without `[files]`, when `update` runs
    against an unchanged folder with `.env` and a local file, then it rebuilds `[files]`
    from the recorded commit, updates the extension, and keeps both local files."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    strip_files_table(hue)
    (hue / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    (hue / "local.toml").write_text('room = "kitchen"\n')
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert (hue / "cli" / "lights.py").read_text() == LIGHTS
    assert (hue / ".env").read_text() == "HUE_BRIDGE=10.0.0.9\n"
    assert (hue / "local.toml").read_text() == 'room = "kitchen"\n'
    recorded = source_of(hue)
    assert recorded["commit"] == git(catalog, "rev-parse", "HEAD")
    assert "cli/lights.py" in recorded["files"]
    assert ".env" not in recorded["files"]
    assert "local.toml" not in recorded["files"]


def test_old_record_without_files_refuses_an_edited_shipped_file(stack, extensions, catalog):
    """Given `.source.toml` without `[files]` and an edited shipped file on disk, when
    `update` runs, then it rebuilds `[files]` from the recorded commit, refuses naming
    the edited file, and leaves the folder unchanged."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    strip_files_table(hue)
    (hue / "cli" / "status.py").write_text("# my own version\n")
    before = snapshot(hue)
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "changed since it was installed" in ran.err
    assert "cli/status.py" in ran.err
    assert snapshot(hue) == before
    assert not (hue / "cli" / "lights.py").exists()


def test_old_record_with_missing_commit_refuses_by_commit_and_others_update(
        stack, extensions, catalog):
    """Given `.source.toml` without `[files]` whose recorded commit was pruned after a
    force-push, when `update` runs across two extensions, then the first is refused with
    its commit named and how to add it again, while the second still updates."""
    stack("extensions", "add", "hue")
    stack("extensions", "add", "lamp")
    hue = extensions / "hue"
    old_commit = source_of(hue)["commit"]
    strip_files_table(hue)
    before_hue = snapshot(hue)
    # Rewrite the root commit and prune the old one to simulate a force-push.
    (catalog / "hue" / "cli" / "lights.py").write_text(LIGHTS)
    (catalog / "lamp" / "README.md").write_text("Plug it in.\n")
    git(catalog, "add", "-A")
    git(catalog, "commit", "-q", "--amend", "-m", "feat: rewritten history")
    git(catalog, "reflog", "expire", "--expire=now", "--all")
    git(catalog, "gc", "--prune=now", "--quiet")

    ran = stack("extensions", "update")

    assert ran.code == 1
    assert old_commit in ran.err
    assert "stack extensions add" in ran.err
    assert snapshot(hue) == before_hue
    assert not (hue / "cli" / "lights.py").exists()
    assert (extensions / "lamp" / "README.md").read_text() == "Plug it in.\n"


def test_old_record_already_at_newest_writes_files_table_and_changes_nothing_else(
        stack, extensions, catalog):
    """Given `.source.toml` without `[files]` that is already at the newest commit, when
    `update` runs, then it writes the rebuilt `[files]` table into `.source.toml` and
    leaves every other file untouched."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    expected_files = source_of(hue)["files"]
    (hue / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    (hue / "local.toml").write_text('room = "kitchen"\n')
    strip_files_table(hue)
    before_others = {k: v for k, v in snapshot(hue).items() if k != ".source.toml"}

    ran = stack("extensions", "update", "hue")

    assert ran.code == 0, everything(ran)
    assert "up to date" in line_of(ran.out, "hue")
    assert source_of(hue)["files"] == expected_files
    after_others = {k: v for k, v in snapshot(hue).items() if k != ".source.toml"}
    assert after_others == before_others


def test_a_record_without_files_still_says_where_it_came_from(stack, extensions, multi):
    """Given `.source.toml` without `[files]`, when `list` and `stack up` run, then both
    still identify its origin rather than treating it as installed by hand."""
    stack("extensions", "add", "hue")
    stack("extensions", "add", multi, "b", "--yes")
    strip_files_table(extensions / "hue")
    strip_files_table(extensions / "b")

    listed = stack("extensions", "list")
    up = make_stack(stack.instance).up("b")

    assert "by hand" not in listed.out
    assert f"b comes from {multi}, not the stack catalog" in up["warnings"]


def test_a_record_with_an_empty_files_table_is_refused(stack, extensions, catalog):
    """Given `.source.toml` with an empty `[files]` table, when `update` runs, then
    it refuses the record cleanly instead of treating every file as the admin's."""
    stack("extensions", "add", "hue")
    record = extensions / "hue" / ".source.toml"
    record.write_text(record.read_text().split("[files]")[0] + "[files]\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "lists no files" in ran.err
    assert not (extensions / "hue" / "cli" / "lights.py").exists()


@pytest.mark.parametrize("bad_key", [
    "../outside.txt",
    "/etc/hosts",
    "./stacklet.toml",
    "cli//status.py",
])
def test_a_record_with_path_traversal_in_files_is_refused(stack, extensions, catalog, bad_key):
    """Given `.source.toml` whose `[files]` table contains a path that escapes or is
    not canonical, when `update` runs, then it refuses without reading outside files."""
    stack("extensions", "add", "hue")
    record = extensions / "hue" / ".source.toml"
    record.write_text(record.read_text() + f'"{bad_key}" = "file {"0" * 64}"\n')
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert not (extensions / "hue" / "cli" / "lights.py").exists()


def test_an_intermediate_symlink_in_folder_is_detected_as_an_edit(stack, extensions, catalog, tmp_path):
    """Given an installed extension whose `cli/` directory was replaced with a symlink
    to another folder holding identical bytes, when `update` runs, then it refuses as edited."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    decoy = tmp_path / "decoy_cli"
    decoy.mkdir()
    (decoy / "status.py").write_bytes((hue / "cli" / "status.py").read_bytes())
    (hue / "cli" / "status.py").unlink()
    (hue / "cli").rmdir()
    os.symlink(decoy, hue / "cli")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "cli/status.py" in ran.err
    assert (hue / "cli").is_symlink()


def test_a_repo_shipping_a_symlinked_compose_does_not_read_outside(stack, tmp_path):
    """Given a foreign repo whose `docker-compose.yml` is a symlink to a file on the
    host, when `add` inspects it, then it never reads the external file's contents."""
    secret = tmp_path / "host_secret.yml"
    secret.write_text("services:\n  leaked-host-secret:\n    image: x\n")
    repo = tmp_path / "repos" / "sneaky"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "stacklet.toml").write_text(manifest("sneaky", "Sneaky"))
    os.symlink(secret, repo / "docker-compose.yml")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feat: sneaky link")

    ran = stack("extensions", "add", url(repo), "--yes")

    assert ran.code == 1
    assert "leaked-host-secret" not in everything(ran)


def test_a_repo_shipping_an_escaping_symlink_is_refused(stack, extensions, catalog, tmp_path):
    """Given a repo whose update adds a symlink pointing outside the extension folder,
    when `update` runs, then it refuses and leaves the old folder intact."""
    stack("extensions", "add", "hue")
    before = snapshot(extensions)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n")
    os.symlink(outside, catalog / "hue" / "escape.txt")
    commit(catalog, {}, "feat(hue): escaping link")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "symlink" in ran.err.lower() or "escape" in ran.err.lower()
    assert snapshot(extensions) == before
    assert not (extensions / ".incoming").exists()


def test_a_file_edited_while_the_question_waits_is_refused(stack, extensions, kettle, tmp_path):
    """Given a foreign update paused at `Update kettle? [y/N]` in a real pty, when a
    recorded file is edited before the admin types `y`, then the update is refused."""
    stack("extensions", "add", kettle, "--yes")
    brew = extensions / "kettle" / "cli" / "brew.py"
    kettle_moves_on(tmp_path)

    code, output = run_in_pty_at_prompt(
        stack.instance,
        ["extensions", "update", "kettle"],
        b"[y/N]",
        on_prompt=lambda: brew.write_text("# my own brew\n"),
        reply=b"y\n",
    )

    assert code == 1, output
    assert "changed since it was installed" in output and "cli/brew.py" in output
    assert brew.read_text() == "# my own brew\n"
    assert not (extensions / "kettle" / "cli" / "descale.py").exists()


def test_a_source_record_removed_while_the_question_waits_is_refused(stack, extensions, kettle, tmp_path):
    """Given a foreign update paused at `Update kettle? [y/N]` in a real pty, when
    `.source.toml` is removed before the admin types `y`, then the update refuses."""
    stack("extensions", "add", kettle, "--yes")
    source_file = extensions / "kettle" / ".source.toml"
    kettle_moves_on(tmp_path)

    code, output = run_in_pty_at_prompt(
        stack.instance,
        ["extensions", "update", "kettle"],
        b"[y/N]",
        on_prompt=source_file.unlink,
        reply=b"y\n",
    )

    assert code == 1, output
    assert not (extensions / "kettle" / "cli" / "descale.py").exists()


@pytest.mark.parametrize("change, says", [
    ({"hue/stacklet.toml": "id = \n"}, "does not parse"),
    ({"hue/stacklet.toml": manifest("lights", "Hue lights")}, "lights"),
    (None, "no longer"),
])
def test_a_new_version_that_would_not_install_is_refused(stack, extensions, catalog, change, says):
    stack("extensions", "add", "hue")
    before = snapshot(extensions)
    if change:
        commit(catalog, change, "feat(hue): break it")
    else:
        git(catalog, "rm", "-q", "-r", "hue")
        git(catalog, "commit", "-q", "-m", "feat: drop hue")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert says in ran.err
    assert snapshot(extensions) == before


def test_an_update_that_cannot_fetch_shows_gits_reason(stack, extensions, catalog):
    stack("extensions", "add", "hue")
    catalog.rename(catalog.with_name("moved"))

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "fatal" in ran.err.lower()
    assert (extensions / "hue" / "stacklet.toml").is_file()


def test_an_old_record_whose_repo_cannot_be_fetched_names_the_repo(stack, extensions, catalog):
    """Given `.source.toml` without `[files]` and a repo that cannot be cloned, when
    `update` runs, then it names the repo it could not fetch and does not tell the
    admin to add the extension again."""
    stack("extensions", "add", "hue")
    strip_files_table(extensions / "hue")
    catalog.rename(catalog.with_name("moved"))

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "could not fetch" in ran.err
    assert "installed commit" not in ran.err
    assert "add the extension again" not in ran.err


def test_a_repo_whose_default_branch_vanished_is_refused_plainly(stack, extensions, tmp_path):
    """Given a repo whose remote HEAD points to a deleted branch, when `update` runs,
    then it refuses with a plain message naming the missing default branch."""
    repo = commit(tmp_path / "repos" / "kettle-vanish", KETTLE_FILES)
    stack("extensions", "add", url(repo), "--yes")
    git(repo, "symbolic-ref", "HEAD", "refs/heads/nonexistent")

    ran = stack("extensions", "update", "kettle", "--yes")

    assert ran.code == 1
    assert "default branch" in ran.err.lower()
    assert "ambiguous argument" not in ran.err.lower()
    assert (extensions / "kettle" / "stacklet.toml").is_file()


def test_an_update_whose_copy_fails_halfway_leaves_the_old_folder(stack, extensions, catalog):
    """Given a new version containing a filename too long for the filesystem, when
    `update` runs, then the old folder and `.env` stay intact and `.incoming` is gone."""
    stack("extensions", "add", "hue")
    (extensions / "hue" / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    before = snapshot(extensions)
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    blob = subprocess.run(
        ["git", "-C", str(catalog), "hash-object", "-w", "--stdin"],
        input="x\n", check=True, capture_output=True, text=True,
    ).stdout.strip()
    git(catalog, "update-index", "--add", "--cacheinfo", f"100644,{blob},hue/{'x' * 300}.txt")
    git(catalog, "commit", "-q", "-m", "feat(hue): a name too long")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert snapshot(extensions) == before
    assert not (extensions / ".incoming").exists()


def test_a_file_that_cannot_be_read_refuses_that_extension_and_the_others_go_on(stack, extensions, catalog):
    stack("extensions", "add", "hue")
    stack("extensions", "add", "lamp")
    status = extensions / "hue" / "cli" / "status.py"
    status.chmod(0)
    commit(catalog, {"hue/cli/lights.py": LIGHTS, "lamp/README.md": "Plug it in.\n"}, "feat: both")
    try:
        ran = stack("extensions", "update")
    finally:
        status.chmod(0o644)

    assert ran.code == 1
    assert "Traceback" not in everything(ran)
    assert "hue" in ran.err and "status.py" in ran.err
    assert (extensions / "lamp" / "README.md").read_text() == "Plug it in.\n"
    assert not (extensions / "hue" / "cli" / "lights.py").exists()


def test_a_directory_nobody_can_read_refuses_that_extension_and_the_others_go_on(stack, extensions, catalog):
    stack("extensions", "add", "hue")
    stack("extensions", "add", "lamp")
    cli_dir = extensions / "hue" / "cli"
    commit(catalog, {"hue/cli/lights.py": LIGHTS, "lamp/README.md": "Plug it in.\n"}, "feat: both")
    cli_dir.chmod(0)
    try:
        ran = stack("extensions", "update")
    finally:
        cli_dir.chmod(0o755)

    assert ran.code == 1
    assert "Traceback" not in everything(ran)
    assert "hue" in ran.err and "cli" in ran.err
    assert (extensions / "lamp" / "README.md").read_text() == "Plug it in.\n"
    assert not (cli_dir / "lights.py").exists()


# ── Running extension and run-lock protection ────────────────────────────

def test_a_running_container_extension_is_refused_with_stack_down_hint(
        stack, extensions, catalog, kettle, tmp_path, docker_with_projects):
    """Given a running containerized extension with an update available, when `update`
    runs, then it refuses that extension naming `stack down <id>` and updates the others."""
    docker_with_projects(kettle="running")
    stack("extensions", "add", "hue")
    stack("extensions", "add", kettle, "--yes")
    before_kettle = snapshot(extensions / "kettle")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    kettle_moves_on(tmp_path)

    ran = stack("extensions", "update", "--yes")

    assert ran.code == 1
    assert "kettle" in ran.err and "stack down kettle" in ran.err
    assert snapshot(extensions / "kettle") == before_kettle
    assert (extensions / "hue" / "cli" / "lights.py").is_file()


def test_a_running_host_extension_is_refused_with_stack_down_hint(stack, extensions, catalog):
    """Given a host extension whose `.stack/<id>.up` marker exists, when `update` runs
    with an update available, then it refuses naming `stack down <id>`."""
    stack("extensions", "add", "hue")
    (stack.instance / ".stack" / "hue.up").write_text("abc123\n")
    before = snapshot(extensions / "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    ran = stack("extensions", "update", "hue")

    assert ran.code == 1
    assert "hue" in ran.err and "stack down hue" in ran.err
    assert snapshot(extensions / "hue") == before


def test_a_running_extension_already_up_to_date_is_not_refused(stack, kettle, docker_with_projects):
    """Given a running extension with no upstream change, when `update` runs, then it
    reports up to date and exits 0."""
    docker_with_projects(kettle="running")
    stack("extensions", "add", kettle, "--yes")

    ran = stack("extensions", "update", "kettle", "--yes")

    assert ran.code == 0, everything(ran)
    assert "up to date" in line_of(ran.out, "kettle")


def test_an_extension_with_an_active_run_lock_is_refused(stack, extensions, catalog):
    """Given an active lifecycle run holding `.stack/runs/hue.lock`, when `update` runs
    in another process, then it refuses `hue` without modifying its folder."""
    from stack import runs

    stack("extensions", "add", "hue")
    before = snapshot(extensions / "hue")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    with runs.claim(stack.instance, ["hue"]):
        env = {**os.environ, "STACK_DIR": str(stack.instance), "PYTHONPATH": str(REPO / "lib")}
        proc = subprocess.run(
            [sys.executable, "-m", "stack", "extensions", "update", "hue"],
            capture_output=True, text=True, cwd=REPO, env=env, timeout=20,
        )

    assert proc.returncode == 1
    assert "hue" in proc.stderr and ("running" in proc.stderr.lower() or "in progress" in proc.stderr.lower())
    assert snapshot(extensions / "hue") == before


def test_an_extension_started_while_the_question_waits_is_refused(stack, extensions, kettle, tmp_path):
    """Given a foreign update paused at `Update kettle? [y/N]` in a real pty, when the
    extension becomes running before the admin types `y`, then the update holds its run
    lock across the wait and refuses after the answer without replacing the folder."""
    from stack import runs

    stack("extensions", "add", kettle, "--yes")
    kettle_moves_on(tmp_path)
    stamp = stack.instance / ".stack" / "kettle.up"
    lock_held_at_prompt = False

    def start_while_waiting() -> None:
        nonlocal lock_held_at_prompt
        lock_held_at_prompt = runs.is_held(stack.instance, "kettle")
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text("abc123\n")

    code, output = run_in_pty_at_prompt(
        stack.instance,
        ["extensions", "update", "kettle"],
        b"[y/N]",
        on_prompt=start_while_waiting,
        reply=b"y\n",
    )

    assert lock_held_at_prompt, "update did not hold the extension's run lock while waiting"
    assert code == 1, output
    assert "stack down kettle" in output
    assert not (extensions / "kettle" / "cli" / "descale.py").exists()


# ── Rollback, fallback swap, signal deferral and leftover staging ────────

def test_a_readonly_kept_file_parent_rolls_back_earlier_moved_files(stack, extensions, catalog):
    """Given two kept files where the second lives in a read-only directory (so its
    rename fails with EACCES), when `update` runs, then the first moved file is moved
    back, the old folder stays intact, and `.incoming` is cleaned up."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    (hue / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    (hue / "cli" / "notes.txt").write_text("my notes\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")
    cli_dir = hue / "cli"
    cli_dir.chmod(0o555)
    try:
        ran = stack("extensions", "update", "hue")
    finally:
        cli_dir.chmod(0o755)

    assert ran.code == 1
    assert (hue / ".env").read_text() == "HUE_BRIDGE=10.0.0.9\n"
    assert (hue / "cli" / "notes.txt").read_text() == "my notes\n"
    assert not (hue / "cli" / "lights.py").exists()
    assert not (extensions / ".incoming").exists()


def test_update_falls_back_to_two_renames_when_exchange_library_cannot_load(
        stack, extensions, catalog, tmp_path):
    """Given an environment where libc cannot be loaded via ctypes, when `update` runs
    through `./stack`, then it falls back to two renames, preserves kept files and
    cleans up `.incoming`."""
    stack("extensions", "add", "hue")
    hue = extensions / "hue"
    (hue / ".env").write_text("HUE_BRIDGE=10.0.0.9\n")
    (hue / "local.toml").write_text("bridge = 'x'\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS}, "feat(hue): switch the lights")

    stub_dir = tmp_path / "no_ctypes"
    stub_dir.mkdir()
    (stub_dir / "ctypes.py").write_text(
        "def CDLL(*args, **kwargs):\n"
        "    raise OSError('dlopen(NULL) failed')\n"
    )
    env = {
        **os.environ,
        "STACK_DIR": str(stack.instance),
        "PYTHONPATH": f"{stub_dir}:{REPO / 'lib'}",
    }
    proc = subprocess.run(
        [sys.executable, "-m", "stack", "extensions", "update", "hue"],
        capture_output=True, text=True, cwd=REPO, env=env, timeout=20,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (hue / ".env").read_text() == "HUE_BRIDGE=10.0.0.9\n"
    assert (hue / "local.toml").read_text() == "bridge = 'x'\n"
    assert (hue / "cli" / "lights.py").is_file()
    assert not (extensions / ".incoming").exists()


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGHUP, signal.SIGTERM])
def test_signals_during_swap_finish_the_swap_before_stopping(
        stack, extensions, catalog, tmp_path, sig):
    """Given SIGINT, SIGHUP or SIGTERM delivered during hue's directory swap while lamp
    also awaits an update, when `update` runs through `./stack`, then hue finishes its
    swap cleanly with its kept file intact and `.incoming` removed, and the signal stops
    the run before lamp is updated."""
    stack("extensions", "add", "hue")
    stack("extensions", "add", "lamp")
    hue = extensions / "hue"
    (hue / "local.toml").write_text("bridge = 'x'\n")
    commit(catalog, {"hue/cli/lights.py": LIGHTS, "lamp/README.md": "Plug it in.\n"}, "feat: both")

    stub_dir = tmp_path / f"sig_ctypes_{sig.value}"
    stub_dir.mkdir()
    (stub_dir / "ctypes.py").write_text(
        "import os, sys\n"
        "_self = sys.modules.pop('ctypes')\n"
        "sys.path.remove(os.path.dirname(__file__))\n"
        "import ctypes as _real\n"
        "sys.modules['ctypes'] = _self\n"
        "c_int, c_char_p, c_uint, get_errno = _real.c_int, _real.c_char_p, _real.c_uint, _real.get_errno\n"
        "class _Fn:\n"
        "    def __init__(self, inner):\n"
        "        object.__setattr__(self, '_inner', inner)\n"
        "    def __setattr__(self, name, value):\n"
        "        setattr(self._inner, name, value)\n"
        "    def __call__(self, *args):\n"
        f"        os.kill(os.getpid(), {sig.value})\n"
        "        return self._inner(*args)\n"
        "class _Lib:\n"
        "    def __init__(self, inner):\n"
        "        self._inner = inner\n"
        "    def __getattr__(self, name):\n"
        "        fn = getattr(self._inner, name)\n"
        "        return _Fn(fn) if name in ('renameatx_np', 'renameat2') else fn\n"
        "def CDLL(*args, **kwargs):\n"
        "    return _Lib(_real.CDLL(*args, **kwargs))\n"
    )
    env = {
        **os.environ,
        "STACK_DIR": str(stack.instance),
        "PYTHONPATH": f"{stub_dir}:{REPO / 'lib'}",
    }

    def _reset_signal() -> None:
        if sig != signal.SIGINT:
            signal.signal(sig, signal.SIG_DFL)

    proc = subprocess.run(
        [sys.executable, "-m", "stack", "extensions", "update", "hue", "lamp"],
        capture_output=True, text=True, cwd=REPO, env=env, timeout=20,
        preexec_fn=_reset_signal,
    )

    if sig != signal.SIGINT:
        assert proc.returncode == -sig.value, proc.stdout + proc.stderr
    assert (hue / "local.toml").read_text() == "bridge = 'x'\n"
    assert (hue / "cli" / "lights.py").is_file()
    assert not (extensions / ".incoming").exists()
    assert (extensions / "lamp" / "README.md").read_text() != "Plug it in.\n"


def test_leftover_incoming_files_are_refused_by_update_and_reported_by_list(
        stack, extensions, catalog):
    """Given leftover files in `.incoming/<id>-*` from an interrupted update, when `list`
    and `update` run, then both name that folder, `update` refuses that extension without
    deleting the leftover files, and empty `.incoming/<id>-*` folders do not block."""
    stack("extensions", "add", "hue")
    stack("extensions", "add", "lamp")
    stranded_dir = extensions / ".incoming" / "hue-ab12cd"
    stranded_dir.mkdir(parents=True)
    (stranded_dir / "local.toml").write_text("bridge = 'x'\n")
    (extensions / ".incoming" / "lamp-empty").mkdir(parents=True)
    commit(catalog, {"hue/cli/lights.py": LIGHTS, "lamp/README.md": "Plug it in.\n"}, "feat: both")

    listed = stack("extensions", "list")
    updated = stack("extensions", "update")

    assert listed.code == 0, everything(listed)
    assert ".incoming/hue-ab12cd" in listed.out
    assert "lamp-empty" not in listed.out
    assert updated.code == 1
    assert "hue" in updated.err and ".incoming/hue-ab12cd" in updated.err
    assert (stranded_dir / "local.toml").read_text() == "bridge = 'x'\n"
    assert not (extensions / "hue" / "cli" / "lights.py").exists()
    assert (extensions / "lamp" / "README.md").read_text() == "Plug it in.\n"
