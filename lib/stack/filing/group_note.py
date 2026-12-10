"""stack.filing.group_note: one note made of a person's group of messages.

    parts = [Part("$p1", "image", sent_at="2026-11-20T10:00:00Z", file_data=png,
                  mime="image/png", filename="scraps.png", source_uri="mxc://simpson/p1",
                  kept_media={"name": "scraps.png", "original": "/media/p1.png",
                              "embed": "/media/p1.png"}),
             Part("$l1", "text", text="Lisa wants the blue squares in the middle",
                  sent_at="2026-11-20T10:02:00Z")]
    note = note_of(parts, person="marge", account="@marge:simpson", read_binary=pipeline_reader)
    note.content.text   # "Lisa wants the blue squares in the middle"
    note.words          # "Lisa wants the blue squares in the middle"
    note.sources        # [Source(id="$p1", kind="image", ...), Source(id="$l1", kind="text", ...)]

What is it?
    A room can file what a person sends in one go as one note
    (`stack.message_groups.collector`). This module turns that group into what the
    capture pipeline files: the words the model reads, the pictures it
    sees, and one original per message as the note's sources (ADR-018).
    Each original keeps its own event id, time, kind and archived copy, so
    the note is rebuilt from its messages, as a note of one message is.

Why does each message keep its own original?
    The sources are what a card is rebuilt from. A photo, a voice message
    and a typed line are three things that were sent, each with its own
    time and id. One joined quote would lose which words came with which
    photo, and a correction could no longer name the message it means.

What does it not do?
    No I/O. The caller downloads and archives the uploads first and hands
    their bytes and `kept_media` in. Reading a file's text and its page
    pictures is the capture pipeline's (`read_binary`), because that is
    where a single upload is read too.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Callable

from ..ai.client import LLMImage
from ..cards.sources import Source
from ..message_groups.links import without_links
from ..web import SourceContent
from .capture import Capture, Origin, original_of
from .clean_words import is_cleanable

__all__ = ["GroupNote", "Part", "note_of"]

# Reads one upload: `(content or None, page pictures, card kind)`.
ReadBinary = Callable[..., "tuple[SourceContent | None, list[LLMImage], str]"]


@dataclass(frozen=True)
class Part:
    """One message of a group, ready to file.

    `kind` is `text`, `voice`, `image` or `file`. `text` is the words of a
    text or the transcript of a voice message. An upload carries its bytes
    (`file_data`), its type and name, its `mxc://` address and the copy the
    media archive kept, when it kept one.

        Part("$l1", "text", text="and a yellow border", sent_at="2026-11-20T10:03:00Z")
    """

    event_id: str
    kind: str
    text: str = ""
    sent_at: str = ""
    caption: str = ""
    file_data: bytes | None = None
    mime: str = ""
    filename: str = ""
    source_uri: str | None = None
    kept_media: dict | None = None


@dataclass(frozen=True)
class GroupNote:
    """What the capture pipeline files for a group.

    `content` is what the model reads: every text, transcript, file text
    and caption, in order. `images` are the photos and page pictures.
    `sources` are one original per message. `spoken` says a voice message
    is among them. `clean` says the person's words get a clean version:
    they are not empty and no longer than a single note's (`is_cleanable`),
    whatever else the group holds. `words` is set when the group holds an
    upload: the person's own words (texts, transcripts, the captions of
    photos), "" when it has none, which
    the model tidies, while it sums up `content` as a whole. The text of a
    file is not the person's words, so it is never tidied. A group of
    words alone has no `words`, because its `content` already is them. `own` holds
    `(words, spoken)` per message, without the links a text carries (they
    are bookmarks of their own). The to-dos are decided per message,
    because the blank line that joins two messages in `content` is not a
    pasted paragraph. A message of only a link has no entry.

        GroupNote(content=SourceContent(text="blue squares"), images=[], sources=[...],
                  spoken=False, clean=True, own=[("blue squares", False)], words=None)
    """

    content: SourceContent
    images: list[LLMImage]
    sources: list[Source]
    spoken: bool
    clean: bool
    own: list[tuple[str, bool]]
    words: str | None = None


def note_of(parts: list[Part], *, person: str, account: str,
            read_binary: ReadBinary) -> GroupNote | None:
    """The note of a group's messages, or None when an upload cannot be read.

    `person` is the sender's person id, `account` their chat account.
    `read_binary(file_data=, mime=, filename=, source_uri=)` reads an
    upload as the capture pipeline reads a single one. The order of
    `parts` is the order of the sources and of the words.

        note_of([Part("$l1", "text", text="blue squares")], person="marge",
                account="@marge:simpson", read_binary=reader).clean
        # True
    """
    texts: list[str] = []
    words: list[str] = []
    own: list[tuple[str, bool]] = []
    images: list[LLMImage] = []
    sources: list[Source] = []
    for part in parts:
        content = _read(part, read_binary, images)
        if content is None:
            return None
        if part.kind in ("text", "voice") and (own_words := _own_words(part, content.text)):
            own.append((own_words, part.kind == "voice"))
        texts.extend(t for t in (content.text.strip(), part.caption.strip()) if t)
        words.extend(t for t in (_said(part, content.text), _caption(part)) if t)
        sources.append(_original(part, content, person=person, account=account))
    said = "\n\n".join(words)
    uploaded = any(p.file_data is not None for p in parts)
    return GroupNote(
        content=SourceContent(text="\n\n".join(texts)), images=images, sources=sources,
        spoken=any(p.kind == "voice" for p in parts), clean=is_cleanable(said), own=own,
        words=said if uploaded else None,
    )


# ── One message ─────────────────────────────────────────────────────────


def _said(part: Part, text: str) -> str:
    """What the person said in a message: the text or transcript of a text or voice message, else nothing.

    The text of an upload is what a file holds, not what the person wrote."""
    return text.strip() if part.kind in ("text", "voice") else ""


def _caption(part: Part) -> str:
    """The caption the person wrote, else nothing for a file.

    A file's caption is kept in one quote with the file's text, and a
    refile cannot tell the two apart. So it is read with the file, in the
    summary of the whole group, and is never tidied as the person's words."""
    return "" if part.kind == "file" else part.caption.strip()


def _own_words(part: Part, text: str) -> str:
    """The words a text or voice message adds to the person's own words, line breaks kept.

    A typed link is left out: it is filed as a bookmark of its own, and a
    link among the own words would count the whole note as copied text,
    with no to-dos (`in_own_words`)."""
    return without_links(text) if part.kind == "text" else text.strip()


def _read(part: Part, read_binary: ReadBinary,
          images: list[LLMImage]) -> SourceContent | None:
    """A message's words; an upload's pictures go to `images`."""
    if part.file_data is None:
        return SourceContent(text=part.text)
    content, pictures, _kind = read_binary(
        file_data=part.file_data, mime=part.mime, filename=part.filename,
        source_uri=part.source_uri)
    if content is None:
        return None
    images.extend(pictures)
    return content


def _original(part: Part, content: SourceContent, *, person: str, account: str) -> Source:
    """The message's original: its id, time, kind, words and archived copy."""
    media_hash = (f"sha256:{hashlib.sha256(part.file_data).hexdigest()}"
                  if part.file_data is not None else "")
    origin = Origin(channel="chat", person=person, account=account,
                    capture_id=part.event_id, sent_at=part.sent_at)
    return original_of(Capture(
        kind="note", content=content, origin=origin, source_kind=part.kind,
        kept_media=part.kept_media, caption=part.caption, media_hash=media_hash))
