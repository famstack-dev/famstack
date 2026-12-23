"""Stacky's profile leaves the choice between items to the stack and the runtime.

The stack decides which items fit a name. It refuses "Milk" when three
items fit: Oat milk, Almond milk and Milk 2%. The runtime asks the person
when the stack refuses (`familiar.toolbox.changes`). The profile must not tell the model to
pick from such a refusal. The test reads the wording, because the wording is the behavior.
"""

from __future__ import annotations

from .paths import STACKY


def _lines() -> list[str]:
    return (STACKY / "AGENTS.md").read_text().splitlines()


def _line_with(*words: str) -> str:
    return next(line for line in _lines() if all(word in line for word in words))


def test_the_refusals_that_name_choices_keep_pick_and_retry():
    line = next(rule for rule in _lines() if "no item|no section|no list" in rule)
    assert "retry" in line and "matches several" not in line and "ambiguous" not in line

