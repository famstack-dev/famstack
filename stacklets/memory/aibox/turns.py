"""turns: what a box's AI is told, as one conversation.

    kept = Kept(text="...", entries=[fp1, fp2], instructions=digest, messages=[...])
    plan(kept, entries, instructions_digest)    # Nothing() | Append([new entries]) | Fresh()
    fresh_messages(system, entries)      # system + one user message with every entry
    appended_messages(kept.messages, kept.text, new)

The conversation is the box's memory of what it wrote: the instructions,
the entries as one message, the text it answered, then one message for
the entries recorded since, and its next answer. Only appending keeps the
text steady, so an entry that changes or goes away (it is in the earlier
turns) and new instructions start the conversation again. Pure: no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..bot.diary.entries import Entry
from ..bot.diary.pages import month_digest

__all__ = ["Kept", "Nothing", "Append", "Fresh", "plan", "fingerprint", "fresh_messages",
           "appended_messages"]

# What a recording's entry says when it has no words.
_KIND_ONLY = {"image": "(a photo)", "video": "(a video)", "file": "(a file)", "voice": "(a recording)"}


@dataclass
class Kept:
    """What the store keeps of one box: its text, the day it was written, the
    fingerprints of the entries in the conversation (in date order), the
    instructions' digest and the conversation's messages."""

    text: str
    written: str = ""
    entries: list[str] = field(default_factory=list)
    instructions: str = ""
    messages: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Nothing:
    """No new entry since the text: no call."""


@dataclass(frozen=True)
class Append:
    """Entries recorded since the text: one more turn with only these."""

    new: list[Entry]


@dataclass(frozen=True)
class Fresh:
    """A new conversation from every entry."""


def fingerprint(entry: Entry) -> str:
    """What an entry says, as the month's digest reads it, for this entry alone."""
    return month_digest([entry])


def plan(kept: Kept | None, entries: list[Entry], instructions_digest: str) -> Nothing | Append | Fresh:
    """What the writer does for a box with `entries` now, when `kept` is what it wrote.

    Everything in the conversation must still be there unchanged and the
    instructions (their digest) the same, or it starts again; entries beyond it are one more turn.
    """
    if kept is None or not kept.messages or kept.instructions != instructions_digest:
        return Fresh()
    now = {fingerprint(e): e for e in entries}
    if not set(kept.entries) <= set(now):
        return Fresh()
    new = [e for fp, e in now.items() if fp not in set(kept.entries)]
    return Append(new) if new else Nothing()


def fresh_messages(system: str, entries: list[Entry]) -> list[dict]:
    """The conversation's start: the instructions and the entries as quoted."""
    return [{"role": "system", "content": system},
            {"role": "user", "content": "Entries:\n" + evidence(entries)}]


def appended_messages(messages: list[dict], answer: str, new: list[Entry]) -> list[dict]:
    """`messages` after its last answer `answer`, with one turn for the entries `new`."""
    return [*messages, {"role": "assistant", "content": answer},
            {"role": "user", "content": "Entries recorded since. Write the paragraph again "
                                        "for the whole month, with them:\n" + evidence(new)}]


def evidence(entries: list[Entry]) -> str:
    """Entries as the AI reads them, one line each: when, who and what they said.

    Each line names who recorded it and when, because attribution is what a
    model gets wrong. The addressee is left out: it is a model's reading, and
    reading it again would compound a wrong guess.
    """
    lines = []
    for entry in sorted(entries, key=lambda e: (e.on, e.at)):
        when = "date unknown" if entry.confidence == "uncertain" else entry.on.strftime("%-d %B")
        who = entry.sender.title()
        if entry.kind == "voice" and entry.mode == "dialogue":
            role = f"{who} recorded a conversation (who said which line is unknown)"
        elif entry.kind == "voice":
            role = f"{who} spoke"
        else:
            role = who
        body = entry.body.strip() or _KIND_ONLY.get(entry.kind, "(an entry)")
        for sender, text in entry.comments:
            body += f"\n  {sender.title()} replied: {text.strip()}"
        lines.append(f"- [{when}] {role}: {body}")
    return "\n".join(lines)


def prose(text: str) -> str:
    """The model's answer as one paragraph, or "" when it is a heading or a list."""
    cleaned = " ".join(text.strip().split())
    return "" if not cleaned or re.match(r"[#*-]", cleaned) else cleaned
