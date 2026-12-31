"""What the agent is told about a room with each message: the brief.

    room_brief(message, cards)
    # ["You are speaking with Homer Simpson (@homer), also called Homie, Dad.",
    #  "This room's topic is 'camping'; run `stack memory topic camping` for its overview.",
    #  "This topic's lists with open items: packing; run `stack memory list show <list>` to see one."]

In a room with several people, "my list" means the list of whoever wrote.
The brief therefore names the speaker first.

SAFETY: `cards` is the memory as the room's people may read it
(`RoomCards`). With someone else in the room, the brief holds nothing that
one person alone may read.

The brief points at a list and never repeats its items or their number.
It stays in the room's history, where a number would soon be wrong.

`room_topic` also serves the greeting of a new room (`bot.join_greeting`).
"""

from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

from ..familiar import Message

from .memory_clients.cards_api import RoomCards

__all__ = ["RoomTopic", "room_brief", "room_topic", "topic_ids"]


class RoomTopic(NamedTuple):
    """A room's topic: its id, and whether it has a card to open."""

    id: str
    has_card: bool


def room_brief(message: Message, cards: RoomCards) -> list[str]:
    """One line each: who wrote `message`, the room's topic, its lists with open items.

    Raises what `cards` raises while the memory is down."""
    lines = [_speaker(message.person, cards.person(message.person))]
    topic = room_topic(message.room_name, cards)
    if topic is None:
        return lines
    overview = f"; run `stack memory topic {topic.id}` for its overview" if topic.has_card else ""
    lines.append(f"This room's topic is '{topic.id}'{overview}.")
    if with_open_items := [name for name, card in cards.lists.items()
                           if topic.id in card["topics"] and card["open_items"]]:
        lines.append(f"This topic's lists with open items: {', '.join(with_open_items)}; run "
                     "`stack memory list show <list>` to see one.")
    return lines


def room_topic(room_name: str, cards: RoomCards) -> RoomTopic | None:
    """The topic that `room_name` stands for, under the id it has now, or None.

    A room kept only for lists has no topic card until something is filed
    there. A list that names the topic makes it known."""
    for wanted in topic_ids(room_name):
        if found := cards.topic(wanted):
            return RoomTopic(found, has_card=True)
        if any(wanted in card["topics"] for card in cards.lists.values()):
            return RoomTopic(wanted, has_card=False)
    return None


def _speaker(name: str, card: dict | None) -> str:
    """Who writes, by the name on their card. Their other names are in the people
    lines of the prompt, without a name that two people share (`cards_api._person`).
    Naming them here too would tie a shared name to the speaker."""
    if card is None:
        return f"You are speaking with {name} (@{name})."
    return f"You are speaking with {card['title']} (@{name})."


# ── A room's name as a topic id ───────────────────────────────────────────
# The archivist binds a room named "Thema: <Name>" or "Topic: <Name>" to the
# topic it derives from the name (`stacklets/docs/bot/topic_rooms.py`). The
# rule is restated here, because the agent's container holds no other
# stacklet. A unit test holds the two to the same answers.

_TOPIC_ROOM = re.compile(r"^\s*(?:thema|topic)\s*:\s*(?P<name>\S.*?)\s*$", re.IGNORECASE)
_MAX_ID_CHARS = 40


def topic_ids(room_name: str) -> list[str]:
    """The topic ids `room_name` could stand for, the archivist's first.

    A name can also be a room's alias or the name of a bot's own room.

    >>> topic_ids("Thema: Einkäufe")
    ['einkaufe', 'thema-einkaufe']
    >>> topic_ids("#topic-camping"), topic_ids("Camping Room")
    (['camping'], ['camping'])
    """
    bound = _TOPIC_ROOM.match(room_name)
    alias = re.sub(r"^topic[-\s]+", "", room_name.strip().lstrip("#").strip(), flags=re.IGNORECASE)
    names = [bound["name"]] if bound else []
    names.append(re.sub(r"\s+Room$", "", alias, flags=re.IGNORECASE))
    return [i for i in dict.fromkeys(map(_topic_id, names)) if i]


def _topic_id(name: str) -> str:
    """`name` without accents, in lowercase, its words joined by hyphens: `Einkäufe` -> `einkaufe`."""
    folded = unicodedata.normalize("NFKD", name)
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()
    folded = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(folded) > _MAX_ID_CHARS:
        folded = folded[:_MAX_ID_CHARS]
        if (cut := folded.rfind("-")) > 0:
            folded = folded[:cut]
        folded = folded.strip("-")
    return folded
