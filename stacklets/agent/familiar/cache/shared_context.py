"""Waiting for the shared context at start, for a short time.

The shared context comes from the `ContextSource` (`familiar.kernel.ports`):
who uses the server, the lists, the topics. Calibration fills the shared
prompt with it (`familiar.cache.calibration`). A server that boots its
parts in any order may start the agent before the source answers.
Therefore the prompt cache asks the source again every few seconds, up to
`wait_seconds`. Then it goes without the shared context, and a later
`PromptCache.tidy` calibrates again once the source answers.

    context = await wait_for_shared_context(memory, wait_seconds=30.0)
    context      # ["- person-homer: Homer Simpson, ...", ...], or None after 30 s
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..kernel import ContextSource

__all__ = ["CONTEXT_RETRY_SECONDS", "wait_for_shared_context"]

# The log lines keep the prompt cache's name, which the operators know.
_log = logging.getLogger("agent.prompt_cache")

# How often a context source that is down is asked again at start.
CONTEXT_RETRY_SECONDS = 5.0


async def wait_for_shared_context(source: ContextSource, wait_seconds: float) -> list[str] | None:
    """The shared context, once `source` answers. None when it did not answer within `wait_seconds`.

    A source that is down raises `OSError`. The wait logs one warning when
    it gives up.

        await wait_for_shared_context(memory, 30.0)   # ["- list groceries: Groceries", ...]
    """
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            return list(await source.shared_context())
        except OSError as e:
            if time.monotonic() >= deadline:
                _log.warning("the context source did not answer (%s); the shared prompt "
                             "goes without the shared context until it does", e)
                return None
        await asyncio.sleep(min(CONTEXT_RETRY_SECONDS, max(deadline - time.monotonic(), 0)))
