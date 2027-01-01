"""A room's conversation with the agent, kept so the cache survives.

One conversation per room, and one per thread inside it (baibot and Slack's
assistant threads key them the same way). Every message is appended, never
edited. Because of this, each request to the model starts with the bytes of
the one before it. That is what lets the engine serve the history from its cache.

    talk = Conversation.open(records / "conversations", "!kitchen:simpson", "famstack")
    talk.say("Marge", "What's on tomorrow?", context=["Sent Saturday 31 October 2026, 09:00."])
    prompt.request(talk)       # [system, ..., {"role": "user", "content": "Marge: What's on tomorrow?\\n\\n<context>..."}]

Every person's message carries their name, because several people talk in
one room (OpenClaw prefixes the sender's name for the same reason). Some
facts change with each message: the time and the brief about the speaker.
They go into that message, after it, because then nothing earlier moves.

The conversation lives in one JSONL file outside the family memory, in
pi's session format (`familiar.sessions.session_format`). It is the record of
everything said: the file keeps every entry, only the model's view gets
shorter when the history is compacted (`compact`, `familiar.sessions.compaction`).
How people reacted to a turn afterwards is an entry too: a reaction, an
edit, a deletion or a reply. It is a `famstack.feedback` entry in the
conversation that holds the turn (`familiar.sessions.turn_records`).

After a restart, the channel can give a message again whose turn was not
recorded. That message is answered again but not added twice. `say` with
the event id of the last person's message adds nothing
(`Conversation.last_event`).
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Sequence
from pathlib import Path

from .compaction import DIGEST_HEAD, digest, tokens_of, words_of
from .picture_message import is_picture_message, picture_message
from .session_format import (
    file_name,
    from_entry,
    header,
    key_of,
    model_content,
    now_iso,
    now_ms,
    stored_content,
    to_entry,
)
from .prompt import fingerprint

__all__ = ["Conversation"]


class Conversation:
    """The messages of one room or thread, append-only and saved as they come.

    `messages` is what the model sees: the latest compaction's digest, then
    the messages after it. The file holds every entry ever written.

        talk = Conversation.open(Path("/data/agent/conversations"), "!room:home", "famstack")
        talk.say("marge", "What's on tomorrow?", context=["Sent Saturday ..."])
    """

    def __init__(self, path: Path | None, messages: list[dict] | None = None, *,
                 key: str = "", namespace: str = ""):
        self._path = path
        self._key = key
        # The adapter's name: the header keeps the key under it, and the
        # runtime's own entries carry it (`familiar.sessions.session_format`).
        self.namespace = namespace
        self.messages: list[dict] = list(messages or [])
        self._ids: list[str | None] = [None] * len(self.messages)  # entry id per message
        self._last_id: str | None = None
        self._prompt_seen = ""
        self._last_event = ""

    @property
    def key(self) -> str:
        """The conversation's key: its room, or room/thread."""
        return self._key

    @staticmethod
    def path_of(folder: Path, key: str) -> Path:
        """The file that holds the conversation for `key`."""
        return Path(folder) / f"{file_name(key)}.jsonl"

    @classmethod
    def open(cls, folder: Path, key: str, namespace: str) -> "Conversation":
        """The conversation for `key` (a room, or room/thread) from its file in
        `folder`. A new, empty one when it has no file. A file from before
        the session format is renamed and kept beside the new file.
        `namespace` is the adapter's name (`Settings.namespace`)."""
        path = cls.path_of(folder, key)
        talk = cls(path, key=key, namespace=namespace)
        if not path.exists():
            return talk
        lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip()]
        if lines and lines[0].get("type") == "session":
            talk._load(lines[1:])
        else:
            talk._carry_over(lines)
        return talk

    @staticmethod
    def recent(folder: Path, namespace: str, *, within: float, limit: int) -> list[str]:
        """The keys of the conversations written to in the last `within` seconds.

        The most recent comes first, and at most `limit` come back.

        A key is read from its file's header. Thus a file without a header
        is not a conversation. A file from before the session format
        (renamed `*.before-sessions.jsonl`) is not one either.

            Conversation.recent(folder, "famstack", within=3 * 24 * 3600, limit=4)
            # ["!kitchen:simpson", "!kitchen:simpson/$thread-root", "!homer-dm:simpson"]
        """
        now, found = time.time(), []
        for path in Path(folder).glob("*.jsonl"):
            written = path.stat().st_mtime
            if now - written <= within and (key := key_of(path, namespace)):
                found.append((written, key))
        return [key for _, key in sorted(found, reverse=True)[:limit]]

    @staticmethod
    def exists(folder: Path, key: str) -> bool:
        """Whether the agent has a conversation for `key` (a room, or room/thread)."""
        return Conversation.path_of(folder, key).exists()

    def say(self, speaker: str, text: str, *, context: Sequence[str] = (),
            images: Sequence[str] = (), event: str = "") -> dict | None:
        """Add what a person said, with the context of this one message.

        `images` are photos sent with it, as data URLs (`familiar.model.images`):
        they go before the words, as `image_url` blocks. `event` is the
        channel's id of the message: a message whose id is the last person's
        message's is not added again, and None is returned.
        """
        if event and event == self._last_event:
            return None
        content = f"{speaker}: {text.strip()}"
        if context:
            content += "\n\n<context>\n" + "\n".join(context) + "\n</context>"
        details = {"event": event} if event else None
        self._last_event = event
        if images:
            return self.append({"role": "user", "content": [
                *({"type": "image_url", "image_url": {"url": url}} for url in images),
                {"type": "text", "text": content}]}, details=details)
        return self.append({"role": "user", "content": content}, details=details)

    def show(self, picture: str, line: str, *, reminder: str = "") -> dict:
        """Add the picture (a data URL) that the command `line` showed the model.

        It goes after the results of the reply that asked for it. The record
        tells it from a photo that a person sent.
        """
        return self.append(picture_message(picture, line, reminder), injected=f"{self.namespace}.look")

    @staticmethod
    def begins_turn(message: dict) -> bool:
        """Whether a turn begins with `message`. The digest and a command's picture have
        the same role as a person's message, but they begin none."""
        return (message.get("role") == "user" and not is_picture_message(message)
                and not words_of(message["content"]).startswith(DIGEST_HEAD))

    @property
    def last_event(self) -> str:
        """The channel's id of the last person's message added. "" when it had none."""
        return self._last_event

    def append(self, message: dict, *, details: dict | None = None, injected: str = "") -> dict:
        """Add a message that the model will see.

        `details` go to the record only. For a model's message they hold its
        model, usage, stop reason and timing. For a tool's
        result they are `isError`.

        `injected` names what the system put in on a person's side. That is
        a greeting's instruction, a command's output or its picture. It
        becomes pi's `custom_message`, because the record must tell it from
        what someone typed.
        """
        if injected:
            entry = self._write({"type": "custom_message", "customType": injected,
                                 "content": stored_content(message["content"]), "display": False})
        else:
            entry = self._write({"type": "message", "message": to_entry(message, details or {},
                                                                        self._tool_names())})
        self.messages.append(message)
        self._ids.append(entry["id"] if entry else None)
        return message

    def saw(self, system: str, tools: Sequence[dict]) -> None:
        """Record the prompt and tools the model is about to see, when they changed."""
        seen = fingerprint(system, tools)
        if seen == self._prompt_seen:
            return
        self._prompt_seen = seen
        self._write({"type": "message", "message": {
            "role": "system", "content": "", "sections": {"system": system},
            "toolsAdded": list(tools), "timestamp": now_ms()}})

    @property
    def prompt_seen(self) -> str:
        """The fingerprint of the prompt and tools the model last saw here ("" none yet)."""
        return self._prompt_seen

    def note(self, kind: str, data: dict) -> None:
        """A record that is not part of the conversation (pi's custom entry)."""
        self._write({"type": "custom", "customType": kind, "data": data})

    def idle_seconds(self) -> float:
        """How long the room has been quiet, by the last write to its file."""
        if self._path is None or not self._path.exists():
            return 0.0
        return time.time() - self._path.stat().st_mtime

    def tokens(self) -> int:
        """An estimate of what the history costs in the window."""
        return int(sum(tokens_of(m) for m in self.messages))

    def set_aside(self) -> Path | None:
        """Start the conversation afresh. Its file moves aside, where it stays readable.

        The model reads nothing of it from then on. A history that the model
        copies from stops being copied: for example, replies that were
        command lines written as text.

        Nothing is deleted, because the family's data is never removed
        without a person asking. The file moves to
        `<folder>-aside/`, next to the conversations folder, named with the
        time. Neither the agent nor the warm-up looks for conversations
        there. The next write starts a new file.
        Returns where the file went, None when the room had none yet.

            talk = Conversation.open(records / "conversations", "!kitchen:simpson", "famstack")
            talk.set_aside()   # records/conversations-aside/kitchen_simpson.20261102-221500.jsonl
            talk.messages      # []
        """
        moved = None
        if self._path is not None and self._path.exists():
            aside = self._path.parent.with_name(self._path.parent.name + "-aside")
            aside.mkdir(parents=True, exist_ok=True)
            moved = aside / f"{self._path.stem}.{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
            self._path.rename(moved)
        self.messages, self._ids = [], []
        self._last_id, self._prompt_seen, self._last_event = None, "", ""
        return moved

    # ── The file ──────────────────────────────────────────────────────────

    def _write(self, entry: dict) -> dict | None:
        if self._path is None:
            return None
        entry = {"type": entry["type"], "id": uuid.uuid4().hex[:8], "parentId": self._last_id,
                 "timestamp": now_iso(), **{k: v for k, v in entry.items() if k != "type"}}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        new = not self._path.exists()
        with self._path.open("a", encoding="utf-8") as f:
            if new:
                f.write(json.dumps(header(self._key, self.namespace), ensure_ascii=False) + "\n")
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._last_id = entry["id"]
        return entry

    def _load(self, entries: list[dict]) -> None:
        """The model's view from the entries, as pi's context building does it."""
        messages: list[tuple[str, dict]] = []
        for entry in entries:
            self._last_id = entry.get("id", self._last_id)
            if entry.get("type") == "compaction":
                kept = [i for i, (eid, _) in enumerate(messages) if eid == entry["firstKeptEntryId"]]
                messages = [("", {"role": "user", "content": entry["summary"]})] + \
                    (messages[kept[0]:] if kept else [])
            elif entry.get("type") == "custom_message":
                messages.append((entry["id"], {"role": "user", "content": model_content(entry["content"])}))
            elif entry.get("type") == "message":
                pi = entry["message"]
                if pi.get("role") == "system":
                    self._prompt_seen = fingerprint(pi["sections"].get("system", ""),
                                                     pi.get("toolsAdded", []))
                    continue
                if pi.get("role") == "user":
                    self._last_event = pi.get("event", "")
                messages.append((entry["id"], from_entry(pi)))
        self.messages = [m for _, m in messages]
        self._ids = [eid or None for eid, _ in messages]

    def _carry_over(self, messages: list[dict]) -> None:
        """A file from before the session format: keep it, write it anew as entries."""
        assert self._path is not None
        self._path.rename(self._path.with_name(f"{self._path.stem}.before-sessions.jsonl"))
        for message in messages:
            self.append(message)

    def _tool_names(self) -> dict[str, str]:
        return {c["id"]: c["function"]["name"] for m in self.messages
                for c in m.get("tool_calls") or []}

    # ── Compaction by reference ───────────────────────────────────────────

    def compact(self, *, budget_tokens: int, tool: str, keep_turns: int = 4) -> bool:
        """Fold the earlier turns into a digest when the history is over budget.

        The digest is restorable, as Manus puts it. It keeps who asked what
        and what was answered. It also keeps the id and version of each card
        a turn used (`list-groceries@9f8e7d6`), because then any card can be
        read again. What the tools returned is dropped. The last
        `keep_turns` turns stay word for word. The file keeps every entry,
        and the compaction is one more entry (pi's `compaction`, with the
        digest and the first entry kept).

        The digest tells the model how to read a card again with `tool`, the
        command tool (`Settings.tool`).

        Every compaction costs the room its cache once. Because of this, it
        only happens over budget. The caller decides when: the room is idle,
        or the window is about to overflow.
        """
        if self.tokens() <= budget_tokens:
            return False
        starts = [i for i, m in enumerate(self.messages) if self.begins_turn(m)]
        if len(starts) <= keep_turns:
            return False
        cut = starts[-keep_turns]
        before = self.tokens()
        folded = {"role": "user", "content": digest(self.messages[:cut], tool)}
        first_kept = self._ids[cut]
        compaction = self._write({"type": "compaction", "summary": folded["content"],
                                  "firstKeptEntryId": first_kept or "", "tokensBefore": before})
        if compaction and not first_kept:  # nothing kept had an entry: retain none
            compaction["firstKeptEntryId"] = compaction["id"]
        self.messages = [folded, *self.messages[cut:]]
        self._ids = [None, *self._ids[cut:]]
        return True
