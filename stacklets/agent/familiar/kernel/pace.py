"""The pace of a running turn: its time limit, and whom it lets go first.

A turn moves to the background while it runs (`familiar.agent.promotion`).
From then on it has more time, and it lets the other turns ask the model
first. The loop reads the pace before every model call, because a value
given at the turn's start would be out of date.

    turn.pace.slow_down(turn.started + 900, conversations.wait_for_foreground)
    await turn.pace.my_turn()     # back once nobody else waits
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

__all__ = ["Pace"]


class Pace:
    """One turn's pace. A new one is the foreground's: no wait and no limit of its own.

        pace = Pace()
        pace.deadline        # None: the limit the loop was given holds
    """

    def __init__(self) -> None:
        self.deadline: float | None = None  # on `time.monotonic`
        self._wait: Callable[[], Awaitable[None]] | None = None

    def slow_down(self, deadline: float, wait: Callable[[], Awaitable[None]]) -> None:
        """Give the turn until `deadline`, and have it `wait` before each model call."""
        self.deadline, self._wait = deadline, wait

    async def my_turn(self) -> None:
        """Wait until the turn may ask the model. Raises `TimeoutError` at its deadline."""
        if self._wait and self.deadline is not None:
            await asyncio.wait_for(self._wait(), max(self.deadline - time.monotonic(), 0.0))
