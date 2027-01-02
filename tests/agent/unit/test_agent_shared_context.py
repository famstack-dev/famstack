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

from stack.stack import Stack  # noqa: E402
from stacklets.agent.bot.memory_clients.cards_api import CardsAPI, match_person, shared_context  # noqa: E402
from stacklets.agent.bot.memory_context import MemoryContext  # noqa: E402
from stacklets.agent.familiar import Message  # noqa: E402
from stack.stacklet_code import import_stacklets  # noqa: E402

import_stacklets([_REPO / "stacklets"])

from stacklets.memory.cards_api import CardsAPI as MemoryCards  # noqa: E402
from stacklets.memory.http_server import serve  # noqa: E402
from tests.memory.unit.instance import AGENT_TOKEN  # noqa: E402
from tests.memory.unit.tokens import TOKENS  # noqa: E402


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
    server = serve(MemoryCards(vault=_committed(vault)), tokens=TOKENS, host="127.0.0.1", port=0)
    yield CardsAPI(f"http://127.0.0.1:{server.server_address[1]}", token=AGENT_TOKEN)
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


def test_a_name_two_people_share_is_on_nobodys_line(tmp_path):
    """Marge and Jacqueline are both "Mama", in a different spelling.

    A line that names her would let the model pick one of them. Without it,
    the model passes "Mama" on, and `send` asks which person is meant. Names
    that one person has stay."""
    vault = tmp_path / "vault"
    _card(vault, "family/people/jacqueline.md", card_id="person-jacqueline", type="person",
          title="Jacqueline Bouvier", aliases="[mama]")
    _card(vault, "family/people/marge.md", card_id="person-marge", type="person",
          title="Marge Simpson", aliases="[Mama, Midge]")
    server = serve(MemoryCards(vault=_committed(vault)), tokens=TOKENS, host="127.0.0.1", port=0)
    try:
        lines = shared_context(CardsAPI(f"http://127.0.0.1:{server.server_address[1]}", token=AGENT_TOKEN))
    finally:
        threading.Thread(target=server.shutdown, daemon=True).start()

    assert lines == ["- person-jacqueline: Jacqueline Bouvier",
                     "- person-marge: Marge Simpson, also Midge"]


def test_without_an_answer_from_memory_there_are_no_facts_to_read():
    """The curator may still be starting when the agent does."""
    with pytest.raises(OSError):
        shared_context(CardsAPI("http://127.0.0.1:9", token=AGENT_TOKEN, timeout=1))


def test_a_refused_token_is_an_error_and_never_an_empty_family(memory):
    """A caller that got `[]` would fill the prompt with a family of nobody."""
    with pytest.raises(OSError):
        shared_context(CardsAPI(memory.url, token="outdated"))


def test_a_person_card_in_somebodys_own_folder_is_in_the_people_list(tmp_path):
    """Given Moe's card in Homer's folder, every room knows who Moe is and what else he is called."""
    vault = tmp_path / "vault"
    _card(vault, "family/people/homer.md", card_id="person-homer", type="person", title="Homer Simpson")
    _card(vault, "homer/people/moe.md", card_id="person-moe", type="person", title="Moe Szyslak",
          aliases="[Barkeeper]")
    server = serve(MemoryCards(vault=_committed(vault)), tokens=TOKENS, host="127.0.0.1", port=0)
    api = CardsAPI(f"http://127.0.0.1:{server.server_address[1]}", token=AGENT_TOKEN)
    try:
        people, lines = api.family(), shared_context(api)
        speaker = api.for_room(("homer", "bart")).person("moe")
    finally:
        threading.Thread(target=server.shutdown, daemon=True).start()

    assert [person["title"] for person in people] == ["Homer Simpson", "Moe Szyslak"]
    assert [person["title"] for person in match_person("barkeeper", people)] == ["Moe Szyslak"]
    assert lines == ["- person-homer: Homer Simpson", "- person-moe: Moe Szyslak, also Barkeeper"]
    assert speaker["title"] == "Moe Szyslak"


# ── A shared bucket of another name ──────────────────────────────────────

@pytest.fixture
def simpsons_bucket(tmp_path):
    """The address of a memory whose `[core] shared_bucket` is `simpsons`."""
    vault = tmp_path / "vault"
    _card(vault, "simpsons/people/homer.md", card_id="person-homer", type="person",
          title="Homer Simpson")
    _card(vault, "simpsons/lists/packing.md", card_id="list-packing", type="list",
          title="Packing", topics="[camping]")
    with (vault / "simpsons/lists/packing.md").open("a") as page:
        page.write("\n- [ ] Tent\n")
    _card(vault, "simpsons/camping/topic.md", card_id="topic-camping", type="topic", title="Camping")
    _card(vault, "homer/lists/donuts.md", card_id="list-donuts", type="list", title="Donuts")
    server = serve(MemoryCards(vault=_committed(vault), shared_bucket="simpsons"), tokens=TOKENS,
                   host="127.0.0.1", port=0)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.shutdown, daemon=True).start()


async def test_the_lists_and_topics_of_a_bucket_of_another_name_are_known(
        simpsons_bucket, monkeypatch):
    """Given `[core] shared_bucket = "simpsons"`, the prompt names its list and topic.

    A room's brief names them too. Homer's own list stays out."""
    monkeypatch.setenv("MEMORY_API_URL", simpsons_bucket)
    monkeypatch.setenv("MEMORY_AGENT_TOKEN", AGENT_TOKEN)
    monkeypatch.setenv("SHARED_BUCKET", "simpsons")
    context = MemoryContext.from_env()
    message = Message(room="!camping:simpson", sender="@homer:simpson", text="hi",
                      audience=("homer", "marge"), room_name="Topic: Camping")

    assert await context.shared_context() == [
        "- person-homer: Homer Simpson", "- list packing: Packing", "- topic-camping: Camping"]
    await context.list_titles(message)
    brief = "\n".join(await context.message_context(message))
    assert "stack memory topic camping" in brief and "packing" in brief


@pytest.mark.parametrize("core, bucket", [('shared_bucket = "simpsons"\n', "simpsons"),
                                          ("", "family")])
def test_the_agents_container_gets_the_shared_bucket(tmp_path, core, bucket):
    """`stack up agent` renders `[core] shared_bucket` into the agent's
    environment, and compose hands the container that value."""
    (tmp_path / ".stack").mkdir()
    (tmp_path / "stack.toml").write_text(f'[core]\ndata_dir = "{tmp_path / "data"}"\n{core}')
    stack = Stack(_REPO, tmp_path / "data", instance_dir=tmp_path)

    assert stack.env("agent")["SHARED_BUCKET"] == bucket
    compose = (FAMILIAR / "docker-compose.yml").read_text()
    assert "      SHARED_BUCKET: ${SHARED_BUCKET}\n" in compose
