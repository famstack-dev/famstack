"""Warm conversations: a turn finds its history in the engine's cache.

A conversation is a room's, or a thread's in it (`familiar.sessions.conversation`).

A turn sends the shared prompt, the conversation's history and the new
message. The engine serves from its cache what the request before it
sent, to the token (17,319 of 17,326 tokens). Two things
make a turn read the history fresh instead, and both cost the family the
wait:

- **The shared prompt changed**, because familiar started with new code,
  rules, tools or a new calibration. Every token after the change is new
  to the engine. On the test machine, a cold first turn (4,096 tokens
  cached) always came after a new prompt. It waited 31 s for the first token of
  16.7k. A restart with an unchanged prompt found the room warm two days
  later.
- **The history was compacted.** The digest is new text, read fresh:
  3,017 tokens and 6 s on the test machine for a 17k room compacted to 7k.

Both therefore happen while nobody waits. At start and after
calibration, each recent conversation is sent once as a one-token probe
(`warm`). The probe is what its next turn will send, without the new
message. A conversation that went quiet over its budget is compacted
first and then warmed. That happens at start and while familiar runs
(`tidy`), because then its next turn neither compacts nor reads the digest.

    warmer = Warmer(model, lambda: bot.prompt, records / "conversations", namespace="famstack",
                    tool="stack", budget=16_000, limit=24_000, quiet=15 * 60, busy=turns_in_flight)
    await warmer.at_start()          # after calibration: ["!kitchen:simpson"]
    await warmer.tidy()              # every minute: the quiet ones it compacted and warmed

    ready = warmer.ready("!kitchen:simpson", talk, prompt)    # before a turn
    talk.say("Marge", "What's on the shopping list?")
    ready.uncached(talk)             # 41: only the new message is read fresh

One rule decides when a conversation is compacted (`compaction_due`).
Over its limit, it is compacted before the next message in any case.
The reason is that the request must still fit the window. Over its budget and quiet,
it is compacted when nobody waits for the re-read. `ready` applies the
rule before a turn, `tidy` in the background.

`ready` also says how much of the request the engine will read fresh,
which voice mode needs to know whether to say "One moment.":

| The conversation | Read fresh |
|---|---|
| warm: its last turn, or a warm-up, sent this prompt | the new message |
| its prompt changed, or it was just compacted | the whole history and message |
| a warm-up's probe is still being read by the engine | that probe's tokens on top |

The last row is a measurement from the test machine. The first turn after
a restart waited 13.7 s for its first token behind the warm-up's prefill.
The estimate said cached. The engine reads one prompt at a time.

Several conversations may be warmed, because another room's long prompt
in between did not evict a warm room on the test machine. There a 25.8k
prompt came first, then 17,319 of 17,326 tokens were cached again. A turn
never waits for a warm-up in code. A conversation with a turn in flight is
left alone. One whose last turn saw the prompt of now is warm by that turn.

What it reads of a conversation's file is `Conversation`'s to know
(`Conversation.recent`, `Conversation.open`). What each turn's prefill
cost is recorded elsewhere (`familiar.sessions.prefill`).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..sessions import Conversation, Prompt

__all__ = ["RECENT_SECONDS", "WARM_ROOMS", "Readiness", "Warmer", "compaction_due", "warm"]

_log = logging.getLogger("agent.warmup")

# A conversation counts as recent when it talked within this time: on the
# test machine a room was still warm after two days.
RECENT_SECONDS = 3 * 24 * 3600
# At most this many conversations, the most recent first. Each one whose
# prompt changed costs about 2 s of the engine per 1,000 tokens of history.
WARM_ROOMS = 4


def compaction_due(talk: Conversation, *, budget: int, limit: int | None, quiet: float) -> bool:
    """Whether the conversation is compacted now: over `limit`, or over `budget` and
    quiet for `quiet` seconds.

        compaction_due(talk, budget=16_000, limit=24_000, quiet=900)
        # True for 17k tokens, quiet for 20 minutes; False while someone still talks
    """
    size = talk.tokens()
    return (limit is not None and size > limit) or (size > budget and talk.idle_seconds() > quiet)


async def warm(model, prompt: Prompt, talk: Conversation) -> bool:
    """Send the conversation's next request without its new message, one token back.

    True when the engine read it. A failure is logged and changes nothing
    else: the turn reads fresh.

        await warm(model, prompt, Conversation.open(folder, "!kitchen:simpson", "famstack"))   # True
    """
    if not talk.messages:
        return False
    started = time.monotonic()
    try:
        usage = (await model.probe(prompt.request(talk), prompt.tool_list)).usage
    except Exception as e:
        _log.warning("warm-up failed: %s", e)
        return False
    _log.info("warmed a conversation: %s of %s tokens were cached, %.1f s", usage.cached_tokens,
              usage.prompt_tokens, time.monotonic() - started)
    return True


@dataclass(frozen=True)
class Readiness:
    """What the engine has of a conversation before its turn: made by `Warmer.ready`.

        ready = Readiness(cached_tokens=17_000)
        ready.uncached(talk)        # talk.tokens() - 17_000: the new message
    """

    # Tokens of the history the engine likely serves from its cache.
    cached_tokens: int = 0
    # A warm-up's probe the engine is still reading: the turn waits for it.
    behind_tokens: int = 0
    compacted: bool = False
    # The shared prompt the turn is sent with, and what answers it: set by
    # the prompt cache (`familiar.cache.prompt_cache`).
    prompt: Prompt | None = None
    version: dict | None = None

    def uncached(self, talk: Conversation) -> int:
        """The tokens the engine reads before the turn's first token, the new message said."""
        return max(talk.tokens() - self.cached_tokens, 0) + self.behind_tokens


class Warmer:
    """Warms recent conversations at start and quiet ones as they are compacted,
    and says before each turn what the engine has cached.

    `prompt_of` gives the shared prompt now (calibration replaces it).
    `busy` holds the keys of the conversations with a turn in flight.
    `namespace` and `tool` are the adapter's names (`Settings`): the
    conversations open with the first, and their digest names the second.

        warmer = Warmer(model, lambda: prompt, folder, namespace="famstack", tool="stack",
                        budget=16_000, limit=24_000, quiet=900, busy=set())
    """

    def __init__(self, model, prompt_of: Callable[[], Prompt], folder: Path, *,
                 namespace: str, tool: str, budget: int, quiet: float, limit: int | None = None,
                 busy: set[str] | None = None,
                 within: float = RECENT_SECONDS, most: int = WARM_ROOMS):
        self.model, self._prompt_of, self.folder = model, prompt_of, Path(folder)
        self.namespace, self.tool = namespace, tool
        self.budget, self.limit, self.quiet = budget, limit, quiet
        self.busy = busy if busy is not None else set()
        self.within, self.most = within, most
        self._checked: dict[str, float] = {}  # key -> mtime when tidy last found it settled
        # key -> the fingerprint of the prompt a conversation was warmed with.
        self.warmed: dict[str, str] = {}
        self._reading = 0  # tokens of the warm-up probe the engine reads now, or 0

    def ready(self, key: str, talk: Conversation, prompt: Prompt) -> Readiness:
        """Before a turn, with its message not yet said: compact when due, and
        say what the engine has cached of it.

        The cache is a guess: the conversation's last turn saw `prompt`, or a
        warm-up sent it. A new conversation has nothing to miss. The engine
        may have dropped it since.
        """
        cached = not talk.messages or prompt.fingerprint in (talk.prompt_seen, self.warmed.get(key))
        compacted = self._compact_if_due(key, talk, before_turn=True)
        return Readiness(cached_tokens=talk.tokens() if cached and not compacted else 0,
                         behind_tokens=self._reading, compacted=compacted)

    async def at_start(self) -> list[str]:
        """Warm each recent conversation whose last turn saw another prompt, and return the keys warmed.

        A turn since start with the prompt of now warmed its conversation
        itself. One that came before calibration replaced the prompt did not:
        on the test machine such a turn left its room cold.
        """
        warmed, recent = [], Conversation.recent(self.folder, self.namespace, within=self.within,
                                                 limit=self.most)
        for key in recent:
            if key in self.busy:
                continue
            talk = Conversation.open(self.folder, key, self.namespace)
            if talk.prompt_seen == self._prompt_of().fingerprint:
                continue
            self._compact_if_due(key, talk)
            if key not in self.busy and await self._warm(key, talk):
                warmed.append(key)
        # Said every start, because a trial must tell "nothing to warm" from "never ran".
        _log.info("warm-up at start: %s recent conversations, %s warmed", len(recent), len(warmed))
        return warmed

    async def tidy(self) -> list[str]:
        """Compact and warm each recent conversation that went quiet over its budget."""
        warmed = []
        for key in Conversation.recent(self.folder, self.namespace, within=self.within,
                                       limit=self.most):
            written = self._path(key).stat().st_mtime
            if key in self.busy or self._checked.get(key) == written:
                continue
            talk = Conversation.open(self.folder, key, self.namespace)
            if self._compact_if_due(key, talk):
                if key not in self.busy and await self._warm(key, talk):
                    warmed.append(key)
            elif talk.tokens() <= self.budget or compaction_due(
                    talk, budget=self.budget, limit=self.limit, quiet=self.quiet):
                # Under budget, or due but too few turns to fold: settled until someone talks.
                self._checked[key] = written
        return warmed

    # ── Compacting and warming one conversation ──────────────────────────

    def _compact_if_due(self, key: str, talk: Conversation, *, before_turn: bool = False) -> bool:
        """Compact when the rule says so; True when it did.

        No await between opening the conversation and compacting it: a turn
        cannot start in between. Before a turn the turn owns it, so `busy`
        does not hold it back. A compaction that fails is logged, and the
        conversation keeps its history as it was: the turn is only slower.
        """
        if (key in self.busy and not before_turn) or not compaction_due(
                talk, budget=self.budget, limit=self.limit, quiet=self.quiet):
            return False
        size = talk.tokens()
        try:
            compacted = talk.compact(budget_tokens=self.budget, tool=self.tool)
        except Exception as e:  # noqa: BLE001  (the history as it was still answers)
            _log.warning("compacting %s failed: %s", key, e)
            return False
        if not compacted:
            return False
        _log.info("compacted %s from ~%s to ~%s tokens", key, size, talk.tokens())
        return True

    async def _warm(self, key: str, talk: Conversation) -> bool:
        prompt = self._prompt_of()
        self._reading = talk.tokens()
        try:
            if not await warm(self.model, prompt, talk):
                return False
        finally:
            self._reading = 0
        self.warmed[key] = prompt.fingerprint
        return True

    def _path(self, key: str) -> Path:
        return Conversation.path_of(self.folder, key)
