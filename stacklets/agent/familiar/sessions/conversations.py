"""The conversations of one bot, one turn at a time in each.

`Conversations` holds the conversations of one bot and gives each turn
its conversation for as long as the turn runs, delivery and record
included. A second message in a conversation whose turn still runs waits
for it. Because of this, two turns never write one history at once:

    conversations = Conversations(records / "conversations", "famstack")
    async with conversations.hold(message) as talk:     # waits for a running turn
        talk.say("Marge", "What's on tomorrow?", event="$ask")
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from .conversation import Conversation

if TYPE_CHECKING:
    from ..kernel import Message

__all__ = ["Conversations"]


class Conversations:
    """The conversations of one bot, in `folder`: one turn at a time in each.

    `busy` holds the keys of the conversations with a turn running. The
    warm-up and compaction leave them alone (`familiar.cache.warmup`).
    `namespace` is the adapter's name (`Settings.namespace`).

        conversations = Conversations(Path("/data/familiar/stacky/conversations"), "famstack")
        conversations.exists("!kitchen:simpson/$thread")     # False: no turn in that thread yet
    """

    def __init__(self, folder: Path, namespace: str):
        self.folder = Path(folder)
        self.namespace = namespace
        self.busy: set[str] = set()
        self._held: dict[str, asyncio.Lock] = {}

    @asynccontextmanager
    async def hold(self, message: Message) -> AsyncIterator[Conversation]:
        """The message's conversation, held until the block ends. It waits while another turn holds it.

            async with conversations.hold(message) as talk:
                ...                                  # answer, deliver, record
        """
        key = message.conversation
        async with self._held.setdefault(key, asyncio.Lock()):
            self.busy.add(key)
            try:
                yield Conversation.open(self.folder, key, self.namespace)
            finally:
                self.busy.discard(key)

    def exists(self, key: str) -> bool:
        """Whether the bot has a conversation for `key`: a room, or room/thread.

            conversations.exists("!kitchen:simpson")     # True once the bot talked there
        """
        return Conversation.exists(self.folder, key)
