"""A room's next turn finds its history in the engine's cache.

The first turn after familiar started with a new prompt read the room's
history fresh. The first turn after a compaction did the same. On the test
machine that took 31 s to the first token for 16.7k tokens. The warm-up
sends that request while nobody waits.

These tests use a model that records every request, and check what it was
sent. At start, it gets the room's next request without its new message.
A room that did not talk recently sends nothing. A quiet room is compacted
and warmed before its next turn, not during it.
"""

from __future__ import annotations

import asyncio
import os
import time
from types import SimpleNamespace

from .paths import FAMILIAR  # noqa: E402,F401

from stacklets.agent.familiar.cache.warmup import Warmer  # noqa: E402
from stacklets.agent.familiar.kernel import Turn  # noqa: E402
from stacklets.agent.familiar.loop import run_turn  # noqa: E402
from stacklets.agent.familiar.model import Model, Usage  # noqa: E402
from stacklets.agent.familiar.sessions.compaction import DIGEST_HEAD  # noqa: E402
from stacklets.agent.familiar.sessions import Conversation, Prompt  # noqa: E402
from stacklets.agent.familiar.sessions.prefill import PREFILL_TURNS, PrefillLog  # noqa: E402
from stacklets.agent.familiar.toolbox import CommandTable, Tools  # noqa: E402
from stacklets.agent.familiar.toolbox.skills import Skills  # noqa: E402

PROMPT = Prompt(tools=({"type": "function", "function": {"name": "stack", "parameters": {}}},),
                system="You are Stacky.")
BUDGET, QUIET = 800, 15 * 60


class Recorded:
    """Stands in for the OpenAI client: records each request, answers with a line."""

    def __init__(self, fails: bool = False):
        self.requests: list[dict] = []
        self.fails = fails
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **request):
        self.requests.append(request)
        if self.fails:
            raise ConnectionError("the model server is down")
        message = SimpleNamespace(content="Sure.", tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=1,
                                                     prompt_tokens_details=None))

    @property
    def probes(self) -> list[list[dict]]:
        return [r["messages"] for r in self.requests if r["max_tokens"] == 1]


def _room(folder, key: str, turns: int = 2, *, idle: float = 60.0, words: int = 5) -> Conversation:
    talk = Conversation.open(folder, key, "famstack")
    for n in range(turns):
        talk.say("Marge", f"Query {n}")
        call = {"id": f"c{n}", "type": "function",
                "function": {"name": "stack", "arguments": '{"command": "stack memory find x"}'}}
        talk.append({"role": "assistant", "content": "", "tool_calls": [call]})
        talk.append({"role": "tool", "tool_call_id": f"c{n}", "content": "lines " * words})
        talk.append({"role": "assistant", "content": f"Answer {n}."})
    past = time.time() - idle
    os.utime(Conversation.path_of(folder, key), (past, past))
    return talk


def _warmer(client: Recorded, folder, **options) -> Warmer:
    return Warmer(Model(client, "Qwen3.6-35B-A3B"), lambda: PROMPT, folder,
                  namespace="famstack", tool="stack", budget=BUDGET, quiet=QUIET,
                  **options)


class TestAtStart:
    async def test_a_recent_room_gets_its_next_request_without_the_new_message(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson")
        warmer = _warmer(client, tmp_path)

        assert await warmer.at_start() == ["!kitchen:simpson"]

        talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")
        talk.say("Marge", "And tomorrow?")
        await run_turn(warmer.model, Tools(None, commands=[], skills=Skills([]), table=CommandTable({}, tool="stack")), PROMPT, talk,
                       Turn(person="marge", room="!kitchen:simpson"))
        [warmed] = client.probes
        turn = client.requests[-1]["messages"]
        assert warmed == turn[:len(warmed)]
        assert turn[len(warmed)]["content"] == "Marge: And tomorrow?"

    async def test_a_room_that_did_not_talk_recently_gets_nothing(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!attic:simpson", idle=30 * 24 * 3600)

        assert await _warmer(client, tmp_path).at_start() == []
        assert client.requests == []

    async def test_only_the_most_recent_rooms(self, tmp_path):
        for n in range(6):
            _room(tmp_path, f"!room{n}:simpson", idle=60.0 * (n + 1))

        assert Conversation.recent(tmp_path, "famstack", within=3600, limit=3) == \
            ["!room0:simpson", "!room1:simpson", "!room2:simpson"]

    async def test_a_room_with_a_turn_in_flight_is_left_alone(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson")

        assert await _warmer(client, tmp_path, busy={"!kitchen:simpson"}).at_start() == []
        assert client.requests == []

    async def test_a_room_whose_last_turn_saw_this_prompt_is_warm_already(self, tmp_path):
        talk = _room(tmp_path, "!kitchen:simpson")
        talk.saw(PROMPT.system, PROMPT.tools)

        assert await _warmer(Recorded(), tmp_path).at_start() == []

    async def test_a_turn_before_calibration_leaves_its_room_to_be_warmed(self, tmp_path):
        """On the test machine the first turn came before calibration replaced
        the prompt. The warm-up skipped the room as warm. The next turns read
        it fresh."""
        warmer = _warmer(Recorded(), tmp_path)
        talk = _room(tmp_path, "!kitchen:simpson")
        talk.saw("The prompt before calibration.", PROMPT.tools)
        talk.say("Marge", "Put coffee on the shopping list.")

        assert await warmer.at_start() == ["!kitchen:simpson"]

    async def test_a_quiet_room_over_budget_is_compacted_then_warmed(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson", turns=12, idle=QUIET + 60, words=30)

        await _warmer(client, tmp_path).at_start()

        [warmed] = client.probes
        assert warmed[1]["content"].startswith(DIGEST_HEAD)

    async def test_a_failing_warm_up_changes_nothing(self, tmp_path):
        client = Recorded(fails=True)
        _room(tmp_path, "!kitchen:simpson")
        before = Conversation.path_of(tmp_path, "!kitchen:simpson").read_text()

        assert await _warmer(client, tmp_path).at_start() == []
        assert Conversation.path_of(tmp_path, "!kitchen:simpson").read_text() == before


class TestWhileItRuns:
    async def test_a_quiet_room_is_compacted_and_warmed_before_its_next_turn(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson", turns=12, idle=QUIET + 60, words=30)
        warmer = _warmer(client, tmp_path)

        assert await warmer.tidy() == ["!kitchen:simpson"]

        talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")
        assert talk.messages[0]["content"].startswith(DIGEST_HEAD)
        assert talk.tokens() <= BUDGET  # the next turn does not compact again
        talk.say("Marge", "And tomorrow?")
        await run_turn(warmer.model, Tools(None, commands=[], skills=Skills([]), table=CommandTable({}, tool="stack")), PROMPT, talk,
                       Turn(person="marge", room="!kitchen:simpson"))
        [warmed] = client.probes
        turn = client.requests[-1]["messages"]
        assert warmed == turn[:len(warmed)]
        assert turn[len(warmed)]["content"] == "Marge: And tomorrow?"

    async def test_a_room_still_talking_is_not_compacted(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson", turns=12, idle=60, words=30)

        assert await _warmer(client, tmp_path).tidy() == []
        assert client.requests == []

    async def test_a_room_under_budget_is_neither_compacted_nor_warmed(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson", idle=QUIET + 60)
        warmer = _warmer(client, tmp_path)

        assert await warmer.tidy() == []
        assert await warmer.tidy() == []
        assert client.requests == []

    async def test_a_room_with_a_turn_in_flight_is_not_compacted(self, tmp_path):
        client = Recorded()
        _room(tmp_path, "!kitchen:simpson", turns=12, idle=QUIET + 60, words=30)
        before = Conversation.path_of(tmp_path, "!kitchen:simpson").read_text()

        assert await _warmer(client, tmp_path, busy={"!kitchen:simpson"}).tidy() == []
        assert Conversation.path_of(tmp_path, "!kitchen:simpson").read_text() == before


class TestBeforeATurn:
    """`ready` says what the engine will read fresh: the voice module says
    "One moment." when it is long."""

    async def test_a_conversation_whose_last_turn_saw_another_prompt_is_cold_until_warmed(
            self, tmp_path):
        talk = _room(tmp_path, "!kitchen:simpson")
        talk.saw("An older prompt.", PROMPT.tools)
        warmer = _warmer(Recorded(), tmp_path)
        talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")

        assert warmer.ready("!kitchen:simpson", talk, PROMPT).uncached(talk) == talk.tokens()
        await warmer.at_start()
        assert warmer.ready("!kitchen:simpson", talk, PROMPT).uncached(talk) == 0

    async def test_a_warm_conversation_reads_only_its_new_message(self, tmp_path):
        talk = _room(tmp_path, "!kitchen:simpson")
        talk.saw(PROMPT.system, PROMPT.tools)
        talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")

        ready = _warmer(Recorded(), tmp_path).ready("!kitchen:simpson", talk, PROMPT)
        before = talk.tokens()
        talk.say("Marge", "And tomorrow?")

        assert ready.uncached(talk) == talk.tokens() - before

    async def test_a_new_conversation_reads_only_its_message(self, tmp_path):
        talk = Conversation(None)
        ready = _warmer(Recorded(), tmp_path).ready("!new:simpson", talk, PROMPT)
        talk.say("Marge", "Hello")

        assert ready.uncached(talk) == talk.tokens()

    async def test_a_turn_behind_a_warm_up_waits_for_its_probe(self, tmp_path):
        """The engine reads one prompt at a time: on the test machine the first turn after
        a restart waited 13.7 s behind the warm-up's prefill."""
        _room(tmp_path, "!kitchen:simpson", turns=8)
        release = asyncio.Event()

        class Slow(Recorded):
            async def _create(self, **request):
                await release.wait()
                return await super()._create(**request)

        warmer = _warmer(Slow(), tmp_path)
        warming = asyncio.create_task(warmer.at_start())
        await asyncio.sleep(0.01)
        talk = Conversation(None)

        ready = warmer.ready("!new:simpson", talk, PROMPT)
        release.set()
        await warming

        assert ready.behind_tokens == Conversation.open(tmp_path, "!kitchen:simpson", "famstack").tokens()
        assert warmer.ready("!new:simpson", talk, PROMPT).behind_tokens == 0

    async def test_over_its_limit_a_conversation_is_compacted_before_the_turn(self, tmp_path):
        talk = _room(tmp_path, "!kitchen:simpson", turns=12, idle=60, words=30)
        warmer = _warmer(Recorded(), tmp_path, limit=BUDGET)

        ready = warmer.ready("!kitchen:simpson", talk, PROMPT)

        assert ready.compacted and ready.cached_tokens == 0
        assert talk.messages[0]["content"].startswith(DIGEST_HEAD)


class TestThePrefillRecord:
    """Each turn's prefill goes on a small, bounded record. A later round fits
    the long-wait threshold to it."""

    def test_a_turn_records_its_estimate_and_what_the_engine_reported(self, tmp_path):
        log = PrefillLog(tmp_path / "prefill.json")

        log.add(room="!kitchen:simpson", estimated=2400,
                usage=Usage(prompt_tokens=17_400, cached_tokens=15_000, first_token_ms=4100,
                            total_ms=5200))

        [entry] = log.entries()
        assert entry["room"] == "!kitchen:simpson"
        assert (entry["estimated_uncached"], entry["uncached"], entry["prompt"]) == \
            (2400, 2400, 17_400)
        assert entry["first_token_ms"] == 4100

    def test_it_keeps_only_the_last_fifty_turns(self, tmp_path):
        log = PrefillLog(tmp_path / "prefill.json")

        for n in range(60):
            log.add(room="!r:simpson", estimated=n, usage=Usage(prompt_tokens=n))

        entries = log.entries()
        assert len(entries) == PREFILL_TURNS == 50
        assert entries[0]["estimated_uncached"] == 10
