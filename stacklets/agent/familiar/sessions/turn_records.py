"""Finding a turn on record: which conversation holds a Matrix event.

Feedback arrives as Matrix events about other events: a reaction to the
agent's answer, an edit of the message it answered, a deletion, a reply.
Each goes on record next to the turn it judges, in the conversation that
holds the turn (`famstack.feedback`, linked to the turn's `famstack.turn`
entry). This module finds that turn from the files, with no request.

    found = find_turn(records / "conversations", "!kitchen:simpson", "$answer-event", "famstack")
    found.key, found.entry, found.by_agent    # ("!kitchen:simpson", "a1b2c3d4", True)

A turn's entry names the event that started it and the events the agent
sent in it. Because of this, one pass over the room's files finds any of
them. These are the room's own file and the files of its threads.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .session_format import conversation_of, file_name, read_file

__all__ = ["TurnRef", "find_turn"]


@dataclass(frozen=True)
class TurnRef:
    """Where a turn is on record: its conversation, its `famstack.turn` entry,
    and whether the event looked for is one the agent sent in it.

        TurnRef(key="!kitchen:simpson", entry="a1b2c3d4", by_agent=True, noted=frozenset())
    """

    key: str
    entry: str
    by_agent: bool
    # The feedback events already on record in that conversation.
    noted: frozenset[str]


def find_turn(folder: Path, room: str, event_id: str, namespace: str) -> TurnRef | None:
    """The turn whose events include `event_id`, in `room` or one of its threads.

    It reads only the files, because a turn names the event that started
    it and the events the agent sent in it. It costs no request. None when
    no turn holds the event. `namespace` is the adapter's name, which the
    header and the runtime's entries are kept under (`Settings.namespace`).

        find_turn(folder, "!kitchen:simpson", "$answer", "famstack").by_agent     # True
    """
    for path in sorted(Path(folder).glob(f"{file_name(room)}*.jsonl")):
        header, entries = read_file(path)
        key = conversation_of(header, namespace)
        if header.get("type") != "session" or (key != room and not key.startswith(room + "/")):
            continue
        custom = [e for e in entries if e.get("type") == "custom"]
        for entry in custom:
            data = entry.get("data") or {}
            if entry.get("customType") != f"{namespace}.turn":
                continue
            if event_id == data.get("event") or event_id in (data.get("sent") or []):
                noted = frozenset(e["data"].get("event", "") for e in custom
                                  if e.get("customType") == f"{namespace}.feedback")
                return TurnRef(key, entry["id"], event_id in (data.get("sent") or []), noted)
    return None
