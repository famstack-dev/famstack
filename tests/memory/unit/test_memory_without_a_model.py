"""The curator on an instance without an AI: it works, and asks no model.

An instance whose `[ai] provider` is "none" tells the curator this
(`AI_OFF=true` in its environment). At its start the curator then says once
that the diary and the AI boxes wait for the AI. The night archives the lists,
which needs no model. It starts no diary pass, because that could only fail.

Driven as memory's test instance runs the curator: its own loop, in a process
of its own, with the environment its container has
(`RunningMemory.curators_loop`).
"""

from __future__ import annotations

from .instance import running_memory
from .simpsons_cards import ONTOLOGY, VAULT

SHOPPING = "family/lists/shopping.md"
TICKED = ("---\ntype: list\ncard_id: list-5b0b1a2c3d\ntitle: Shopping\n---\n\n"
          "- [ ] Donuts\n- [x] Duff ✅ 2026-01-02\n")


def test_without_an_ai_the_night_archives_the_lists_and_asks_no_model(tmp_path):
    """Given the AI is off and a list with an item ticked long ago. When the
    curator starts and the night runs, then one log line names what waits for
    the AI. The ticked item is in the list's archive, and the diary is not
    compiled."""
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, SHOPPING: TICKED}) as memory:
        memory.environ["AI_OFF"] = "true"
        said = memory.curators_loop("night", timeout=60)
        left = memory.page(SHOPPING)

    assert said.count("no AI is set up") == 1, said
    assert "Donuts" in left and "Duff" not in left, said
    assert "compiling the diary" not in said and "No AI endpoint" not in said, said
