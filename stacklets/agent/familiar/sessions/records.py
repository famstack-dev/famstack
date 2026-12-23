"""The records: what each turn did, what it cost, and what people thought of it.

familiar keeps three records next to the conversations, in the bot's
records folder. They are for the people who build and tune the bot, not
for the model: nothing in them goes into a prompt.

| Record | Where | What one entry holds |
|---|---|---|
| the turn record | `turns.jsonl`, and a `famstack.turn` entry in the conversation | the person and the events. Whether it came from a voice room, and the answerer. The model calls with their tokens. The changes. The filler choice |
| the prefill log | `prefill.json`, the last 50 turns | what the first model call read fresh, estimated and measured (`familiar.sessions.prefill`) |
| feedback | a `famstack.feedback` entry next to the turn it judges | a reaction, an edit, a deletion or a reply to the bot (`familiar.sessions.feedback`) |

    records = Records(Path("/data/familiar/stacky"), "famstack")
    records.keep(turn, conversation, result, sent=["$answer"])
    records.feedback("!kitchen:simpson", Feedback(kind="reaction", judges="$answer", ...))

A turn is recorded after its answer was delivered. Because of this, its
record names the events the channel sent. A reaction to the answer then finds its turn
by that event (`familiar.sessions.turn_records.find_turn`), with no request.

For example, Marge writes "what's on the groceries list?" in the kitchen
room and the model answers with one command. The turn record is one line:

    {"ts": 1793450603.7, "room": "!kitchen:simpson", "person": "marge",
     "voice_room": false, "event": "$ask", "sent": ["$answer"], "failed": false,
     "version": {"model": "Qwen3.6-35B-A3B", "prompt": "9f8e7d6c", ...},
     "calls": 2, "seconds": 3.1, "decider": "",
     "prompt": [17400, 17460], "cached": [17300, 17400], ...}

`voice_room` is true for a turn of a voice room: voice mode spoke it,
and its filler choice is on the record too. `decider` names the answerer
that answered without the model: "courtesy", "direct" or an intent
recognizer's name. It is "" for the model. The key keeps the name that
earlier records use.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .feedback import Feedback, note_feedback
from .prefill import PrefillLog

if TYPE_CHECKING:
    from ..kernel import Turn, TurnResult
    from .conversation import Conversation

__all__ = ["Records"]

_log = logging.getLogger("agent.records")


class Records:
    """The turn records, the prefill log and the feedback of one bot, in `folder`.

    `folder` is the bot's records folder. Its conversations are in
    `folder / "conversations"`. `namespace` is the adapter's name, in the
    type of each entry the records add (`famstack.turn`).

        records = Records(Path("/data/familiar/stacky"), "famstack")
        records.keep(turn, conversation, result, sent=["$answer"])
    """

    def __init__(self, folder: Path, namespace: str):
        self.folder = Path(folder)
        self.namespace = namespace
        self.conversations = self.folder / "conversations"
        self.prefill = PrefillLog(self.folder / "prefill.json")

    def keep(self, turn: Turn, conversation: Conversation, result: TurnResult, *,
             sent: list[str] = (), failed: bool = False) -> dict:
        """Write the record of an answered turn, and return the record.

        `sent` are the events the channel sent for it (the answer, a status
        notice, a voice message). `failed` marks a turn that raised
        `TurnFailed`: its record keeps what it did before.

            records.keep(turn, conversation, result, sent=["$answer"])
            # {"room": "!kitchen:simpson", "person": "marge", "sent": ["$answer"], ...}
        """
        line = {
            "ts": time.time(), "room": turn.room, "person": turn.person,
            "voice_room": turn.voice_room, "event": turn.event, "sent": list(sent), "failed": failed, "version": turn.version,
            "calls": result.calls, "seconds": round(time.monotonic() - turn.started, 1),
            "decider": result.answered_by,
            "prompt": [u.prompt_tokens for u in result.usage],
            "cached": [u.cached_tokens for u in result.usage],
            "completion": [u.completion_tokens for u in result.usage],
            "first_ms": [u.first_token_ms for u in result.usage],
            "call_ms": [u.total_ms for u in result.usage],
        }
        # What plugins add: the filler choice and why (`familiar.presence.fillers`), a courtesy.
        line.update(result.notes)
        if result.changes:  # what each change did, as told
            line["changes"] = result.changes
        _log.info("turn %s", line)
        conversation.note(f"{self.namespace}.turn", line)
        with (self.folder / "turns.jsonl").open("a") as f:
            f.write(json.dumps(line) + "\n")
        if result.usage:
            self.prefill.add(room=_key(turn), estimated=turn.uncached_tokens,
                             usage=result.usage[0])
        return line

    def feedback(self, room: str, said: Feedback | None) -> None:
        """Put `said` on record next to the turn it judges, once.

        A reply counts only when it replies to the bot. The other kinds
        count on either side of a turn (`familiar.sessions.feedback`).

            records.feedback("!kitchen:simpson", Feedback(kind="reaction", judges="$answer",
                                                          event="$thumbs", ...))
        """
        note_feedback(self.conversations, room, said, self.namespace)


def _key(turn: Turn) -> str:
    """The key of the turn's conversation: its room, or room/thread."""
    return turn.room + (f"/{turn.thread}" if turn.thread else "")
