"""The `ContextSource` and `FindPeople` ports over the cards API of famstack's memory.

    context = MemoryContext.from_env()
    await context.shared_context()             # who is who, for the prompt every room shares
    await context.list_titles(message)         # {"groceries": "Groceries"}
    await context.message_context(message)     # the brief (`bot.room_brief`)
    await context.find_people("Marge")         # [("Marge Simpson", "marge")]
    await context.named_people("Tell Mom hi")  # {"Mom": [("Marge Simpson", "marge")]}

The agent reads no file of the memory. Each read for a message names the
people in its room, and the API leaves out what they may not all read.

The engine asks for a message's list titles first and then for its brief
or greeting. The second call uses the answer of the first one, because both
need the lists. That answer is kept for that one message only, because another
room may read other lists.
"""

from __future__ import annotations

import asyncio

from loguru import logger

from ..familiar import Message

from .memory_clients.cards_api import CardsAPI, RoomCards, match_person, named_people, shared_context
from .join_greeting import greeting_for
from .room_brief import room_brief, room_topic

__all__ = ["MemoryContext"]


class MemoryContext:
    """What the memory knows, for the shared prompt and for one message.

    A memory that is stopped, slow or broken costs a message its titles and
    its brief, never its answer.

        context = MemoryContext(CardsAPI.from_env())
        await context.list_titles(message)   # {"groceries": "Groceries"}
    """

    def __init__(self, cards: CardsAPI):
        self.cards = cards
        # The reads begun by `list_titles`, until the message's brief or greeting takes them.
        self._begun: dict[Message, RoomCards | None] = {}

    @classmethod
    def from_env(cls) -> MemoryContext:
        """Build a `MemoryContext` using the environment's cards API URL."""
        return cls(CardsAPI.from_env())

    async def shared_context(self) -> list[str]:
        """Return shared household facts from the cards API, one line each."""
        return await asyncio.to_thread(shared_context, self.cards)

    async def find_people(self, name: str) -> list[tuple[str, str]]:
        """Everyone `name` fits, as `(full name, chat account)`. The account is ""
        for a person without one. Raises `OSError` when the memory does not answer."""
        return _contacts(match_person(name, await asyncio.to_thread(self.cards.family)))

    async def named_people(self, text: str) -> dict[str, list[tuple[str, str]]]:
        """Each name that `text` uses for a person, with everyone it fits.
        A person is as in `find_people`. Raises `OSError` when the memory does not answer."""
        named = named_people(text, await asyncio.to_thread(self.cards.family))
        return {name: _contacts(people) for name, people in named.items()}

    async def list_titles(self, message: Message) -> dict[str, str]:
        """The titles of the lists the room's people may read, by name.

        `{}` when the memory does not answer. Also `{}` when nobody knows who
        is in the room."""
        room = self.cards.for_room(message.audience)
        try:
            lists = await asyncio.to_thread(lambda: room.lists) if room else {}
        except Exception as e:  # noqa: BLE001  (a title helps; it never blocks an answer)
            logger.warning("[agent] list titles not read: {}", e)
            room, lists = None, {}
        self._begun[message] = room
        return {name: card["title"] for name, card in lists.items()}

    async def message_context(self, message: Message) -> list[str]:
        """The brief for `message`, or `[]` when the memory does not answer."""
        room = self._begun.pop(message, None)
        try:
            return await asyncio.to_thread(room_brief, message, room) if room else []
        except Exception as e:  # noqa: BLE001  (the brief helps; it never blocks an answer)
            logger.warning("[agent] brief failed: {}", e)
            return []

    async def greeting(self, message: Message) -> str:
        """The greeting instruction for the room, about its topic when the
        people there may read one."""
        room = self._begun.pop(message, None)
        try:
            topic = await asyncio.to_thread(room_topic, message.room_name, room) if room else None
        except Exception as e:  # noqa: BLE001  (without its topic, a room still gets a greeting)
            logger.warning("[agent] topic not read: {}", e)
            topic = None
        return greeting_for(topic.id if topic else "")


def _contacts(people: list[dict]) -> list[tuple[str, str]]:
    return [(person["title"], person["meta"].get("account") or "") for person in people]
