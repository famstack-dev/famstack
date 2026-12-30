"""stack memory look <id> [<n>]: the n-th picture of a card, for you to see.

    stack memory look note-7f3a9c21e4        its first photo
    stack memory look document-3f9a0c1b2d 3  page 3 of its document

The pictures of a card are the photos in it, in the order of its text.
A document's card has the pages of the document. `n` counts from 1.
The picture comes after the result.
"""

# The agent's prompt holds the text above. What follows is for the reader of this file.
#
# The output is text, because the agent's path to the host carries nothing else.
# Its first line is the picture: `look-picture: image/jpeg;base64,<bytes>`.
# The agent's engine takes that line off and shows the model the picture
# (`stacklets/agent/familiar/toolbox/pictures.py`). The engine also makes the
# picture smaller, because the host has only the standard library.
# The second line is the card's line, from which the conversation's digest keeps the id and the version.
#
# SAFETY: this command decides who may see a picture, before it reads the media store or asks Paperless.
# The card must be one the audience may read.
# A page is shown only when the archivist filed the card from that document (`Graph.document_of`).
# A media path is read only inside the media store (`media_file`).
#
# Exit codes: 0 shown, 1 no such card or no such picture, 2 usage.

from __future__ import annotations

import base64
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from stack.bot_runner import capture

from ._graph import PICTURE_TYPES, graph_for, media_file, take_audience
from .card import asked_card, no_card

HELP = "Look at a picture of a card: a photo in it, or page <n> of its document"

PICTURE_LINE = "look-picture: "

_ENTRYPOINT = "/stacklets/docs/bot/cli_entrypoint.py"
_LARGEST_MB = 15

NO_PICTURE = "No picture on this card. Use `memory card`."
MISSING = "The picture of this card is missing."
TOO_LARGE = f"The picture of this card is too large, over {_LARGEST_MB} MB."
NO_HISTORY = "The memory's history cannot be read now, so the document stays closed."


@dataclass(frozen=True)
class Picture:
    """One picture of a card: its type, its bytes as base64, and how many the card has."""

    mime: str
    data: str
    count: int


def run(args, stacklet, config):
    args, audience = take_audience(args)
    ref, number = _asked(args)
    if not number:
        print("usage: stack memory look <id> [<n>], where n counts the card's pictures from 1", file=sys.stderr)
        sys.exit(2)
    graph = graph_for(config, audience)
    if graph is None:
        return {"error": "no family memory found; is the memory stacklet installed?"}
    card, said = asked_card(ref, graph, config, audience)
    if card is None:
        print(said or no_card([ref]))
        sys.exit(1)
    picture = _picture(card, number, graph, config)
    if isinstance(picture, str):
        return {"error": picture}
    print(f"{PICTURE_LINE}{picture.mime};base64,{picture.data}")
    print(card.line())
    print(f"Picture {number} of {picture.count}.")
    if said:
        print(f"\n{said}")
    return {"card": card.id, "version": card.version, "picture": number, "pictures": picture.count}


def _asked(args: list[str]) -> tuple[str, int]:
    """The card and the number that the line names. The number is 0 for a line that cannot be read.

    An option is such a line. Without it, picture 1 would answer for `--page 3`.
    """
    ref, number = [*args, "1"][:2] if args else ("", "")
    readable = len(args) <= 2 and not ref.startswith("-") and number.isascii() and number.isdigit()
    return ref, int(number) if readable else 0


def _picture(card, number: int, graph, config) -> Picture | str:
    """Picture `number` of `card`, or the reason there is none."""
    try:
        document = graph.document_of(card)
    except (OSError, subprocess.SubprocessError):
        return NO_HISTORY
    if document is not None:
        return _page(document, number)
    pictures = graph.pictures(card)
    if not pictures:
        return NO_PICTURE
    if number > len(pictures):
        return _only(len(pictures))
    rel = pictures[number - 1]
    file = media_file(Path(config["data_dir"]) / "memory" / "media", rel)
    if file is None:
        return MISSING
    if file.stat().st_size > _LARGEST_MB * 1024 * 1024:
        return TOO_LARGE
    return Picture(PICTURE_TYPES[PurePosixPath(rel).suffix.lower()],
                   base64.b64encode(file.read_bytes()).decode(), len(pictures))


def _page(document: int, number: int) -> Picture | str:
    """Page `number` of the Paperless document, read in the bot runner."""
    _code, answer, reason = capture(_ENTRYPOINT, "page", str(document), str(number))
    try:
        found = json.loads(answer)
    except json.JSONDecodeError:
        return f"The document cannot be read now: {reason or 'the bot runner gave no answer'}"
    if "error" in found:
        return found["error"]
    if "data" not in found:
        return _only(found["page_count"])
    return Picture(found["mime"], found["data"], found["page_count"])


def _only(count: int) -> str:
    return f"This card has {count} picture{'' if count == 1 else 's'}."
