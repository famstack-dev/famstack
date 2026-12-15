"""A list Stacky starts with items holds those items.

Marge tells Stacky: "Liste mit Milch und Brot". Stacky calls the
`list_edit` tool with `op=create` and both items. The list that results
holds Milch and Brot as open items, and its description is empty: an item
never lands in the description.

Driven as the agent runs it: the tool starts the real `stack` shim, the
host API decides each line, and the line runs on a fabricated memory (the
Simpsons, `running_memory`).

What holds:

  1. Given a create with two items, then the list holds both items.
  2. Given a create with two items, then the description holds no item.
  3. Given a create without items, then the list is empty, as before.
  4. Given a create the store refuses (the name is taken), then no item
     lands on the list that already exists.
  5. Given a create whose items fail to go in, then the answer says the
     list was started, so a retry adds the items instead of a second list.
"""

from __future__ import annotations

import asyncio
import sys

import pytest

from stack.lists import read_list
from tests.memory.unit.instance import running_memory
from tests.unit.stacklets.stacky_in_a_room import Room

MARGES_CHAT = Room("!marge-chat:simpson", ("marge",), "marge")

SEED = {"family/people/marge.md":
        "---\ntype: person\ncard_id: person-marge\ntitle: Marge Simpson\naccount: marge\n---\n"}

EXISTING = ("---\ntype: list\ncard_id: list-einkauf\ntitle: Einkauf\n---\n\n"
            "- [ ] Eier\n")


@pytest.fixture
def memory(tmp_path):
    """The Simpsons' memory, with Marge and one list of the family's."""
    with running_memory(tmp_path, {**SEED, "family/lists/einkauf.md": EXISTING}) as running:
        yield running


def creates(stacky, **fields) -> str:
    """What the `list_edit` tool answers to a create with `fields`, in Marge's chat."""
    stacky.in_room(MARGES_CHAT)
    return asyncio.run(sys.modules["list_tool"].ListEditTool().execute(op="create", **fields))


def the_list(memory, slug: str):
    """The list `slug` as the memory holds it now."""
    return read_list(memory.text(f"family/lists/{slug}.md"), path=f"family/lists/{slug}.md")


def test_a_list_created_with_items_holds_them(memory, stacky):
    """Given a create with two items, the list holds both and the description none.

    The model fills `items` with what the person named. The store's create
    verb takes no items, so they have to follow through `add`.
    """
    creates(stacky, title="Einkaufsliste", items=["Milch", "Brot"])
    made = the_list(memory, "einkaufsliste")
    assert [item.text for item in made.items] == ["Milch", "Brot"]
    assert not any(word in made.description for word in ("Milch", "Brot"))


def test_a_list_created_without_items_is_empty(memory, stacky):
    """Given a create with no items, the list starts empty."""
    creates(stacky, title="Packliste")
    assert the_list(memory, "packliste").items == []


def test_a_refused_create_adds_no_item_to_the_list_that_exists(memory, stacky):
    """Given a name that is taken, the items do not land on the list already there."""
    creates(stacky, list="einkauf", title="Einkauf", items=["Milch"])
    assert [item.text for item in the_list(memory, "einkauf").items] == ["Eier"]


def test_a_failed_add_after_the_create_says_the_list_exists(memory, stacky, monkeypatch):
    """Given the add step crashes after the create, the answer names the new list.

    Without it the answer reads as a failed create: the model creates again,
    the name is taken, and the family keeps an empty list.
    """
    tool = sys.modules["list_tool"]
    real_run = tool._run

    async def add_crashes(args, env):
        if args[:4] == ["stack", "memory", "list", "add"]:
            return 2, "", "timed out"
        return await real_run(args, env)

    monkeypatch.setattr(tool, "_run", add_crashes)
    answer = creates(stacky, title="Einkaufsliste", items=["Milch"])
    assert not answer.startswith("Error")
    assert "adding the items failed" in answer
    assert the_list(memory, "einkaufsliste").items == []
