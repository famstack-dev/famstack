"""stack.matrix.messages: what a bot reads out of one Matrix message event.

    held_message(event, content, kind="image")   # the record a collector holds
    replaced_words(content)                      # ("$l1", "green") for an edit
    posted_for(events, ["$a", "$b"])             # a notice for these ids is there
    strip_reply_fallback("> <@marge> hi\n\nyes") # "yes"

What is it?
    The few reads of a Matrix event that code outside a bot needs: the
    record of one message that waits in a group, the new words of an edit,
    whether a bot's own notice for some messages is in the room already,
    and a reply's words without the quoted fallback. Each takes the event
    or its content and returns plain data, so the code that holds or files
    messages never handles a Matrix object.

Why is a reply's fallback cut off?
    A client that sends a reply puts the quoted message in front of the
    reply's words ("> <@homer:simpson> first line", a blank line, then the
    reply). Only the words after it are the person's. A quote reply "--"
    must still end a group.

What does it not do?
    No I/O and no matrix-nio import: an event is read through its
    attributes (`event_id`, `sender`, `server_timestamp`, `body`, `source`),
    so a test passes a plain object.
"""

from __future__ import annotations

from typing import Iterable

from ..message_groups.held import HeldMessage

__all__ = ["guess_mime", "held_message", "posted_for", "replaced_words", "strip_reply_fallback"]


_MIME_BY_EXT = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "png": "image/png",
    "heic": "image/heic", "heif": "image/heif",
    "webp": "image/webp",
    "tiff": "image/tiff", "tif": "image/tiff",
    "md": "text/markdown", "markdown": "text/markdown",
    "txt": "text/plain",
    # Voice messages: Element and most Matrix clients upload Opus-in-OGG
    # for the in-app voice recorder; mp3 / m4a / wav cover files attached
    # from elsewhere. Element X uses .ogg specifically.
    "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4", "mp4a": "audio/mp4",
    "wav": "audio/wav",
    "webm": "audio/webm",
}


def guess_mime(filename: str, msgtype: str) -> str:
    """Best-effort MIME from filename extension, with msgtype as a
    fallback ("m.image" → image/jpeg). Used when the upload event
    omits `content.info.mimetype`, which happens on some clients.

        >>> guess_mime("Zeugnis.pdf", "m.file")
        'application/pdf'
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in _MIME_BY_EXT:
        return _MIME_BY_EXT[ext]
    if msgtype == "m.image":
        return "image/jpeg"
    return "application/octet-stream"


def held_message(event, content: dict, *, kind: str, caption: str = "") -> HeldMessage:
    """The record a collector holds of one Matrix message.

    `kind` is `text`, `voice`, `image` or `file`. The body is the words
    without a reply's quoted fallback, so a quote reply "--" is a marker.
    An upload keeps its address, type (guessed from its name when the
    client sent none) and name, because it is downloaded only when it is
    filed. The collector sets `sign` on the first
    message of a group that waits for its window.

        held_message(event, {"msgtype": "m.text", "body": "> <@marge> hi\\n\\n--"}, kind="text")
        # HeldMessage("$end", "@marge:simpson", 1700000240000, "text", "--")
    """
    upload = {}
    if kind in ("image", "file"):
        upload = {"url": content.get("url", ""),
                  "filename": content.get("filename") or content.get("body") or "document"}
        upload["mime"] = ((content.get("info") or {}).get("mimetype")
                          or guess_mime(upload["filename"], content.get("msgtype", "")))
    return HeldMessage(event.event_id, event.sender,
                       int(getattr(event, "server_timestamp", 0) or 0), kind,
                       strip_reply_fallback(getattr(event, "body", "") or "").strip(),
                       caption, **upload)


def replaced_words(content: dict) -> tuple[str, str] | None:
    """`(target event id, new words)` of an edit (`m.replace`), else None.

        replaced_words({"m.new_content": {"body": "green"},
                        "m.relates_to": {"rel_type": "m.replace", "event_id": "$l1"}})
        # ("$l1", "green")
    """
    relates = content.get("m.relates_to") or {}
    if relates.get("rel_type") != "m.replace" or not relates.get("event_id"):
        return None
    new = content.get("m.new_content") or {}
    return relates["event_id"], str(new.get("body") or "").strip()


def posted_for(events: Iterable, event_ids: list[str]) -> bool:
    """Whether one of the bot's own `events` is the notice of these messages.

    An event is that notice when the `dev.famstack.event` in its content
    lists exactly these ids. Events without one, and the notices of other
    entries, do not count."""
    wanted = list(event_ids)
    for event in events:
        content = (getattr(event, "source", None) or {}).get("content") or {}
        data = (content.get("dev.famstack.event") or {}).get("data") or {}
        if data.get("event_ids") == wanted:
            return True
    return False


def strip_reply_fallback(body: str) -> str:
    """Drop Matrix's reply-quote fallback from a message body.

    A reply in most clients arrives as:

        > <@homer:test.local> first line of the quoted message
        > second line of the quoted message

        the user's actual reply

    The leading ``>`` block is the fallback Matrix adds, so clients
    without rich replies still show the context. Only the text after the
    first blank line that follows the quoted block is the person's.

    >>> strip_reply_fallback("> <@homer:test.local> first line\\n> second line\\n\\nthe user's reply")
    "the user's reply"
    >>> strip_reply_fallback("just regular text, no reply")
    'just regular text, no reply'
    >>> strip_reply_fallback("> quoted line\\n\\n")
    ''
    >>> strip_reply_fallback("")
    ''
    >>> strip_reply_fallback("> line 1\\n> line 2\\n> line 3")
    ''
    """
    lines = body.split("\n")
    idx = 0
    while idx < len(lines) and lines[idx].startswith(">"):
        idx += 1
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    return "\n".join(lines[idx:]).strip()
