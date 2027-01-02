"""The agent's client of the memory's lists API, against a running memory.

What another call can repair comes back as a sentence for the model. Everything else is an `OSError`.
"""

from __future__ import annotations

import pytest

from stacklets.agent.bot.memory_clients.lists_client import ListsClient
from tests.loopback import a_closed_port
from tests.memory.unit.instance import AGENT_TOKEN, running_memory

from .home_seed import list_page

MILK = {"action": "tick", "list": "groceries", "items": ["Milk"]}
SEED = {"family/lists/groceries.md": list_page("groceries", "Groceries", "Milk")}


@pytest.fixture
def memory(tmp_path):
    with running_memory(tmp_path, SEED) as running:
        yield running


async def test_a_tick_is_the_persons_commit(memory):
    lists = ListsClient.from_env({"MEMORY_API_URL": memory.curator, "MEMORY_AGENT_TOKEN": AGENT_TOKEN})

    answer = await lists.change(MILK, person="homer", audience=("homer", "marge"))

    assert [c["item"] for c in answer["changes"]] == ["Milk"]
    assert memory.authors() == ["homer <homer@simpson>"]


async def test_a_list_that_is_not_there_is_a_sentence_for_the_model(memory):
    lists = ListsClient(memory.curator, token=AGENT_TOKEN)

    answer = await lists.change({**MILK, "list": "camping"}, person="homer", audience=("homer",))

    assert list(answer) == ["refused"] and "groceries" in answer["refused"]


async def test_a_change_of_the_calendar_is_left_to_the_command(memory):
    memory.edited_in_forgejo({"family/lists/dates.md": list_page("dates", "Dates", "Dentist", kind="calendar")})
    lists = ListsClient(memory.curator, token=AGENT_TOKEN)

    answer = await lists.change({"action": "remove", "list": "dates", "items": ["Dentist"]},
                                person="homer", audience=("homer",))

    assert answer == {"on_calendar": True} and "Dentist" in memory.text("family/lists/dates.md")


@pytest.mark.parametrize("token, person, audience", [
    pytest.param("", "homer", ("homer",), id="no token"),
    pytest.param(AGENT_TOKEN, "homer", (), id="nobody in the room"),
    pytest.param(AGENT_TOKEN, "", ("homer",), id="nobody asked"),
    pytest.param(AGENT_TOKEN, "marge", ("homer",), id="a person who is not in the room"),
])
async def test_a_turn_without_its_people_changes_nothing(memory, token, person, audience):
    lists = ListsClient(memory.curator, token=token)

    with pytest.raises(OSError):
        await lists.change(MILK, person=person, audience=audience)
    assert memory.new_commits() == []


async def test_a_memory_that_is_down_is_an_error():
    lists = ListsClient(f"http://127.0.0.1:{a_closed_port()}", token=AGENT_TOKEN)

    with pytest.raises(OSError):
        await lists.change(MILK, person="homer", audience=("homer",))
