"""Which running stacklets started from code the checkout has moved past.

    stale.mark(stck, rows)       # adds `stale` to each row
    stale.host_api_stale(stck)   # core's process on the Mac alone

The rule is the one a release uses to decide what it staled
(`stack.updater.stale_stacklets`). An unknown answer is not a finding. A
container without a commit is never reported as stale, and a checkout that
is not a git tree reports none.
"""

from __future__ import annotations

from functools import cache

from .. import host_api
from ..updater import Checkout, stale_stacklets


def mark(stack, rows: list[dict]) -> None:
    """Flag the running stacklets whose code the checkout has moved past.

    The commit a stacklet was started from is its containers' label, or the
    stamp of one without containers.
    """
    for row in rows:
        row["stale"] = False
    running = {row["id"] for row in rows if row["online"] or row["starting"]}
    if not running or not (changes_since := _changes(stack)):
        return
    stale = stale_stacklets(stack.started_commits(), running, changes_since)
    core_is_old = "core" in running and _host_api_is_old(stack, changes_since)
    for row in rows:
        row["host_api_stale"] = row["id"] == "core" and core_is_old
        row["stale"] = row["id"] in stale or row["host_api_stale"]


def host_api_stale(stack) -> bool:
    """Whether the running host API started from code the checkout has moved
    past.

    Core's process on the Mac (`stacklets/core/famstack-api.py`) notes the
    commit it started from (`stack.host_api`). It is old by the rule for
    core's containers: commits since then changed core or `lib/`. This says
    nothing about whether the host API runs. The caller knows that.
    """
    changes_since = _changes(stack)
    return bool(changes_since) and _host_api_is_old(stack, changes_since)


def _host_api_is_old(stack, changes_since) -> bool:
    commit = host_api.started_commit(stack.instance_dir)
    return bool(commit and stale_stacklets({"core": commit}, {"core"}, changes_since))


def _changes(stack):
    """A function from a commit to the paths changed since, which asks git
    once for each commit. None when the checkout is not a git tree."""
    checkout = Checkout(stack.root)
    if not checkout.is_git():
        return None
    return cache(lambda commit: checkout.changed_paths(commit, "HEAD"))
