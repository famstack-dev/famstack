"""The conversations of one bot, one turn at a time in each.

`Conversations` holds the conversations of one bot and gives each turn
its conversation for as long as the turn runs, delivery and record
included. A second message in a conversation whose turn still runs waits
for it. Because of this, two turns never write one history at once:

    conversations = Conversations(records / "conversations", "famstack")
    async with conversations.hold(message) as talk:     # waits for a running turn
        talk.say("Marge", "What's on tomorrow?", event="$ask")

It also knows which conversations are answered in the background
(`familiar.agent.promotion`). A background turn lets the others go first:

    conversations.promote("!homer-dm:simpson")
    await conversations.wait_for_foreground()     # back once only background turns run
"""

from __future__ import annotations

import asyncio
from collections import Counter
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
    `promoted` counts the background turns of each conversation, the ones
    that wait for its hold included.
    `namespace` is the adapter's name (`Settings.namespace`).

        conversations = Conversations(Path("/data/familiar/stacky/conversations"), "famstack")
        conversations.exists("!kitchen:simpson/$thread")     # False: no turn in that thread yet
    """

    def __init__(self, folder: Path, namespace: str):
        self.folder = Path(folder)
        self.namespace = namespace
        self.busy: set[str] = set()
        self.promoted: Counter[str] = Counter()
        self._foreground_done = asyncio.Event()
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
            self._note_foreground()
            try:
                yield Conversation.open(self.folder, key, self.namespace)
            finally:
                self.busy.discard(key)
                self._note_foreground()

    def promote(self, key: str) -> None:
        """Count one more background turn in the conversation `key`."""
        self.promoted[key] += 1
        self._note_foreground()

    def demote(self, key: str) -> None:
        """One background turn in the conversation `key` ended."""
        self.promoted[key] -= 1
        if not self.promoted[key]:
            del self.promoted[key]
        self._note_foreground()

    async def wait_for_foreground(self) -> None:
        """Wait until no turn runs that someone waits for: only background turns are busy."""
        while self._foreground():
            await self._foreground_done.wait()

    def _foreground(self) -> bool:
        return any(key not in self.promoted for key in self.busy)

    def _note_foreground(self) -> None:
        if self._foreground():
            self._foreground_done.clear()
        else:
            self._foreground_done.set()

    def exists(self, key: str) -> bool:
        """Whether the bot has a conversation for `key`: a room, or room/thread.

            conversations.exists("!kitchen:simpson")     # True once the bot talked there
        """
        return Conversation.exists(self.folder, key)
