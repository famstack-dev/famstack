"""Compaction's digest: the earlier turns of a conversation, in short.

A conversation's history grows with every turn, and the window is 32k
tokens. Over its budget, `Conversation.compact` folds the earlier turns
into one digest and keeps the last turns word for word. The digest is
restorable, as Manus puts it. It keeps who asked what and what was
answered. It also keeps the id and version of each card a turn used
(`list-groceries@9f8e7d6`), because then any card can be read again.

What the tools returned is dropped, and a command's picture with it. The
reasoning and the markup a stored reply can hold are dropped too
(`familiar.model.answer_in`).

    digest(messages, "stack")
    # [Earlier in this room, in short. Open any card again with `stack memory card <id>`; ...]
    # - Marge asked: What's on the shopping list?
    #   I answered: Milk and eggs.
    #   Cards: list-groceries@9f8e7d6

The token estimate is deliberately pessimistic. Because of this, a
conversation is compacted a little early rather than overflowing the window.
"""

from __future__ import annotations

import json
import re

from ..model import answer_in
from .picture_message import is_picture_message

__all__ = ["CHARS_PER_TOKEN", "DIGEST_HEAD", "IMAGE_TOKENS", "digest", "tokens_of", "words_of"]

# Rough and deliberately pessimistic: Qwen's tokenizer averaged ~3.9
# characters per token on our German and English prompts.
CHARS_PER_TOKEN = 3.5
# What one photo costs, roughly: a picture of 1280 pixels read in 28-pixel patches.
IMAGE_TOKENS = 1500

DIGEST_HEAD = "[Earlier in this room, in short."

def tokens_of(message: dict) -> float:
    """A message's tokens, roughly. A photo counts by what it costs, not by its base64.

    >>> round(tokens_of({"role": "user", "content": "Marge: Hello"}))
    12
    """
    content = message.get("content")
    photos = [b for b in content if b.get("type") == "image_url"] if isinstance(content, list) else []
    if photos:
        message = {**message, "content": [b for b in content if b.get("type") != "image_url"]}
    return len(json.dumps(message, ensure_ascii=False)) / CHARS_PER_TOKEN + IMAGE_TOKENS * len(photos)


def digest(messages: list[dict], tool: str) -> str:
    """The earlier turns as lines: asked, answered, cards used.

    The head says how to read a card again with `tool`, the command tool.

        digest([{"role": "user", "content": "Marge: Hello"},
                {"role": "assistant", "content": "Hello Marge."}], "stack")
        # "[Earlier in this room, ...]\\n- Marge asked: Hello\\n  I answered: Hello Marge."
    """
    lines = [DIGEST_HEAD + f" Open any card again with `{tool} memory card <id>`; "
             "a version after @ that differs from the card's now means it changed.]"]
    turn: list[str] = []
    cards: list[str] = []
    answer = ""

    def close():
        if turn:
            lines.append("- " + turn[0])
            if answer:
                lines.append(f"  I answered: {answer}")
            if cards:
                lines.append("  Cards: " + ", ".join(dict.fromkeys(cards)))

    for m in messages:
        if is_picture_message(m):  # part of the tool's result before it
            continue
        if m["role"] == "user":
            content = words_of(m["content"])
            if content.startswith(DIGEST_HEAD):
                lines += content.splitlines()[1:]
                continue
            close()
            said = content.split("\n\n<context>")[0]
            speaker, _, text = said.partition(": ")
            turn, cards, answer = [f"{speaker} asked: {text}"], [], ""
        elif m["role"] == "tool":
            cards += [f"{cid}@{sha}" for cid, sha in _CARD_LINE.findall(m.get("content", ""))]
        elif m["role"] == "assistant" and m.get("content"):
            answer = answer_in(m["content"])
    close()
    return "\n".join(lines)


# ── Reading the turns ─────────────────────────────────────────────────────

# A card line as `stack memory find`, `card` and `links` print it:
# "<id>  <type>  <date>  <title>  @<version>  links <n>". The id is the
# card's own (`note-7f3a9c21e4`), or `kind/value` for a card without one yet.
_CARD_LINE = re.compile(r"^(?:\d+  \S+(?: \S+)?  )?(\w+/\S+|[a-z]+-[a-z0-9][a-z0-9._-]*)"
                        r"  \S+  \S+  .*?  @([0-9a-f]{7,})", re.M)


def words_of(content) -> str:
    """The words of a message's content, a string or blocks.

    A photo reads as `[photo]`.

        >>> words_of("Marge: Hello")
        'Marge: Hello'
        >>> words_of([{"type": "text", "text": "Marge: What is this?"},
        ...           {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}])
        'Marge: What is this? [photo]'
    """
    if isinstance(content, str):
        return content
    photos = sum(1 for b in content if b.get("type") == "image_url")
    words = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    return words + (" [photo]" * photos)
