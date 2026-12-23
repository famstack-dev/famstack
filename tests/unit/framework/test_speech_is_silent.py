"""`stack.profile.speech_is_silent`: whether nothing in the stack speaks.

The agent's command list leaves out `ai say` with this rule. These tests
pin every reason for silence in one place: speech switched off, speech off
for this run, and no AI at all.
"""

from __future__ import annotations

import pytest

from stack.profile import speech_is_silent


@pytest.mark.parametrize("config", [
    {"ai": {"speech": False}},
    {"ai": {"provider": "none"}},
    {"ai": {"provider": "none", "speech": True}},
])
def test_speech_off_or_no_ai_is_silent(config):
    assert speech_is_silent(config)


def test_speech_off_for_this_run_is_silent(monkeypatch):
    """`stack up ai --no-voice` sets `STACK_AI_NO_VOICE=1` for its run."""
    monkeypatch.setenv("STACK_AI_NO_VOICE", "1")

    assert speech_is_silent({"ai": {}})


@pytest.mark.parametrize("config", [{}, {"ai": {}}, {"ai": {"provider": "managed"}}])
def test_an_ai_with_speech_on_is_not_silent(config, monkeypatch):
    monkeypatch.delenv("STACK_AI_NO_VOICE", raising=False)

    assert not speech_is_silent(config)
