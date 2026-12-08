"""How many pytest workers `script/test unit` starts, and which tests it picks.

Several test runs can share one machine, so a local run caps its workers at four. CI keeps one worker per core, and a caller that
sets `PYTEST_XDIST_AUTO_NUM_WORKERS` keeps its own value. Each test runs the
unit lane with a filter that selects no test, which still starts the workers
and prints their count in pytest's header.

`TEST_CHANGED_SINCE=<ref>` narrows the unit lane to the tests a branch
changed. Those tests run `script/test` from a copy in a temporary git
repository, with a stand-in `uv` that prints the pytest arguments it was
given, so no test starts pytest.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from tests.springfield import REPO


def _worker_count(**env: str) -> int:
    """Run the unit lane with no test selected and read `N workers` from its header."""
    clean = {k: v for k, v in os.environ.items() if k not in ("CI", "PYTEST_XDIST_AUTO_NUM_WORKERS")}
    ran = subprocess.run(
        [str(REPO / "script" / "test"), "unit", "-k", "no_test_has_this_name"],
        cwd=REPO, env={**clean, **env}, capture_output=True, text=True, timeout=300,
    )
    found = re.search(r"^(\d+) workers", ran.stdout, re.MULTILINE)
    assert found, ran.stdout[-2000:] + ran.stderr[-2000:]
    return int(found.group(1))


def test_a_local_run_starts_four_workers():
    """Given no CI and no worker setting, when the unit lane runs, then pytest starts 4 workers."""
    assert _worker_count() == 4


def test_a_run_in_ci_starts_one_worker_per_core():
    """Given CI=true, when the unit lane runs, then pytest starts one worker per core."""
    assert _worker_count(CI="true") == os.cpu_count()


def test_a_callers_worker_count_is_kept():
    """Given PYTEST_XDIST_AUTO_NUM_WORKERS=2, when the unit lane runs, then pytest starts 2 workers."""
    assert _worker_count(PYTEST_XDIST_AUTO_NUM_WORKERS="2") == 2


# ── TEST_CHANGED_SINCE ───────────────────────────────────────────────

_FAKE_UV = "#!/usr/bin/env bash\necho \"PYTEST-ARGS: $*\"\n"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True, capture_output=True, text=True,
    ).stdout


def _touch(repo: Path, name: str, text: str = "x\n") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _branch(tmp_path: Path, changed: list[str], deleted: list[str] = ()) -> Path:
    """A git repo with a copy of script/test, a stand-in uv, and a base commit
    holding three unit tests and a source file. One more commit changes
    `changed` and removes `deleted`."""
    repo = tmp_path / "repo"
    (repo / "script").mkdir(parents=True)
    shutil.copy(REPO / "script" / "test", repo / "script" / "test")
    (repo / "script" / "setup").write_text("#!/usr/bin/env bash\n")
    (repo / "bin").mkdir()
    (repo / "bin" / "uv").write_text(_FAKE_UV)
    for tool in (repo / "script" / "setup", repo / "bin" / "uv"):
        tool.chmod(0o755)
    for name in ("tests/unit/test_alpha.py", "tests/unit/test_foo_bar_rooms.py",
                 "tests/memory/unit/test_gamma.py", "lib/stack/foo_bar.py", "lib/stack/other.py"):
        _touch(repo, name)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    for name in changed:
        _touch(repo, name, "changed\n")
    for name in deleted:
        (repo / name).unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "branch")
    return repo


def _run(repo: Path, *args: str, since: str | None = "HEAD~1", lane: str = "unit") -> str:
    clean = {k: v for k, v in os.environ.items() if k != "TEST_CHANGED_SINCE"}
    env = {**clean, "PATH": f"{repo / 'bin'}:{clean['PATH']}"}
    if since:
        env["TEST_CHANGED_SINCE"] = since
    ran = subprocess.run(
        [str(repo / "script" / "test"), lane, *args],
        cwd=repo, env=env, capture_output=True, text=True, timeout=60,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return ran.stdout


def _pytest_args(out: str) -> list[str]:
    line = next(ln for ln in out.splitlines() if ln.startswith("PYTEST-ARGS:"))
    return line.removeprefix("PYTEST-ARGS:").split()


def _selected(out: str) -> set[str]:
    return {a for a in _pytest_args(out) if a.endswith(".py")}


def test_only_the_changed_unit_test_file_runs(tmp_path):
    """Given a branch that changed one unit test file, when the unit lane runs
    with TEST_CHANGED_SINCE set to its base, then only that file runs and one
    line says so."""
    repo = _branch(tmp_path, ["tests/memory/unit/test_gamma.py", "lib/stack/other.py"])
    out = _run(repo)
    assert _selected(out) == {"tests/memory/unit/test_gamma.py"}
    assert "TEST_CHANGED_SINCE" in out and "1 file" in out


def test_a_deleted_test_file_is_not_run(tmp_path):
    """Given a branch that changed one test file and deleted another, then
    only the file that still exists runs."""
    repo = _branch(tmp_path, ["tests/unit/test_alpha.py"], deleted=["tests/unit/test_foo_bar_rooms.py"])
    assert _selected(_run(repo)) == {"tests/unit/test_alpha.py"}


def test_a_changed_source_file_runs_the_tests_named_after_it(tmp_path):
    """Given a branch that changed only lib/stack/foo_bar.py, when the unit
    lane runs with the variable set, then only the unit test files whose
    names contain `foo_bar` run."""
    repo = _branch(tmp_path, ["lib/stack/foo_bar.py"])
    out = _run(repo)
    assert _selected(out) == {"tests/unit/test_foo_bar_rooms.py"}
    assert "foo_bar" not in "".join(sorted(_selected(out) - {"tests/unit/test_foo_bar_rooms.py"}))


def test_a_branch_that_matches_no_test_runs_the_whole_lane(tmp_path):
    """Given a branch that changed a file no unit test is named after, when
    the unit lane runs with the variable set, then it runs the lane's
    folders as without the variable, and says so."""
    repo = _branch(tmp_path, ["README.md"])
    out = _run(repo)
    assert _selected(out) == set()
    assert {"tests/unit"} <= set(_pytest_args(out))
    assert "whole" in out


def test_an_explicit_path_wins_over_the_variable(tmp_path):
    """Given the variable set and a changed test file, when the unit lane runs
    with an explicit test path, then pytest gets that path and not the
    changed file."""
    repo = _branch(tmp_path, ["tests/memory/unit/test_gamma.py"])
    out = _run(repo, "tests/unit/test_alpha.py")
    assert "tests/unit/test_alpha.py" in _selected(out)
    assert _selected(out) == {"tests/unit/test_alpha.py"}
    assert "tests/unit" not in _pytest_args(out)


def test_the_variable_is_off_without_it_and_in_other_lanes(tmp_path):
    """Given a changed test file, when the unit lane runs without the variable,
    or the integration lane runs with it, then neither narrows the run."""
    repo = _branch(tmp_path, ["tests/memory/unit/test_gamma.py"])
    assert "tests/memory/unit/test_gamma.py" not in _selected(_run(repo, since=None))
    assert "tests/memory/unit/test_gamma.py" not in _selected(_run(repo, lane="integration"))


# Spelled in halves so that this file does not contain the words it forbids.
_PROCESS_WORDS = re.compile(r"fact" r"ory|ate" r"lier|\bc" r"ard\b", re.IGNORECASE)


def test_the_script_and_its_test_name_no_process_words():
    """Given the script and this test file, then neither names the process
    that runs them (the words are in _PROCESS_WORDS)."""
    for path in (REPO / "script" / "test", Path(__file__)):
        hits = [ln for ln in path.read_text().splitlines() if _PROCESS_WORDS.search(ln)]
        assert not hits, (path.name, hits)
