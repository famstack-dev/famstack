"""Who a name means, before the agent sends that person something.

The family names a person by first name, full name or alias. The shared
prompt shows the model the card id. `match_person` gives everyone a name
fits, because a name that fits two people must become a question and never a
guess. Each person carries the chat account a message goes to.

The people come from memory's own cards API over HTTP, which reads a git
vault with made-up person cards.
"""

from __future__ import annotations

import threading

import pytest

from stacklets.agent.bot.memory_clients.cards_api import CardsAPI, match_person
from stacklets.memory.cards_api import CardsAPI as MemoryCards
from stacklets.memory.http_server import serve
from tests.memory.unit.instance import AGENT_TOKEN
from tests.memory.unit.tokens import TOKENS

from .test_agent_shared_context import _card, _committed


@pytest.fixture(scope="module")
def family(tmp_path_factory):
    """The Simpsons as the bot reads them. Marge and Jacqueline are both "Mama",
    and Maggie has no account."""
    vault = tmp_path_factory.mktemp("memory") / "vault"
    _card(vault, "family/people/homer.md", card_id="person-homer", type="person",
          title="Homer Simpson", account="homer")
    _card(vault, "family/people/marge.md", card_id="person-marge", type="person",
          title="Marge Simpson", aliases='[Mama, " Midge "]', account="marge")
    _card(vault, "family/people/jacqueline.md", card_id="person-jacqueline", type="person",
          title="Jacqueline Bouvier", aliases="[Mama]", account="grandma")
    _card(vault, "family/people/maggie.md", card_id="person-maggie", type="person",
          title="Maggie Simpson")
    server = serve(MemoryCards(vault=_committed(vault)), tokens=TOKENS, host="127.0.0.1", port=0)
    yield CardsAPI(f"http://127.0.0.1:{server.server_address[1]}", token=AGENT_TOKEN).family()
    threading.Thread(target=server.shutdown, daemon=True).start()


@pytest.mark.parametrize("name", [
    "Marge", "marge", " MARGE ", "Marge Simpson", "midge", "person-marge"])
def test_every_name_of_a_person_means_them_alone(family, name):
    """Any name Marge goes by gives only her. Her account comes with her."""
    assert [(p["title"], p["meta"].get("account")) for p in match_person(name, family)] == [
        ("Marge Simpson", "marge")]


def test_a_name_that_fits_two_people_gives_both(family):
    """An alias of two people gives both. The agent can then ask which one."""
    assert {p["title"] for p in match_person("mama", family)} == {
        "Marge Simpson", "Jacqueline Bouvier"}


@pytest.mark.parametrize("name", ["Ned", "Simpson", "Mar", "", " "])
def test_a_name_of_nobody_gives_none(family, name):
    """A neighbour, a surname, part of a name or no name matches nobody."""
    assert match_person(name, family) == []


def test_the_account_is_the_person_cards(family):
    """The account can differ from the card's id, and a person without one has none."""
    accounts = {p["title"]: p["meta"].get("account") for name in ("Jacqueline", "Maggie")
                for p in match_person(name, family)}
    assert accounts == {"Jacqueline Bouvier": "grandma", "Maggie Simpson": None}
