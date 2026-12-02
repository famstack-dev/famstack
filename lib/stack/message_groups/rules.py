"""rules: which held messages wait, when a group is too little to file, and the back-off after a failed filing.

    waiting(room)                 # messages not filed yet
    too_little(messages)          # chat, not worth a note
    next_wait(wait, now_ms)       # the back-off after a failed filing

What is it?
    The pure rules of the collector (`collector`), apart from its state
    file and its loop: which messages of a room still wait, whether a
    group is too little to file, and how long to wait after a filing
    failed. Nothing here reads or writes a file.

Why is it apart from the collector?
    The collector holds state and timing. These rules hold only decisions,
    so a test or another module can call them without a collector.
"""

from __future__ import annotations

from .grouping import is_close_marker
from .held import HeldMessage
from .links import links_of

__all__ = ["MINUTE_MS", "MIN_WORDS", "next_wait", "too_little", "waiting"]

# Fewer words than this, and no photo, voice message, file or link, is chat
# ("ok", "👍", "see you later"), not something to keep.
MIN_WORDS = 4

# The first wait after a failed filing, and the longest. A filing fails
# when the memory or the model is down, which takes minutes to hours.
BACK_OFF_MINUTES = 5
BACK_OFF_MAX_MINUTES = 60

MINUTE_MS = 60_000


def waiting(room: dict) -> list[HeldMessage]:
    """A room's messages that wait to be filed: the open ones and the closed groups'."""
    return [*room.get("messages", []),
            *(m for group in room.get("closed", []) for m in group["messages"])]


def too_little(messages: list[HeldMessage], *, kept: bool = False) -> bool:
    """A group of only a few words and no photo, voice message, file or link.

    `kept` is True when the person ended the group with "--": that marker
    means keep this, so any words are enough, and a group with no words at
    all is still nothing to file.

        ok = HeldMessage("$ok", "@marge:simpson", 1700000000000, "text", "ok")
        too_little([ok])             # True
        too_little([ok], kept=True)  # False
    """
    if any(m.kind != "text" for m in messages) or links_of(messages):
        return False
    words = sum(len(m.body.split()) for m in messages
                if not is_close_marker(m.body))
    return words == 0 if kept else words < MIN_WORDS


def next_wait(wait: dict | None, now_ms: int) -> dict:
    """The next back-off after a failed try: doubled, at most the maximum."""
    minutes = min(BACK_OFF_MAX_MINUTES, (wait or {}).get("minutes", BACK_OFF_MINUTES // 2) * 2)
    minutes = max(minutes, BACK_OFF_MINUTES)
    return {"minutes": minutes, "next_try_ms": now_ms + minutes * MINUTE_MS}
