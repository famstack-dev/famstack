"""How much text one Matrix message can carry.

A homeserver refuses an event over 65,536 bytes with `M_TOO_LARGE`. The same
event is refused again at every retry. A bot that posts text from outside
therefore cuts the text first, and treats `MessageTooLarge` as final.

    cut_to_size("Grüße aus Köln", 10)       # "Grüß"
"""

from __future__ import annotations

import json


class MessageTooLarge(Exception):
    """The homeserver refused a message for its size. A retry cannot help."""


def message_size(text: str) -> int:
    """The bytes `text` takes in a message, as `cut_to_size` counts them."""
    return len(json.dumps(text)) - 2      # without the two quotes


def cut_to_size(text: str, limit: int) -> str:
    """The longest start of `text` that takes at most `limit` bytes in a message.

    The size is counted as nio writes JSON into an encrypted message: "ü" takes
    6 bytes there and 2 in UTF-8. The text then fits in both kinds of room.
    Encryption adds a third on top, which the caller's limit has to leave free.
    """
    size = 0
    for index, character in enumerate(text):
        size += message_size(character)
        if size > limit:
            return text[:index]
    return text
