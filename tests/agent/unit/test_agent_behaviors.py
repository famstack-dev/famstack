"""Component tests for intents, calibration, skills, reminders and voice messages.

The tests drive `Agent` through `build_agent`, with the scripted model and
the fake ports of `test_agent_contract`. Some pure data parsers have no
agent surface, and their tests call them directly. Examples are truncated
Ogg Opus frames and invalid skill frontmatter.
"""

from __future__ import annotations

import doctest

from .paths import STACKY  # noqa: F401
from .test_agent_contract import (
    ScriptedModel,
    Speaker,
    _agent,
    _from_ann,
)

from stacklets.agent.bot import voice_message
from stacklets.agent.familiar.cache.calibration import Calibration, calibrate, fill
from stacklets.agent.familiar.model import Done, ModelProfile, Reply, Usage
from stacklets.agent.familiar.toolbox.skills import Skills

PHOTO_DATA_URL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


# ── Calibration ───────────────────────────────────────────────────────────

class _ControlledProbeModel:
    """Model port with controllable probe token counts for calibration tests."""

    model = "TestModel"

    def __init__(self, *, block: int, cached: int | None = None,
                 tokens_for_len=None):
        self.profile = ModelProfile(name="test", cache_block=block)
        self.cached = cached
        self.tokens_for_len = tokens_for_len or (lambda n: int(n / 3.5))
        self.probes: list[list[dict]] = []

    async def probe(self, messages, tools) -> Reply:
        self.probes.append(messages)
        tokens = self.tokens_for_len(len(messages[0]["content"]))
        cached = tokens // self.profile.cache_block * self.profile.cache_block \
            if self.cached is None and self.profile.cache_block else (self.cached or 0)
        return Reply("", (), "length", Usage(prompt_tokens=tokens, cached_tokens=cached), {})

    async def stream(self, messages, tools):
        yield Done(Reply("ok", (), "stop", Usage(), {"role": "assistant", "content": "ok"}))

    async def reply(self, messages, tools, *, max_tokens=None):
        return Reply("ok", (), "stop", Usage(), {"role": "assistant", "content": "ok"})


class TestCalibration:

    async def test_block_zero_returns_rules_without_probing(self):
        model = _ControlledProbeModel(block=0)

        system, cal = await calibrate(model, [], "Rules.", ["- person-homer: Homer"], block=0)

        assert system == "Rules."
        assert not cal.verified
        assert model.probes == []

    async def test_stored_verified_calibration_reuses_filling_with_one_warmup(self):
        model = _ControlledProbeModel(block=1024)
        context = [f"- person-{i}: Family member {i}" for i in range(10)]
        system1, cal1 = await calibrate(model, [], "Rules." * 40, context, block=1024)
        assert cal1.verified
        first_probes = len(model.probes)

        system2, cal2 = await calibrate(model, [], "Rules." * 40, context, block=1024, stored=cal1)

        assert system2 == system1
        assert cal2 == cal1
        assert len(model.probes) == first_probes + 1

    async def test_unverified_cache_drops_filling_and_returns_rules_alone(self):
        model = _ControlledProbeModel(block=1024, cached=0)

        system, cal = await calibrate(model, [], "Rules." * 40, ["- person-homer: Homer"],
                                      block=1024)

        assert system == "Rules." * 40
        assert not cal.verified

    async def test_short_initial_probe_narrows_bracket_upward(self):
        # The first guess uses the rules' ratio (about 2 chars per token).
        # Padding takes about 6 chars per token. Thus the first probe falls short.
        def non_linear_tokens(length: int) -> int:
            base = 200
            extra = max(0, length - 400)
            return base + extra // 6

        model = _ControlledProbeModel(block=1024, tokens_for_len=non_linear_tokens)
        system, cal = await calibrate(model, [], "R" * 400, [], block=1024)

        assert cal.verified
        assert len(system) > 400

    def test_fill_with_zero_chars_returns_rules_unchanged(self):
        assert fill("Rules.", ["- person-homer: Homer"], chars=0) == "Rules."
        assert Calibration.load(STACKY / "does-not-exist.json") is None


# ── Skills ────────────────────────────────────────────────────────────────

class TestSkillsEdgeCases:

    async def test_activating_an_unknown_skill_lists_available_skills(self, tmp_path):
        model = ScriptedModel("$ skill cooking", "I do not have that skill.")
        agent = _agent(tmp_path, model)

        await agent.answer(_from_ann("open the cooking skill"))

        tool_result = model.requests[1][-1]["content"]
        assert "no skill 'cooking'" in tool_result
        assert "Skills:" in tool_result

    def test_malformed_skill_files_are_skipped_while_valid_ones_load(self, tmp_path):
        for folder, body in (
            ("no-frontmatter", "# Just markdown\n"),
            ("bad-yaml", "---\nname: [unclosed\n---\nbody\n"),
            ("bad-name", "---\nname: Bad_Name\ndescription: uppercase not allowed\n---\nbody\n"),
            ("no-desc", "---\nname: valid-name\ndescription: ''\n---\nbody\n"),
            ("good", "---\nname: kitchen-help\ndescription: How to help in the kitchen.\n---\nCook."),
        ):
            d = tmp_path / folder
            d.mkdir()
            (d / "SKILL.md").write_text(body, encoding="utf-8")

        skills = Skills.discover([tmp_path])

        assert skills.names() == ["kitchen-help"]


# ── Reminders ─────────────────────────────────────────────────────────────

class TestRemindToolValidationAndSpokenFailure:

    async def test_spoken_entry_failure_is_noted_without_failing_the_reminder(self, tmp_path):
        calls = []

        class FailingSpokenRunner:
            async def run(self, argv, *, person="", audience=()):
                if argv[:3] == ["core", "schedule", "list"]:
                    return "Nothing scheduled.", 0
                calls.append(argv)
                if len(calls) == 1:
                    return "Added remind-ann-123456", 0
                return "speaker offline", 1

        model = ScriptedModel(
            ("remind", {"action": "add", "text": "Tea", "in_minutes": 5.0}),
            "Reminder set.",
        )
        agent = _agent(tmp_path, model, runner=FailingSpokenRunner(), speaker=Speaker())

        await agent.answer(_from_ann("remind me in 5 minutes about tea"))

        tool_result = model.requests[1][-1]["content"]
        assert "Added remind-ann-123456" in tool_result
        assert "(Not said in the house: speaker offline)" in tool_result
        assert calls[0][4] == "in 5m"

    async def test_invalid_remind_fields_report_clear_errors(self, tmp_path):
        bad_calls = [
            {"action": "remove"},
            {"action": "snooze", "text": "Tea", "in_minutes": 5},
            {"action": "add", "text": "Tea", "at": "2026-11-03T08:00", "in_minutes": 10},
            {"action": "add", "text": "Tea", "at": "2026-02-30T08:00"},
            {"action": "add", "text": True, "in_minutes": 5},
        ]
        for fields in bad_calls:
            model = ScriptedModel(("remind", fields), "Sorry, I could not set that.")
            agent = _agent(tmp_path / str(abs(hash(str(fields)))), model)

            await agent.answer(_from_ann("set a reminder"))

            tool_result = model.requests[1][-1]["content"]
            assert tool_result.startswith("Error:"), (fields, tool_result)


# ── Voice messages ────────────────────────────────────────────────────────

class TestVoiceMessageFields:

    def test_truncated_ogg_page_omits_duration(self):
        # Valid OggS magic + 27-byte header declaring 10 segments, but buffer ends early.
        truncated = b"OggS" + bytes(22) + bytes([10]) + bytes(3)

        assert voice_message.opus_milliseconds(truncated) is None
        assert voice_message.voice_message_fields(truncated) == {"org.matrix.msc3245.voice": {}}

    def test_voice_message_doctest_examples_pass(self):
        failures, attempted = doctest.testmod(voice_message)
        assert attempted >= 4 and failures == 0
