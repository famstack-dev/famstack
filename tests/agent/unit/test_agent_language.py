"""Language as data: what familiar reads and says comes from `phrases/<language>.toml`.

German and English are both first class, and no sentence a person hears
is written in Python (familiar's `AGENTS.md`, principle 6).
"""

from __future__ import annotations

import doctest

from .paths import FAMILIAR, FAMSTACK as _REPO  # noqa: E402,F401

import stacklets.agent.familiar.loop.loop as loop  # noqa: E402
import stacklets.agent.familiar.presence.fillers as fillers  # noqa: E402
from stacklets.agent.familiar.kernel.language import LANGUAGES, Languages  # noqa: E402


def test_the_call_cap_answers_in_the_turns_language():
    assert LANGUAGES.text("cap", "de").startswith("Das habe ich nicht rechtzeitig geschafft.")
    assert LANGUAGES.text("cap", "en") == loop.CAP_ANSWER
    assert LANGUAGES.text("cap", "fr") == loop.CAP_ANSWER  # English until French has its own


def test_a_language_file_brings_its_words_and_formats(tmp_path):
    (tmp_path / "en.toml").write_text('[format]\nand = "and"\n', encoding="utf-8")
    (tmp_path / "nl.toml").write_text(
        '[words]\ncalendar = [\'\\bagenda\\b\']\n[format]\nand = "en"\n', encoding="utf-8")
    languages = Languages.load(tmp_path)

    assert languages.format("and", "nl") == "en"
    assert languages.format("and", "sv") == "and"
    assert "agenda" in languages.words("calendar")


def test_the_examples_in_the_modules_run():
    assert doctest.testmod(fillers).failed == 0
    assert doctest.testmod(loop).failed == 0
