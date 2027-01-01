"""The picture a command shows the model: taken off its output, made small, or replaced by a note.

A command that the table marks `picture = true` can print a picture as its first line:

    look-picture: image/jpeg;base64,/9j/4AAQ...
    note-7f3a9c21e4  note  2026-10-02  The kitchen  @a1b2c3d  links 2
    Picture 1 of 3.

`taken` splits that output into the words and the picture. The words are the
tool's result. The picture goes into a message of its own (`Conversation.show`).
No base64 stays in the words, because they reach the chat and the records too.

A model that cannot see gets a note in the picture's place. Without it, the
model invents what the picture shows.

    text, picture = await taken(output, "memory look note-7f3a9c21e4", sees)
    picture.url        # "data:image/jpeg;base64,..."
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..model import as_data_url

if TYPE_CHECKING:
    from ..kernel import Turn

__all__ = ["Picture", "TOO_MANY", "claim_look", "taken"]

_log = logging.getLogger("agent.tools")

# A picture costs up to 1,500 tokens of a 32k window. It stays in the history.
MOST_LOOKS = 3
TOO_MANY = f"I looked at {MOST_LOOKS} pictures already. Ask again."

# What the model reads in place of a picture it cannot have.
UNSEEN = "[The picture is not here: the model I run on cannot see images. Say so.]"
UNREADABLE = "[The picture is not here: its file is in a format I cannot open. Say so.]"

_LINE = "look-picture: "


@dataclass(frozen=True)
class Picture:
    """A picture for the model: its data URL, and the command line that showed it."""

    url: str
    line: str


def claim_look(turn: Turn, line: str) -> bool:
    """Whether `turn` may look once more. It counts the look, also one that then shows nothing.

    Call it before the first await, because the reads of one reply run at the same time.
    """
    if len(turn.looks) >= MOST_LOOKS:
        return False
    turn.looks.append(line)
    return True


async def taken(output: str, line: str,
                sees: Callable[[], Awaitable[bool]] | None) -> tuple[str, Picture | None]:
    """The words of `output` and the picture in its first line. None stands for no picture.

    `sees` tells whether the model sees pictures. Without it, the model gets the note.
    """
    first, _, words = output.partition("\n")
    if not first.startswith(_LINE):
        return output, None
    if not sees or not await sees():
        return f"{UNSEEN}\n{words}", None
    try:
        url = as_data_url(base64.b64decode(first.partition(";base64,")[2]))
    except Exception as e:  # a format the library cannot open (HEIC), or a broken file
        _log.warning("the picture of %r was not read: %s", line, e)
        return f"{UNREADABLE}\n{words}", None
    return words, Picture(url, line)
