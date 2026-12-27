"""The curator's loop as memory's test instance runs it: its own code, a process of its own.

In production the curator is a container whose `main` sleeps and turns
(`curator.Cycle`). The instance (`RunningMemory.curators_loop`) starts this
script in place of the sleeping, with the environment the curator's
container has. The script takes one step of the loop:

    python -s curators_loop.py <repo> boot     # `Cycle.start`
    python -s curators_loop.py <repo> turns    # turn after turn until quiet
    python -s curators_loop.py <repo> night    # the night is due, then turns

"Quiet" is what the loop reaches when nothing more happens. The memory is
pulled and nothing runs. When the quiet period has passed, the AI's boxes
are written. It keeps turning while boxes are written, because a filing that
arrives meanwhile must be pulled. What a turn remembers across processes is
in the curator's state files, as across a restart.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# A loop that is not quiet after this many turns is stuck, not slow.
_MOST_TURNS = 20
# How often the waiting looks whether the writing has ended.
_WAKE_SECS = 0.05


async def quiet(cycle) -> None:
    """Turn until a turn found the memory where the turn before left it, and
    nothing runs. Raise when it does not get there."""
    seen = None
    for _ in range(_MOST_TURNS):
        await cycle.turn()
        while cycle.boxes.busy:
            await asyncio.sleep(_WAKE_SECS)
            if cycle.boxes.busy:
                await cycle.turn()
        head = await cycle.vault.head()
        if head == seen:
            return
        seen = head
    raise SystemExit(f"the curator's loop is not quiet after {_MOST_TURNS} turns")


async def main(step: str) -> None:
    from stack import clock
    from stacklets.memory.bot.curator import Cycle

    cycle = Cycle.from_environment()
    await cycle.start()
    if step == "night":
        # The last night was long ago: the configured time (midnight) is past.
        cycle.nightly_file.write_text("2026-01-01", encoding="utf-8")
    if step in ("turns", "night"):
        await quiet(cycle)
    if step == "night" and cycle.nightly_file.read_text(encoding="utf-8") != clock.today().isoformat():
        raise SystemExit("the night was due and never ran")


if __name__ == "__main__":
    repo, step = Path(sys.argv[1]), sys.argv[2]
    from stack.stacklet_code import import_stacklets

    # As every entry point does: memory's code is the package `stacklets.memory`.
    import_stacklets([repo / "stacklets"])
    asyncio.run(main(step))
