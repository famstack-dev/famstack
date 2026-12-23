"""The `ContextSource` port over famstack's memory cards and vault files.

`MemoryContext` reads shared household facts from the cards API. It also
reads sender briefs, list titles and room greetings from the memory vault.

    context = MemoryContext.from_env(Path("/data/memory/brain"))
    facts = await context.shared_context()
    titles = await context.list_titles()

This module exists because reading famstack's memory cards and vault files
is one external adapter separate from Matrix messaging and speech. The
greeting's instruction is written in `bot.room_greeting`.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from brief import brief_for
from loguru import logger

from ..familiar import Message

from .cards_api import CardsAPI, shared_context
from .list_files import Lists
from .room_greeting import greeting_for

__all__ = ["MemoryContext"]


class MemoryContext:
    """The `ContextSource` port over famstack's memory cards API and vault files.

        context = MemoryContext(CardsAPI.from_env(), Path("/data/memory/brain"))
        await context.list_titles()   # {"groceries": "Groceries"}
    """

    def __init__(self, cards: CardsAPI, vault: Path):
        self.cards = cards
        self.vault = vault

    @classmethod
    def from_env(cls, vault: Path) -> MemoryContext:
        """Build a `MemoryContext` using the environment's cards API URL."""
        return cls(CardsAPI.from_env(), vault)

    async def shared_context(self) -> list[str]:
        """Return shared household facts from the cards API, one line each."""
        return await asyncio.to_thread(shared_context, self.cards)

    async def message_context(self, message: Message) -> list[str]:
        """Return sender brief lines for `message`, or `[]` when reading fails."""
        msg = SimpleNamespace(sender_id=message.sender, metadata={"room": message.room_name})
        try:
            return brief_for(msg, self.vault)
        except Exception as e:  # noqa: BLE001  (the brief helps; it never blocks an answer)
            logger.warning("[agent] brief failed: {}", e)
            return []

    async def list_titles(self) -> dict[str, str]:
        """Return list titles from the vault, or `{}` when the vault is unreadable."""
        try:
            return Lists.at(self.vault).titles
        except OSError as e:
            logger.warning("[agent] list titles not read: {}", e)
            return {}

    async def greeting(self, room_name: str) -> str:
        """Return the greeting instruction for a newly joined room in the house language."""
        return greeting_for(room_name, self.vault)
