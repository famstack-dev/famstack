"""The source message: one event that people read and bots file from.

A bot that brings an email or other content into a room posts it once. People
read the rendered text. The archivist reads the block under `SOURCE_KEY`, which
holds the original text. `MicroBot.post_source_message` sends what
`source_content` builds, and `posted_event_id` reads the answer.
"""

from __future__ import annotations

from stack.matrix.event_size import MessageTooLarge
from stack.matrix.html import matrix_html

# The original text and its fields, as they came and before any classification.
# What a filing made of it is `dev.famstack.event`, on another message.
SOURCE_KEY = "dev.famstack.source"


def source_content(
    *, body: str, source: str, raw_content: str, fields: dict | None,
    thread_root_event_id: str | None,
) -> dict:
    """The event's content. With a root, it is a reply in that thread.

    The reply fallback shows it in context in clients without threads.
    """
    content: dict = {
        "msgtype": "m.text",
        "body": body,
        "format": "org.matrix.custom.html",
        "formatted_body": matrix_html(body),
        SOURCE_KEY: {"source": source, "raw_content": raw_content, **(fields or {})},
    }
    if thread_root_event_id:
        content["m.relates_to"] = {
            "rel_type": "m.thread",
            "event_id": thread_root_event_id,
            "is_falling_back": True,
            "m.in_reply_to": {"event_id": thread_root_event_id},
        }
    return content


def posted_event_id(answer) -> str | None:
    """The new event's id from the homeserver's answer, or None when refused.

    Raises `MessageTooLarge` for a refusal by size, because a retry cannot
    succeed. nio returns a refusal as an answer and does not raise it.
    """
    if getattr(answer, "status_code", None) == "M_TOO_LARGE":
        raise MessageTooLarge(str(answer))
    return getattr(answer, "event_id", None)
