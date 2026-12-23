"""How people reacted to a turn, read off the Matrix event that says so.

Each kind is a Matrix event about an earlier event:

- `reaction`: an `m.reaction` annotating a message, with its key (an emoji).
- `edit`: an `m.replace` of a message, with the new text. Matrix shows only a
  sender's own edits. In practice, a person rewrites the message the agent
  answered.
- `deletion`: an `m.room.redaction` of a message.
- `reply`: a reply to an earlier message or a message in a thread, with its
  text. Clients set a thread reply to the latest message of the thread.

The session records decide which turn an event judges
(`familiar.sessions.turn_records.find_turn`). This module only parses the
Matrix event into a `Feedback` record. Nothing here answers anyone.

    said = read(event.source)   # Feedback("reaction", judges="$answer", key="👍", ...)
    agent.feedback(room_id, said)

A worked example. Stacky answered Lisa "Milk is on the shopping
list now." (event `$answer`). Lisa reacts with 👍. The homeserver
sends an `m.reaction` with `m.relates_to` pointing at `$answer`, and
`read` gives `Feedback("reaction", judges="$answer", by="lisa", key="👍")`.
The record links it to the turn that wrote `$answer`.
"""

from __future__ import annotations

from ..familiar import Feedback

__all__ = ["read"]


def read(source: dict) -> Feedback | None:
    """Parse a homeserver Matrix event JSON dict into a `Feedback` record, or None.

    None when the event is about no earlier event: a plain message, a
    reaction without a target.

        >>> read({"type": "m.reaction", "sender": "@lisa:simpson", "event_id": "$thumb",
        ...       "origin_server_ts": 1793313000000,
        ...       "content": {"m.relates_to": {"rel_type": "m.annotation",
        ...                                    "event_id": "$answer", "key": "👍"}}})
        Feedback(kind='reaction', judges='$answer', by='lisa', event='$thumb', ts=1793313000.0, key='👍', text='')
        >>> read({"type": "m.room.message", "sender": "@bart:simpson",
        ...       "content": {"body": "Hi everyone"}}) is None
        True
    """
    content = source.get("content") or {}
    relates = content.get("m.relates_to") or {}
    kind, judges, key, text = "", "", "", ""
    match source.get("type"):
        case "m.reaction" if relates.get("rel_type") == "m.annotation":
            kind, judges, key = "reaction", relates.get("event_id", ""), relates.get("key", "")
        case "m.room.redaction":
            # Room version 11 moved `redacts` into the content.
            kind, judges = "deletion", source.get("redacts") or content.get("redacts", "")
        case "m.room.message" if relates.get("rel_type") == "m.replace":
            kind, judges = "edit", relates.get("event_id", "")
            text = str((content.get("m.new_content") or {}).get("body", "")).strip()
        case "m.room.message":
            thread = relates.get("event_id", "") if relates.get("rel_type") == "m.thread" else ""
            judges = (relates.get("m.in_reply_to") or {}).get("event_id", "") or thread
            kind, text = "reply", _without_quote(str(content.get("body", "")))
    if not judges:
        return None
    return Feedback(kind=kind, judges=judges, by=_person(source.get("sender", "")),
                    event=source.get("event_id", ""), ts=source.get("origin_server_ts", 0) / 1000,
                    key=key, text=text)


# ── Reading the event ─────────────────────────────────────────────────────

def _person(user_id: str) -> str:
    """`@homer:home` -> `homer`, as the turn line names the person."""
    return user_id.split(":")[0].lstrip("@")


def _without_quote(body: str) -> str:
    """A reply's own text: older clients put the message replied to first, quoted."""
    lines = body.splitlines()
    while lines and lines[0].startswith(">"):
        lines.pop(0)
    return "\n".join(lines).strip()
