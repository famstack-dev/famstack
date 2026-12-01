"""topic_waits: what a topic room's collector keeps of a message, and when a group waits.

    held_message(event, content, kind="text")   # the record the collector keeps
    waiting(room)                               # messages not filed yet
    too_little(messages)                        # chat, not worth a note
    next_wait(wait, now_ms)                     # the back-off after a failed filing

What is it?
    The pure rules of `topic_collector`, apart from its state file and its
    loop: the record of one Matrix message, which messages of a room still
    wait, whether a group is too little to file, and how long to wait after
    a filing failed. Nothing here reads or writes a file.

Why is it apart from the collector?
    The collector holds state and timing. These rules hold only decisions,
    so a test or another module can call them without a collector.
"""

from __future__ import annotations

from stack.message_groups import is_close_marker

from .group_links import MIN_WORDS, links_of
from .text_utils import strip_reply_fallback

__all__ = ["MINUTE_MS", "held_message", "next_wait", "too_little", "waiting"]

# The first wait after a failed filing, and the longest. A filing fails
# when the memory or the model is down, which takes minutes to hours.
BACK_OFF_MINUTES = 5
BACK_OFF_MAX_MINUTES = 60

MINUTE_MS = 60_000


def held_message(event, content: dict, *, kind: str, caption: str = "") -> dict:
    """The record the collector keeps of one Matrix message.

    `kind` is `text`, `voice`, `image` or `file`. The body is the words
    without a reply's quoted fallback, so a quote reply "--" is a marker.
    An upload keeps its address, type and name, because it is downloaded
    only when its group is filed. The collector adds `sign` to the first
    message of a group that waits for its window (see the header).

        held_message(event, {"msgtype": "m.text", "body": "> <@marge> hi\\n\\n--"}, kind="text")
        # {"event_id": "$end", "sender": "@marge:simpson", "ts": ..., "kind": "text", "body": "--"}
    """
    record = {
        "event_id": event.event_id, "sender": event.sender,
        "ts": int(getattr(event, "server_timestamp", 0) or 0), "kind": kind,
        "body": strip_reply_fallback(getattr(event, "body", "") or "").strip(),
        "caption": caption,
    }
    if kind in ("image", "file"):
        record.update(url=content.get("url", ""),
                      mime=(content.get("info") or {}).get("mimetype", ""),
                      filename=content.get("filename") or content.get("body") or "upload")
    return record


def waiting(room: dict) -> list[dict]:
    """A room's messages that wait to be filed: the open ones and the closed groups'."""
    return [*room.get("messages", []),
            *(m for group in room.get("closed", []) for m in group["messages"])]


def too_little(messages: list[dict], *, kept: bool = False) -> bool:
    """A group of only a few words and no photo, voice message, file or link.

    `kept` is True when the person ended the group with "--": that marker
    means keep this, so any words are enough, and a group with no words at
    all is still nothing to file.

        too_little([{"kind": "text", "body": "ok"}])             # True
        too_little([{"kind": "text", "body": "ok"}], kept=True)  # False
    """
    if any(m["kind"] != "text" for m in messages) or links_of(messages):
        return False
    words = sum(len(m.get("body", "").split()) for m in messages
                if not is_close_marker(m.get("body", "")))
    return words == 0 if kept else words < MIN_WORDS


def next_wait(wait: dict | None, now_ms: int) -> dict:
    """The next back-off after a failed try: doubled, at most the maximum."""
    minutes = min(BACK_OFF_MAX_MINUTES, (wait or {}).get("minutes", BACK_OFF_MINUTES // 2) * 2)
    minutes = max(minutes, BACK_OFF_MINUTES)
    return {"minutes": minutes, "next_try_ms": now_ms + minutes * MINUTE_MS}
