"""stack.matrix.history: what an account itself posted in a room, read back.

    events = await own_events(client, room_id, user_id, ["dev.famstack.capture"])
    newest = events[0]                    # newest first, type as sent

What is it?
    One `/messages` page of the account's own events of some types, newest
    first. A bot uses it to learn from a room's history what it did before a
    restart: whether it greeted the room, which topic it bound the room to.

Why does it ask for `m.room.encrypted` too?
    The server filters by the type it can see. In an encrypted room that is
    `m.room.encrypted` for every event, whatever it holds, so a filter on
    the real type matches nothing. matrix-nio decrypts the page it gets, so
    the events come back with their real type, and the read keeps those the
    caller wants. An event nio cannot decrypt keeps the encrypted type and
    is dropped.

What does it not do?
    It reads at most `MAX_PAGES` pages. A client error is the caller's to
    handle: it propagates.
"""

from __future__ import annotations

from typing import Iterable

__all__ = ["own_events"]

ENCRYPTED = "m.room.encrypted"

# An encrypted room's page holds every kind of event the account sent (acks,
# reactions, answers), so the wanted one can lie several pages back.
PAGE = 30
MAX_PAGES = 10


async def own_events(client, room_id: str, user_id: str, types: Iterable[str]) -> list:
    """The account's own events of `types` in the room, newest first.

    Reads pages from the newest, each from where the last one ended, and
    stops at the first page that holds a wanted event, at an empty page or
    after `MAX_PAGES`. A room that is not encrypted costs one call.
    """
    wanted = set(types)
    message_filter = {"senders": [user_id], "types": [*wanted, ENCRYPTED]}
    start = None
    for _ in range(MAX_PAGES):
        response = await client.room_messages(
            room_id, limit=PAGE, message_filter=message_filter, **({"start": start} if start else {}))
        chunk = getattr(response, "chunk", None) or []
        found = [event for event in chunk
                 if getattr(event, "sender", None) == user_id and _type_of(event) in wanted]
        start = getattr(response, "end", None)
        if found or not chunk or not start:
            return found
    return []


def _type_of(event) -> str | None:
    """The event's type as sent: `source["type"]`, which nio keeps after decrypting."""
    return (getattr(event, "source", None) or {}).get("type")
