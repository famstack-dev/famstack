"""The doctor's findings about the settings, the Mac and the release.

    of_settings(stck, retired)   # language, admins, speech, the AI's key
    of_the_mac(stck)             # scheduler, a run going on, sleep
    of_the_release(stck)         # where the checkout is, and what is newer

Each function asks for the facts and hands them to a rule in `stack.doctor`.
It returns the findings in the order that `./stack doctor` prints.
"""

from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone

from .. import docker, doctor, runs
from ..doctor.settings import settings_findings
from ..schedule import Schedule
from ..updater import Checkout, offered_tag


def of_settings(stck, retired: list) -> list:
    """What `stack.toml` and `users.toml` set (`stack.doctor.settings`).
    `retired` has the findings about settings and extensions that this
    release replaced, which come after them."""
    return settings_findings(stck) + retired


def of_the_mac(stck) -> list:
    """The scheduler, the run going on now and the Mac's sleep settings."""
    holder = runs.running(stck.instance_dir)
    going_on = doctor.check_run(holder, runs.describe(holder or {}),
                                datetime.now().astimezone())
    return _scheduler_findings(stck) + [f for f in (going_on, doctor.check_sleep(_pmset())) if f]


def of_the_release(stck) -> tuple[str, list]:
    """Where the checkout is ("" outside git), and whether a release passed it.

    It answers from the tags this clone already has. It fetches nothing,
    because doctor often runs when something is unreachable.
    The rule is the one of `stack update`: a pre-release only to a
    checkout already on one.
    """
    checkout = Checkout(stck.root)
    position = checkout.describe() if checkout.is_git() else ""
    latest = (offered_tag(checkout.tags(), position) or "") if position else ""
    release = doctor.check_release(
        position, latest, up_to_date=bool(latest) and checkout.contains(latest))
    return position, [release] if release else []


def _scheduler_findings(stck) -> list:
    """The scheduler's heartbeat and the runs it missed in the last day, as doctor findings."""
    schedule = Schedule(stck.data / "core" / "schedule")
    now = datetime.now(timezone.utc)
    missed = [r["name"] for r in schedule.runs(limit=500) if r.get("status") == "missed"
              and datetime.fromisoformat(r["due"]) > now - timedelta(days=1)]
    return doctor.check_scheduler(schedule.heartbeat(), now,
                                  core_running=bool(docker.containers_for("core")), missed=missed)


def _pmset() -> str:
    """`pmset -g`, the Mac's power settings; empty where there is none."""
    try:
        return subprocess.run(["pmset", "-g"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
