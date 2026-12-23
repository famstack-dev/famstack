"""The family context the agent's shared prompt is filled with.

Calibration fills the part of the prompt every room shares with stable
facts (`bot.cards_api`): who is who, the lists, the topics. The
model passes those names on to `stack memory card` and `stack memory
list`. Each must therefore be the name that command takes. Cards carry ids of
their own since ADR-016 (`person-homer`). A list is still opened by its
name (`memory list show market`).

The facts come from famstack's memory through its cards API, which the
curator serves on the stack network. Here that API is famstack's own
(`stacklets/memory/cards_api.py`), over real HTTP. It reads a git vault
that holds the Simpsons' cards. What the agent reads is what memory
answers, not a stand-in written next to the code that reads it.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest

from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, STACKY  # noqa: E402,F401

from stacklets.agent.bot.cards_api import CardsAPI, shared_context  # noqa: E402
from stack.stacklet_code import import_stacklets  # noqa: E402

import_stacklets([_REPO / "stacklets"])

from stacklets.memory.cards_api import CardsAPI as MemoryCards, serve  # noqa: E402


def _card(vault: Path, rel: str, **fields) -> None:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "".join(f"{k}: {v}\n" for k, v in fields.items())
    path.write_text(f"---\n{head}---\n")


def _committed(vault: Path) -> Path:
    git = ["git", "-C", str(vault), "-c", "user.name=homer", "-c", "user.email=homer@simpson"]
    subprocess.run(["git", "init", "-q", str(vault)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "the Simpsons"], check=True)
    return vault


@pytest.fixture
def memory(tmp_path):
    """The family's memory as the curator serves it: the Simpsons, with
    one list of Homer's own and an archived list of the family's."""
    vault = tmp_path / "vault"
    _card(vault, "family/people/homer.md", card_id="person-homer", type="person",
          title="Homer Simpson", aliases="[Homie, Dad]")
    _card(vault, "family/people/lisa.md", card_id="person-lisa", type="person", title="Lisa Simpson")
    _card(vault, "family/lists/market.md", card_id="list-market", type="list", title="Farmers market")
    _card(vault, "family/lists/archive/fasching.md", card_id="list-fasching", type="list",
          title="Fasching")
    _card(vault, "homer/lists/donuts.md", card_id="list-donuts", type="list", title="Donuts")
    _card(vault, "family/camping/topic.md", card_id="topic-camping", type="topic", title="Camping")
    server = serve(MemoryCards(vault=_committed(vault)), host="127.0.0.1", port=0)
    yield CardsAPI(f"http://127.0.0.1:{server.server_address[1]}")
    # `shutdown` waits out the server's half-second poll, and nothing needs to wait for it.
    threading.Thread(target=server.shutdown, daemon=True).start()


def test_cards_with_ids_of_their_own_are_named_as_the_commands_take_them(memory):
    lines = shared_context(memory)

    assert "- person-homer: Homer Simpson, also Homie, Dad" in lines
    assert "- list market: Farmers market" in lines
    assert "- topic-camping: Camping" in lines


def test_only_the_familys_own_cards_reach_the_prompt_every_room_shares(memory):
    """Homer's own list is his: the prompt goes to every room, Lisa's too.
    An archived list is done with, and is left out as well."""
    facts = "\n".join(shared_context(memory))

    assert "donuts" not in facts.lower()
    assert "fasching" not in facts.lower()


def test_the_facts_come_in_the_same_order_every_time(memory):
    """The engine serves the shared prompt from its cache only while it is
    the same, byte for byte."""
    assert shared_context(memory) == shared_context(memory)
    assert shared_context(memory)[:2] == ["- person-homer: Homer Simpson, also Homie, Dad",
                                       "- person-lisa: Lisa Simpson"]


def test_without_an_answer_from_memory_there_are_no_facts_to_read():
    """The curator may still be starting when the agent does."""
    with pytest.raises(OSError):
        shared_context(CardsAPI("http://127.0.0.1:9", timeout=1))
