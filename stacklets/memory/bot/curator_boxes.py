"""curator_boxes: when the curator writes the AI boxes (`stacklets.memory.aibox`).

    boxes = Boxes(vault, shared_bucket, with_model=True)
    await boxes.when_quiet(head)    # in a turn with nothing left to compile
    await boxes.at_night(head)      # in the nightly sweep, after the wiki
    boxes.busy                      # a quiet-window writing is running

The AI boxes are texts famstack's AI writes about what a page shows. They
use the same AI server as the wiki's compile, and a question to the agent
uses it too, so they are written only while nobody asks for it. Two
moments are quiet. The quiet window: the head has stood still, the wiki's
own compile with the model has ended, and the curator is not in its night.
The night: the sweep has rebuilt the wiki and nothing else runs.

The quiet window writes in the background, one box at a time, and does not
hold the loop. A filing that arrives meanwhile moves the memory's head;
the writer sees it before it starts the next box and stops, and the boxes
that are left wait for the next quiet window. The curator starts no
compile with the model while a writing runs (`busy`), so the two never ask
the AI together. The night writes inline, because the sweep already holds
the loop, and does not stop for a filing.

Only a head that has not been written yet starts a writing. `write_due`
makes no AI call for a box that is current, so a head with no new entry
costs a read of the cards and nothing else. A writing that fails keeps the
text it had; the AI is asked again at the next head or the night, not in
every turn. After a restart the first quiet turn writes at once, so a
changed instruction text rewrites the boxes when the curator starts.
"""

from __future__ import annotations

import asyncio

from loguru import logger

from .. import aibox
from ..graph import load_graph
from . import diary_store

__all__ = ["Boxes"]


class Boxes:
    """The curator's writing of the AI boxes, in quiet periods.

        boxes = Boxes(vault, "family", with_model=True)
        await boxes.when_quiet(head)

    `with_model` is False on an instance without an AI: nothing is written, but a
    box whose entries changed or went away is still forgotten.
    """

    def __init__(self, vault, shared_bucket: str, *, with_model: bool = True):
        # The curator's `Vault`: its path for the cards, its `head()` for the quiet check.
        self.vault = vault
        self.shared_bucket = shared_bucket
        self.with_model = with_model
        self._task: asyncio.Task | None = None
        # The head the boxes were last written for, so a turn that changed
        # nothing does not read the cards again.
        self._written = ""

    @property
    def busy(self) -> bool:
        """A quiet-window writing is running."""
        return self._task is not None and not self._task.done()

    async def when_quiet(self, head: str) -> None:
        """Start writing the due boxes in the background, once per head.

        Does nothing while a writing runs or for a head already written.
        Without an AI it only forgets the boxes whose entries changed.
        """
        if self.busy or head == self._written:
            return
        self._written = head
        self._task = asyncio.create_task(self._write(lambda: self._head_is(head)))

    async def at_night(self, head: str) -> None:
        """Write the due boxes now, to the end, in the nightly sweep."""
        self._written = head
        await self._write(self._always)

    async def _head_is(self, head: str) -> bool:
        """True while the vault's clone is still at `head`: no filing has been pulled since."""
        return await self.vault.head() == head

    @staticmethod
    async def _always() -> bool:
        return True

    async def _write(self, still_quiet) -> int:
        """`aibox.write_due` over the cards as they are now; the number written, 0 on any failure."""
        try:
            from stack.ai.client import LLM

            graph = await asyncio.to_thread(load_graph, self.vault.path,
                                            shared_bucket=self.shared_bucket)
            store = aibox.BoxStore.open(diary_store.state_dir() / "summaries.json")
            if not self.with_model:
                return await aibox.write_due([aibox.DIARY_MONTH], graph, None, store, still_quiet)
            model = LLM.from_env(namespace="aibox")
            try:
                return await aibox.write_due([aibox.DIARY_MONTH], graph, model, store, still_quiet)
            finally:
                await model.aclose()
        except Exception as e:  # a failed writing costs the boxes one period, never the loop
            logger.warning("[curator] could not write the AI boxes: {}", e)
            return 0
