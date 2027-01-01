"""pi's session format: how a conversation is kept on disk, one JSONL file each.

familiar keeps every conversation in pi's session format (version 3,
`docs/session-format.md` in pi): a header, then entries with an id, a
parent and a time.

It is the record of everything said. It is kept to tune the agent on real
use. Later, it is also for training a model of its own. Every model
message names its model, its tokens and its time. The prompt and tools the
model saw are recorded when they change.

Turns the model did not write (a direct command, a recognizer, a courtesy)
carry the adapter's name as their provider. The adapter gives that name (`Settings.namespace`, `famstack`
in famstack). The header keeps the conversation under it, and the
runtime's own entries carry it in their type (`famstack.turn`).

    header("!kitchen:simpson", "famstack")
    # {"type": "session", "version": 3, "id": "...", "famstack": {"conversation": "!kitchen:simpson"}, ...}
    entry = to_entry({"role": "user", "content": "Marge: What's on?"}, {}, {})
    from_entry(entry)        # the message again, as the model sees it

The model's view and the record are two shapes of one message: the model
sees OpenAI chat messages, pi stores typed blocks. `to_entry` and
`from_entry` are each other's inverse. Because of this, a conversation
opened from its file sends the engine the same bytes as before. The
engine's cache holds (a tool call's arguments are kept as the model wrote
them).
`Conversation` (`familiar.sessions.conversation`) writes and reads the file.
This module only knows its shape.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

__all__ = ["SESSION_VERSION", "conversation_of", "file_name", "from_entry", "header", "key_of",
           "model_content", "now_iso", "now_ms", "read_file", "stored_content", "to_entry", "usage_record"]

SESSION_VERSION = 3


def header(key: str, namespace: str) -> dict:
    """The first line of a conversation's file: the session, and which conversation.

        header("!kitchen:simpson", "famstack")["famstack"]    # {"conversation": "!kitchen:simpson"}
    """
    return {"type": "session", "version": SESSION_VERSION, "id": str(uuid.uuid4()),
            "timestamp": now_iso(), "cwd": "", namespace: {"conversation": key}}




def to_entry(message: dict, details: dict, tool_names: dict[str, str]) -> dict:
    """A message as the model sees it, as pi stores it: no part of it lost.

    `details` go to the record only. A model's message has the model, the
    usage, the stop reason and the timing. A tool's result has `isError`. `tool_names` names the tool of each call id, for a
    tool's result.

        to_entry({"role": "user", "content": "Marge: Hello"}, {}, {})
        # {"role": "user", "content": "Marge: Hello", "timestamp": 1793450603000}
    """
    role, now = message["role"], now_ms()
    if role == "tool":
        return {"role": "toolResult", "toolCallId": message["tool_call_id"],
                "toolName": tool_names.get(message["tool_call_id"], ""),
                "content": [{"type": "text", "text": message.get("content") or ""}],
                "isError": bool(details.get("isError")), "timestamp": now}
    if role == "assistant":
        return _assistant_entry(message, details, now)
    entry = {"role": role, "content": stored_content(message.get("content", "")), "timestamp": now}
    if details.get("event"):  # the channel's id of a person's message
        entry["event"] = details["event"]
    return entry




def from_entry(pi: dict) -> dict:
    """The message the model sees from what pi stores: the inverse of `to_entry`.

        from_entry({"role": "user", "content": "Marge: Hello", "timestamp": 1})
        # {"role": "user", "content": "Marge: Hello"}
    """
    if pi["role"] == "toolResult":
        text = "".join(b.get("text", "") for b in pi.get("content") or [] if b.get("type") == "text")
        return {"role": "tool", "tool_call_id": pi["toolCallId"], "content": text}
    if pi["role"] == "assistant":
        blocks = pi.get("content") or []
        message: dict = {"role": "assistant",
                         "content": "".join(b["text"] for b in blocks if b.get("type") == "text")}
        calls = [{"id": b["id"], "type": "function",
                  "function": {"name": b["name"],
                               "arguments": b.get("rawArguments", json.dumps(b.get("arguments", {})))}}
                 for b in blocks if b.get("type") == "toolCall"]
        if calls:
            message["tool_calls"] = calls
        return message
    return {"role": pi["role"], "content": model_content(pi.get("content", ""))}


def stored_content(content: str | list[dict]) -> str | list[dict]:
    """A message's content as pi stores it: text as it is, a picture as pi's image block."""
    return [_pi_block(b) for b in content] if isinstance(content, list) else content


def model_content(content: str | list[dict]) -> str | list[dict]:
    """The content the model sees from what pi stores: the inverse of `stored_content`."""
    return [_openai_block(b) for b in content] if isinstance(content, list) else content




def usage_record(usage) -> dict:
    """A model call's tokens as pi records them.

        usage_record(Usage(prompt_tokens=17_400, cached_tokens=17_000, completion_tokens=12))
        # {"input": 400, "output": 12, "cacheRead": 17000, "cacheWrite": 0, "totalTokens": 17412, ...}
    """
    uncached = max(usage.prompt_tokens - usage.cached_tokens, 0)
    return {"input": uncached, "output": usage.completion_tokens,
            "cacheRead": usage.cached_tokens, "cacheWrite": 0,
            "totalTokens": usage.prompt_tokens + usage.completion_tokens,
            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}}




def file_name(key: str) -> str:
    """A room id or `room/thread` as a file name, without its suffix.

    >>> file_name("!abc:home")
    'abc_home'
    """
    return "".join(ch if ch.isalnum() else "_" for ch in key).strip("_")




def key_of(path: Path, namespace: str) -> str:
    """The conversation key in a file's session header, or "" for a file without one.

        key_of(Path("conversations/UAFrMyknmayRkDvBjI_simpson.jsonl"), "famstack")
        # "!UAFrMyknmayRkDvBjI:simpson"
    """
    try:
        with path.open(encoding="utf-8") as f:
            header = json.loads(f.readline() or "{}")
    except (OSError, ValueError):
        return ""
    if header.get("type") != "session":
        return ""
    return conversation_of(header, namespace)


def conversation_of(header: dict, namespace: str) -> str:
    """The conversation key a session header keeps under `namespace`, or "".

    >>> conversation_of({"type": "session", "famstack": {"conversation": "!k:home"}}, "famstack")
    '!k:home'
    """
    return (header.get(namespace) or {}).get("conversation", "")


def read_file(path: Path) -> tuple[dict, list[dict]]:
    """(header, entries) of a conversation's file.

        head, entries = read_file(Path("conversations/kitchen_simpson.jsonl"))
    """
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    return (lines[0], lines[1:]) if lines else ({}, [])




def now_iso() -> str:
    """Now in UTC, as pi writes an entry's time.

        now_iso()     # "2026-10-31T12:43:23.693Z"
    """
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def now_ms() -> int:
    """Now in milliseconds since the epoch, as pi writes a message's time.

        now_ms()      # 1793450603693
    """
    return int(time.time() * 1000)




# ── Blocks: a photo as pi stores it ──────────────────────────────────────

_STOP = {"stop": "stop", "tool_calls": "toolUse", "length": "length"}


def _assistant_entry(message: dict, details: dict, now: int) -> dict:
    """Convert an assistant message with optional tool calls into a pi entry."""
    blocks = [{"type": "text", "text": message["content"]}] if message.get("content") else []
    for call in message.get("tool_calls") or []:
        raw = call["function"]["arguments"]
        try:
            arguments = json.loads(raw)
        except ValueError:
            arguments = {}
        # The model's own text of the arguments: the next request must send it again
        # byte for byte, or the engine's cache stops there.
        blocks.append({"type": "toolCall", "id": call["id"], "name": call["function"]["name"],
                       "arguments": arguments, "rawArguments": raw})
    pi = {"role": "assistant", "content": blocks, "api": "openai-completions",
          "provider": details.get("provider", ""), "model": details.get("model", ""),
          "stopReason": _STOP.get(details.get("finish", ""), "stop"), "timestamp": now}
    if "usage" in details:
        pi["usage"] = details["usage"]
    if "timing" in details:
        pi["timing"] = details["timing"]
    return pi


def _pi_block(block: dict) -> dict:
    """An `image_url` block with a data URL as pi stores an image; text as it is."""
    url = (block.get("image_url") or {}).get("url", "")
    if block.get("type") != "image_url" or not url.startswith("data:"):
        return block
    head, _, data = url.partition(",")
    return {"type": "image", "data": data, "mimeType": head.removeprefix("data:").split(";")[0]}




def _openai_block(block: dict) -> dict:
    """The inverse of `_pi_block`."""
    if block.get("type") != "image":
        return block
    return {"type": "image_url",
            "image_url": {"url": f"data:{block['mimeType']};base64,{block['data']}"}}
