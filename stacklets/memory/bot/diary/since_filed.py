"""The part of the room a compile reads with `--since-filed`.

    filed = filed_event_ids(on_file)            # every message on a card
    n = read_back_to(events, filed)             # stop paging after n events
    messages = not_filed(resolve(events), filed)

A "--" in the memories room asks for the entries it closed, not for the
whole room. That run reads the room back, newest first. It stops when
each person who posted since has a message on a card on file. A
person's open entry starts after their newest filed message, because
a card takes no new message of its own. Then the run drops every
message already on a card, and every reply to a message it did not
read.

The nightly compile reads what this leaves out: a reply to an older
entry, an edit of a filed message, an entry whose write failed. The
grouping rules are the full compile's (`grouping.group_room`). This
module only decides which messages they see.

Pure: reads no room and calls no model.
"""

from __future__ import annotations

from .messages import resolve
from .plan import cards_on_file


def filed_event_ids(existing: "dict[str, str]") -> frozenset[str]:
    """The event ids of every message on a diary card in `existing` (path
    to text, cards and their sidecars): own messages, replies and notes."""
    return frozenset(source.id for _, card in cards_on_file(existing).values()
                     for source in card.sources if source.id)


def read_back_to(events: list, filed: "frozenset[str] | set[str]") -> int | None:
    """How many of `events` (raw room events, newest first) a read since
    the newest entry on file keeps. None while it must read further back.

    Reading stops at a filed message once every person whose own
    messages were read so far has reached one of theirs. Only a person's
    own messages count (not a reply, not a bot's notice), because only
    they start an entry. The stopping message is kept, because the caller
    says where the read ended.
    """
    waiting: set[str] = set()
    reached: set[str] = set()
    for n, event in enumerate(events):
        own = _own_message(event)
        if own is None:
            continue
        if own.event_id in filed:
            reached.add(own.sender)
            if waiting <= reached:
                return n + 1
        elif own.sender not in reached:
            waiting.add(own.sender)
    return None


def not_filed(messages: list, filed: "frozenset[str] | set[str]") -> list:
    """`messages` (oldest first) without those on a card on file, and
    without a reply to a message that is not among the rest.

    A reply joins the entry it answers. When that entry was not read, the
    reply would start an entry of its own. The full compile never makes
    that card.
    """
    kept, ids = [], set()
    for message in messages:
        if message.event_id in filed:
            continue
        if message.parent is not None and message.parent not in ids:
            continue
        kept.append(message)
        ids.add(message.event_id)
    return kept


def _own_message(event: dict):
    """The event as a person's own message (no reply, no thread), else None."""
    read = resolve([event])
    return read[0] if read and read[0].parent is None else None
