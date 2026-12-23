"""What prefill cost, turn by turn: a small record to fit thresholds to.

Voice mode says "One moment." when a turn's uncached prompt is long
(`fillers.LONG_WAIT_TOKENS`, 2,000 tokens). That number is a guess from
one measurement on the test machine (3,017 tokens in 6 s). Every turn's first model
call goes on a record, to fit the number to what the engine really does.
The record holds the uncached tokens estimated before the request and the
ones the engine reported. It also holds the prompt's tokens and the time
to the first token.

    log = PrefillLog(records / "prefill.json")
    log.add(room="!kitchen:simpson", estimated=2400, usage=result.usage[0])
    log.entries()[-1]
    # {"ts": ..., "room": "!kitchen:simpson", "estimated_uncached": 2400,
    #  "prompt": 17400, "cached": 15000, "uncached": 2400,
    #  "first_token_ms": 4100, "call_ms": 5200}

The file keeps the last `PREFILL_TURNS` turns and never grows past them.
A metrics file that the runtime writes on every turn must stay bounded
(familiar's `AGENTS.md`, principle 8). Nothing reads it to decide yet.
A failure to write it is logged and changes nothing else.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

__all__ = ["PREFILL_TURNS", "PrefillLog"]

_log = logging.getLogger("agent.prefill")

# Turns kept in the prefill record: enough to fit a threshold to, never more.
PREFILL_TURNS = 50


class PrefillLog:
    """The prefill record of the last `PREFILL_TURNS` turns, in one JSON file.

        log = PrefillLog(Path("/data/familiar/stacky/prefill.json"))
        log.add(room="!kitchen:simpson", estimated=2400, usage=usage)
        len(log.entries())   # 1, and never more than 50
    """

    def __init__(self, path: Path, keep: int = PREFILL_TURNS):
        self.path, self.keep = Path(path), keep

    def entries(self) -> list[dict]:
        """The turns on record, the oldest first. [] when there is no readable file."""
        try:
            entries = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        return entries if isinstance(entries, list) else []

    def add(self, *, room: str, estimated: int, usage) -> None:
        """One turn's first model call. A failure to write is logged, nothing else."""
        entry = {"ts": round(time.time(), 1), "room": room, "estimated_uncached": estimated,
                 "prompt": usage.prompt_tokens, "cached": usage.cached_tokens,
                 "uncached": max(usage.prompt_tokens - usage.cached_tokens, 0),
                 "first_token_ms": usage.first_token_ms, "call_ms": usage.total_ms}
        entries = [*self.entries(), entry][-self.keep:]
        try:
            partial = self.path.with_suffix(".json.partial")
            partial.write_text(json.dumps(entries, indent=0))
            partial.replace(self.path)
        except OSError as e:
            _log.warning("prefill record not written: %s", e)
