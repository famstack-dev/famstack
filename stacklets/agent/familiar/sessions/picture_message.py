"""The message that shows the model a command's picture, and how to tell it from a person's.

The AI server drops a picture inside a tool result without an error. The
picture therefore goes into a message of its own after the tool results. That
message has the role `user`, but no person sent it:

    {"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}},
        {"type": "text", "text": "[Picture from `memory look note-7f3a9c21e4 2`. ..."}]}

The label says so to the model. It is also the message's mark. A reader of the
history (`is_picture_message`) needs one that is still there after a reload,
and the model's server takes no other field. A person's words never start with
the label, because their name comes first (`Conversation.say`).
"""

from __future__ import annotations

__all__ = ["is_picture_message", "picture_message"]

_HEAD = "[Picture from `"


def picture_message(url: str, line: str, reminder: str = "") -> dict:
    """The message with the picture `url` that the command `line` showed.

    `reminder` names the answer's language (`Turn.reminder`), because these
    are the last words that the model reads.
    """
    label = f"{_HEAD}{line}`. This is the command's result. No person sent it.]{reminder}"
    return {"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}},
                                        {"type": "text", "text": label}]}


def is_picture_message(message: dict) -> bool:
    """Whether `message` is a command's picture, not something a person said.

    >>> is_picture_message(picture_message("data:image/jpeg;base64,...", "memory look note-1"))
    True
    >>> is_picture_message({"role": "user", "content": "Marge: Hello"})
    False
    """
    content = message.get("content")
    return message.get("role") == "user" and isinstance(content, list) and any(
        block.get("text", "").startswith(_HEAD) for block in content)
