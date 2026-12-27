"""Assemble a compact, per-turn "family briefing" from the family memory.

This is the *content* half of the runtime-context shim (see README.md).
Given an inbound message, it writes a few short lines for the agent.
They say WHO it is speaking with.
When the room maps to a known topic, they also say WHAT that topic is.
A family room holds several people, and nanobot's USER.md knows only one.
With these lines, Homer's turn is primed with Homer and Marge's with Marge.

    brief_lines(msg)          read with `stack memory` commands, for the room's people

familiar has a brief of its own (`stacklets/agent/bot/room_brief.py`).
No part of the memory is mounted into nanobot's container.
Its file tools and exec would read every file there, around every audience rule.
`brief_lines` therefore reads through `room_reads.RoomReads`: the speaker's card, the topic and its lists.
It gets each of them only as the room's people may all read it.

Design constraints that shaped this:
- **Compact.** These lines are recomputed on every turn. They sit past the
  KV-cache boundary, because they vary per speaker. Keep them to ~150 tokens:
  short summaries plus pointers, never full pages. The agent reads the full
  page through its memory tools only if it needs depth.
- **Pointers, not dumps.** We hand it the essence + where to read more, not
  the whole profile.
- **Read-only, best-effort.** Never raise: a missing page or an unmapped room
  just yields fewer lines. A briefing is an optimisation, not a dependency.
"""

from __future__ import annotations

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from turn import person_of

# Strip footnote/citation markers the curator leaves in generated pages, e.g.
# "Safety Inspector [8]" -> "Safety Inspector". They are noise in a briefing.
_CITE = re.compile(r"\s*\[\d+(?:,\s*\d+)*\]")


def _essence(txt: str, maxwords: int = 32) -> str:
    """A one-line essence of a person's page text: its tagline plus the 'About' opener."""
    if txt.startswith("---"):  # drop YAML frontmatter
        txt = txt.split("---", 2)[-1]
    txt = txt.replace("<!-- begin: generated -->", "")
    tag, about = "", ""
    lines = txt.splitlines()
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(">") and not tag:
            tag = s.lstrip("> ").strip()
        if s.lower().startswith("## about"):
            for nxt in lines[i + 1:]:
                if nxt.strip():
                    about = nxt.strip()
                    break
            break
    out = _CITE.sub("", (tag + " " + about).strip())
    words = out.split()
    return " ".join(words[:maxwords]) + ("..." if len(words) > maxwords else "")


# The archivist binds a room named "Thema: <Name>" or "Topic: <Name>" to the
# topic it derives from the name (stacklets/docs/bot/topic_rooms.py). This
# container cannot import that module. The rule is therefore restated here, and
# a unit test holds the two to the same answers. A room renamed after it was
# bound keeps its first slug. A name cannot tell that, and the room is missed.
_TOPIC_ROOM = re.compile(r"^\s*(?:thema|topic)\s*:\s*(?P<body>\S.*?)\s*$", re.IGNORECASE)
_MAX_SLUG_CHARS = 40


def topic_slug(display: str) -> str:
    """The slug the archivist gives a topic room named `display`: `Einkäufe` → `einkaufe`."""
    folded = unicodedata.normalize("NFKD", display)
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()
    folded = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(folded) > _MAX_SLUG_CHARS:
        folded = folded[:_MAX_SLUG_CHARS]
        if (cut := folded.rfind("-")) > 0:
            folded = folded[:cut]
        folded = folded.strip("-")
    return folded


def _slug_candidates(raw: str) -> list[str]:
    """The topic slugs a room label could stand for, the archivist's first.

    Besides `Thema: …` and `Topic: …`, a label can be a room's alias
    (`#topic-camping`) or a bot-runner room's name (`Camping Room`).
    """
    label = str(raw).strip()
    candidates = []
    if room := _TOPIC_ROOM.match(label):
        candidates.append(topic_slug(room["body"]))
    alias = re.sub(r"^topic[-\s]+", "", label.lstrip("#").strip(), flags=re.I)
    candidates.append(topic_slug(re.sub(r"\s+Room$", "", alias, flags=re.I)))
    return [c for c in dict.fromkeys(candidates) if c]


def when_sent(now: datetime) -> str:
    """When this message was sent, in the household's clock.

    nanobot 0.3 states no date or time anywhere in the prompt, so without
    this line "by Friday" or "tomorrow" cannot become a date. The block it
    sits in stays with its message in the history, which also dates every
    earlier message for "what did we say yesterday".
    """
    return f"Sent {now:%A, %Y-%m-%d %H:%M} ({now.tzname()})."


def this_room(msg) -> str:
    """The room this message came from, as its Matrix id, or "" when it has none.

    nanobot names no room anywhere in the prompt, and its `my` tool, which
    would, is off. A reminder is a message sent later into this room
    (`skills/reminders`), so the model reads the id from this line.

        this_room(msg)  # "This room: !UAFrMyKitchen:simpson."
    """
    room = str(getattr(msg, "chat_id", "") or "")
    return f"This room: {room}." if room else ""


# Stated with every message, next to it: the room's history in another
# language outweighs a rule at the top of the prompt.
ANSWER_LANGUAGE = "Answer in the language this message is written in."


def brief_lines(msg) -> list[str]:
    """nanobot's briefing for a message, read for the people in its room (may be empty).

    `msg` needs `sender_id` (the Matrix id), `metadata["room"]` (the room's
    display name) and `metadata["room_people"]` (`room_people.py`). A room
    whose people are not known gets the speaker's name and nothing of the
    memory.
    """
    # Imported here, not above: `room_reads` needs `agent_audience`, which is
    # on the path in nanobot's container only.
    from room_reads import RoomReads

    metadata = getattr(msg, "metadata", None) or {}
    reads = RoomReads(metadata.get("room_people") or ())
    lines: list[str] = []

    localpart = person_of(getattr(msg, "sender_id", ""))
    # Each read is a `./stack` run on the Mac: the profile and the room's
    # topic are asked side by side, so a turn waits for the slower one only.
    with ThreadPoolExecutor(max_workers=2) as pool:
        profile = pool.submit(reads.profile, localpart) if localpart else None
        topic = pool.submit(room_topic, metadata.get("room", ""), reads).result()
        page = profile.result() if profile else ""

    if localpart:
        # SAFETY: the page is read for the room's people, so in a room with
        # anyone else in it, a person's own page is not in the brief.
        essence = _essence(page.partition("\n\n")[2])
        head = f"You are speaking with {localpart} (@{localpart})."
        lines.append(f"{head} {essence}" if essence else head)
        if essence:
            lines.append(f"(Their full profile: memory_person {localpart})")

    if topic:
        overview = topic in reads.topics()
        lines.append(f"This room's topic is '{topic}'"
                     + (f"; run `stack memory topic {topic}` for its overview." if overview else "."))
        lists = [slug for slug, open_items in reads.lists_of(topic) if open_items]
        if lists:
            lines.append(f"This topic's lists with open items: {', '.join(lists)}; run "
                         f"`stack memory list show <list>` to see one.")
    return lines


def room_topic(raw: str, reads) -> str:
    """The topic a room label maps to, or "" when it maps to none.

    Only a topic that the room's people may read is found.

    `reads` is a `room_reads.RoomReads`.
    A topic is known by its card or by a list that belongs to it.
    A topic renamed since the room was named is not followed, because the list of topics names no former ids.
    """
    candidates = _slug_candidates(raw)
    if not candidates:
        # A label no topic could have, such as an empty one, costs no read.
        return ""
    pages = reads.topics()
    for candidate in candidates:
        if candidate in pages or reads.lists_of(candidate):
            return candidate
    return ""
