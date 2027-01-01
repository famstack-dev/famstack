"""Asking the curator to pull Forgejo's latest before a command reads the memory.

    if behind := pull_now(config):
        print(behind, file=sys.stderr)

The clone is the curator's (ADR-019). No command pulls it itself.

`update.py` beside it changes one file of the memory through the curator.
"""

from __future__ import annotations

from collections.abc import Mapping

from stack.memory import CuratorDown, MemoryAPI, Refused

# What the curator's sync may answer while its clone has everything there
# is: pulled, or Forgejo down, or Forgejo refusing only the push.
_CURRENT = ("ok", "unreachable", "refused")


def pull_now(config: Mapping) -> str:
    """Have the curator pull Forgejo's latest into its clone before a
    command reads it; "" when it has, else a line saying the reads may be
    behind and why.

    The clone is the curator's: it is the one process that changes it
    (ADR-019), so a command asks instead of pulling it from the host. A
    curator that cannot be asked is no reason to refuse a read: what it
    has is read, and the line says so. Forgejo itself being down is no news:
    every write goes through the curator, so its clone has them all, and
    saying so on every call would only be noise.
    """
    try:
        synced = MemoryAPI.from_host(config).sync()
    except (CuratorDown, Refused) as e:
        return f"[memory] could not ask the curator for Forgejo's latest ({e}); reading what it has"
    return behind(synced.state, synced.detail)


def behind(state: str, detail: str) -> str:
    """The line that says the curator's clone lacks Forgejo's latest, "" when it has all there is.

    `state` and `detail` are what the curator's sync said."""
    if state in _CURRENT:
        return ""
    return f"[memory] the curator could not pull Forgejo's latest ({state}: {detail}); reading what it has"
