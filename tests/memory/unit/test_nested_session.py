"""A pytest session that a test starts leaves the outer run's measurements alone.

Memory's prompt measurements live in a directory named after the run's id
(`PYTEST_XDIST_TESTRUNUID`, see `tests/conftest.py`). The session that leads
a run stops them and removes that directory when it ends. A test can start a
nested session (`script/test extension <folder> -n 0`). That session
inherits the outer run's id, so it must choose its own id. Otherwise its end
stops the outer run's measurements.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tests.springfield import REPO


def test_a_nested_session_keeps_the_outer_runs_measurements(tmp_path):
    """Given a measurement of the outer run, when a nested session started
    with the outer run's id ends, then the measurement still runs and its
    folder stays."""
    outer = f"outer-{os.getpid()}-{tmp_path.name}"
    folder = Path(tempfile.gettempdir()) / f"famstack-compile-prompts-{outer}"
    folder.mkdir()
    measuring = subprocess.Popen(["sleep", "60"], start_new_session=True)
    (folder / "500.pid").write_text(str(measuring.pid), encoding="utf-8")
    inner = tmp_path / "test_inner.py"
    inner.write_text("def test_it():\n    pass\n", encoding="utf-8")
    try:
        ran = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "tests.conftest", "-n", "0",
             "-q", "-p", "no:cacheprovider", str(inner)],
            cwd=REPO, capture_output=True, text=True,
            env={**os.environ, "PYTEST_XDIST_TESTRUNUID": outer},
        )

        assert ran.returncode == 0, ran.stdout + ran.stderr
        assert folder.exists()
        assert measuring.poll() is None
    finally:
        measuring.kill()
        measuring.wait()
        shutil.rmtree(folder, ignore_errors=True)
