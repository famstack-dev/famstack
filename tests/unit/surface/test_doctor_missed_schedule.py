"""`stack doctor` on scheduled runs that were missed.

The run log says `missed` for a due time whose grace passed without a run
that worked. That has one of three causes: the Mac was asleep, the scheduler
was down, or every try of a one-off failed. Doctor names all three causes, because an admin who reads
only the first two checks the sleep settings instead of the failure.

Driven through `./stack doctor --json` in this process, with Docker
answering that nothing runs. The run log is written as the scheduler
writes it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from stack.schedule import Schedule

from .conftest import StackCLI, write_instance

pytestmark = pytest.mark.usefixtures("docker_with_no_containers")


@pytest.fixture
def missed(tmp_path, monkeypatch, as_stack_runs_it):
    """Doctor's findings about missed runs, after `note` ended with these statuses."""
    def run(*statuses: str) -> list[dict]:
        instance = write_instance(tmp_path)
        due = datetime.now(timezone.utc) - timedelta(hours=1)
        for status in statuses:
            Schedule(tmp_path / "data" / "core" / "schedule").record(
                name="note", due=due.isoformat(), status=status)
        findings = StackCLI(instance, monkeypatch)("doctor", "--json").answer["findings"]
        return [f for f in findings if f["fix"] == "stack core schedule log"]
    return run


def test_a_one_off_whose_every_try_failed_is_not_blamed_on_sleep_alone(missed):
    [finding] = missed("failed", "failed", "missed")

    assert "note" in finding["detail"]
    for cause in ("asleep", "scheduler was down", "every try failed"):
        assert cause in finding["detail"]
    assert "stack core schedule log" in finding["detail"]


def test_a_failed_try_that_worked_later_is_not_named(missed):
    assert missed("failed", "ok") == []
