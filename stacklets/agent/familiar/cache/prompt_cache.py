"""The prompt cache: the engine has read a turn's prompt before the turn needs it.

A local engine reads a prompt it has not seen at about 500 tokens a
second. On the test machine 16.7k tokens take 31 s, and 2 s once the same
prompt is in its cache. `PromptCache` keeps the prompts the engine reads in
its cache, in three steps. It also tells each turn how much of its prompt
is new:

| Step | When | What it does | Module |
|---|---|---|---|
| calibration | `start` | fills the shared part of the prompt to the end of a cache block, with the shared context | `familiar.cache.calibration` |
| warm-up | `start`, after calibration | sends each recent conversation once: its next turn then finds its history cached | `familiar.cache.warmup` |
| tidy | every minute | compacts a conversation that went quiet over its budget, and warms it again | `familiar.cache.warmup` |

    cache = PromptCache(model, Prompt(tools=tools.schemas, system=rules), records,
                        context=memory, busy=conversations.busy, namespace="famstack",
                        tool="stack", budget=16_000, limit=24_000, quiet=900)
    asyncio.create_task(cache.start())        # calibrate, then warm the recent conversations
    readiness = cache.ready(conversation)     # before a turn: what the engine has of it
    readiness.uncached(conversation)          # 41: only the new message is read fresh
    await cache.tidy()                        # every minute

A turn never waits for the cache. A message that comes while calibration
or a warm-up runs is answered at once with the prompt of now. `ready`
counts the probe the engine is still reading. Voice mode then says a
"One moment" filler (`familiar.presence.fillers`).

`ready` also fixes the shared prompt for the turn (`Readiness.prompt`).
Calibration may replace the prompt while the turn runs. The turn must
send the same prompt in all of its model calls. `Readiness.version` names
what answers the turn, for its record (`familiar.sessions.records`).

The shared context comes from the `ContextSource` (`familiar.kernel.ports`): who
uses the server, the lists, the topics. While the source is down at
start, calibration waits for it a short time and then goes without it
(`familiar.cache.shared_context`).
The wait is `wait_seconds` (30 s by default). That is enough, because a
server that boots its parts in any order has them up by then.

The first `tidy` after the source answers calibrates once more with the
shared context. It also warms the recent conversations again. A
calibration that fails then is tried at the next `tidy`.

A later change of the facts waits for the next start: every calibration changes the shared
prompt, and every conversation then reads its history fresh.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..sessions import Conversation, Prompt
from .calibration import Calibration, Probing, calibrate
from .shared_context import wait_for_shared_context
from .warmup import Readiness, Warmer

if TYPE_CHECKING:
    from ..kernel import ContextSource, Model

__all__ = ["PromptCache"]

_log = logging.getLogger("agent.prompt_cache")


class PromptCache:
    """Calibrates the shared prompt, warms the conversations, and tells each turn what is cached.

    `base` is the shared prompt before calibration: the tools and the
    rules. `records` is the bot's records folder: the calibration is kept
    in `calibration.json`, the conversations are in `conversations/`.
    `busy` holds the keys of the conversations with a turn running, which
    no warm-up or compaction touches. `namespace` and `tool` are the
    adapter's names (`Settings`), which the warm-up opens and compacts the
    conversations with. `wait_seconds` is how long `start`
    waits for a context source that is down. `commit` names the code that
    answers, for the version.

        PromptCache(model, Prompt(tools=tools.schemas, system=rules), Path("/data/familiar/stacky"),
                    context=memory, busy=set(), namespace="famstack", tool="stack",
                    budget=16_000, limit=24_000, quiet=900)
    """

    def __init__(self, model: Model, base: Prompt, records: Path, *, context: ContextSource,
                 busy: set[str], namespace: str, tool: str, budget: int, limit: int, quiet: float,
                 wait_seconds: float = 30.0, commit: str | None = None):
        self.model, self.base, self.context = model, base, context
        self.wait_seconds, self.commit = wait_seconds, commit
        self.prompt = base
        # The key of the calibration that made `prompt`, or None until one did.
        self.calibration_key: str | None = None
        # True after a start without the shared context, until a tidy found it.
        self.without_context = False
        self._probing = Probing(model)
        self._stored = Path(records) / "calibration.json"
        self.warmer = Warmer(model, lambda: self.prompt, Path(records) / "conversations",
                             namespace=namespace, tool=tool, budget=budget, limit=limit,
                             quiet=quiet, busy=busy)

    async def start(self) -> None:
        """Calibrate the shared prompt, then warm the recent conversations.

        A failure of either is logged: the agent works uncalibrated or cold,
        only slower.

            asyncio.create_task(cache.start())
        """
        await self.calibrate()
        await self._warm_recent()

    async def calibrate(self) -> None:
        """Fit the shared prompt to the engine's cache blocks (`familiar.cache.calibration`).

        Measures only when the tools, the rules, the shared context or the
        model changed. Otherwise it reuses the stored filling and warms the
        engine's cache.

            await cache.calibrate()
            cache.calibration_key      # "3f9a..."
        """
        context = await wait_for_shared_context(self.context, self.wait_seconds)
        if context is None:
            self.without_context = True
        await self._calibrate(context or [])

    async def _calibrate(self, context: list[str]) -> bool:
        """Calibrate with `context`; True when it worked."""
        try:
            system, result = await calibrate(
                self._probing, self.base.tool_list, self.base.system, context,
                block=self.model.profile.cache_block, stored=Calibration.load(self._stored))
        except Exception as e:  # noqa: BLE001  (the agent works uncalibrated, only slower)
            _log.warning("calibration failed: %s", e)
            return False
        self.prompt = Prompt(tools=self.base.tools, system=system)
        self.calibration_key = result.key
        result.save(self._stored)
        _log.info("calibration: %s", result)
        return True

    async def _warm_recent(self) -> None:
        """Warm the recent conversations with the prompt of now; a failure is logged."""
        try:
            await self.warmer.at_start()
        except Exception as e:  # noqa: BLE001  (a cold room is only slower)
            _log.warning("warm-up failed: %s", e)

    def ready(self, conversation: Conversation) -> Readiness:
        """Before a turn, its message not yet said: what the engine has of the conversation.

        Compacts the conversation when it is due before the turn. A probe of
        calibration or of a warm-up that the engine still reads counts as
        read before the turn. The readiness also holds the shared prompt
        for the turn and the version that answers it.

            readiness = cache.ready(conversation)
            readiness.prompt.fingerprint     # the same in every model call of the turn
        """
        prompt = self.prompt
        readiness = self.warmer.ready(conversation.key, conversation, prompt)
        return replace(readiness, prompt=prompt, version=self.version(prompt),
                       behind_tokens=readiness.behind_tokens + self._probing.tokens)

    async def tidy(self) -> None:
        """Compact and warm the conversations that went quiet over their budget.

        After a start without the shared context, calibrate once more as
        soon as the context source answers. Then warm the recent
        conversations again, as the start does. This is because the new
        prompt makes each of them read its history fresh. A failure is
        logged, and the next tidy tries again.

            await cache.tidy()
        """
        if self.without_context:
            try:
                context = list(await self.context.shared_context())
            except OSError:
                context = None
            if context is not None and await self._calibrate(context):
                self.without_context = False
                await self._warm_recent()
        try:
            await self.warmer.tidy()
        except Exception as e:  # noqa: BLE001  (the next tidy tries again)
            _log.warning("tidying the conversations failed: %s", e)

    def version(self, prompt: Prompt | None = None) -> dict:
        """What answers a turn: the model, the shared prompt, its calibration, the code.

            cache.version()
            # {"model": "Qwen3.6-35B-A3B", "prompt": "9f8e7d6c", "calibration": "3f9a...",
            #  "commit": "50aa8c4"}
        """
        return {"model": self.model.model, "prompt": (prompt or self.prompt).fingerprint,
                "calibration": self.calibration_key, "commit": self.commit}
