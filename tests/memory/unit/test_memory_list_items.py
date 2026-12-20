"""A tap on a list's page ticks, changes or adds one item, as the person who tapped.

The page sends one change to the curator's own route, `POST /cards/<id>/items`.
It names the item by its place in the list it read and its words.
These tests send it as the page does, through `MemoryAPI`.
The curator runs over memory's test instance (`running_memory`).
They then read what the memory holds: the list file and its commits. The data is the Simpsons'.

- a tap on the box ticks an item and a second tap opens it again, by the person who tapped;
- a change of the words keeps the item's section, person, day and tick;
- an added item is open and sits in the section it was typed under;
- an item that is open already is not added twice;
- a list that moved since the page read it takes the change on the newest version;
- a list that moved so that the place no longer holds the item answers 412, and nothing is written;
- a tap on the second of two items of one name changes the second;
- a change that changes nothing makes no commit.
"""

from __future__ import annotations

import pytest

from stack.memory import Refused
from tests.memory.unit.dsl import commit
from tests.memory.unit.simpsons_cards import ONTOLOGY, VAULT

GROCERIES = "family/lists/groceries.md"
GROCERIES_ID = "list-groceries"
TWO_MILKS = "family/lists/two-milks.md"
SAME_MILK = "family/lists/same-milk.md"
LIST = ("---\ntype: list\ncard_id: list-groceries\ntitle: Groceries\nsections:\n  - Fruit & Veg\n  - Dairy\n---\n\n"
        "## Fruit & Veg\n\n- [ ] Apples [Marge](../people/marge.md) 📅 2026-12-24\n\n"
        "## Dairy\n\n- [ ] Milk\n- [x] Cheese ✅ 2026-12-01\n")
DOUBLE = ("---\ntype: list\ncard_id: list-two-milks\ntitle: Two milks\nsections:\n  - Fruit & Veg\n  - Dairy\n---\n\n"
          "## Fruit & Veg\n\n- [ ] Milk\n\n## Dairy\n\n- [ ] Milk\n")
SAME = "---\ntype: list\ncard_id: list-same-milk\ntitle: Same milk\n---\n\n- [ ] Milk\n- [ ] Milk\n"


@pytest.fixture
def memory(tmp_path):
    from tests.memory.unit.instance import running_memory
    files = {**VAULT, "ontology.toml": ONTOLOGY, GROCERIES: LIST, TWO_MILKS: DOUBLE, SAME_MILK: SAME}
    with running_memory(tmp_path, files, seeded_by="memory-bot", seeded_as="cards: the Simpsons") as running:
        yield running


def tap(memory, change: dict, *, by: str = "bart", card_id: str = GROCERIES_ID, version: str | None = None) -> dict:
    """The page's change, sent on the version the page read unless `version` says otherwise."""
    _, read = memory.api.card(card_id)
    return memory.api.items(card_id, change, version=version or read, by=by)


def test_a_tap_on_the_box_ticks_an_item_and_a_second_tap_opens_it_again(memory):
    """Given the Groceries list. When Bart taps the box of "Milk" and taps it again.
    Then it is ticked by him, and then open again.

    Each tap is one commit by Bart whose subject says what he did."""
    tap(memory, {"op": "tick", "index": 1, "text": "Milk"})

    assert "- [x] Milk ✅" in memory.page(GROCERIES)
    assert memory.new_commits() == [commit(by="bart", saying="chore(lists): bart ticked off Milk on Groceries")]

    tap(memory, {"op": "untick", "index": 1, "text": "Milk"})

    assert "- [ ] Milk\n" in memory.page(GROCERIES)
    assert memory.new_commits()[-1] == commit(by="bart", saying="chore(lists): bart reopened Milk on Groceries")


def test_a_change_of_the_words_keeps_the_rest_of_the_item(memory):
    """Given "Apples" for Marge, due on 24 December. When Bart changes it to "Apples, green".
    Then the section, the person and the day stay."""
    tap(memory, {"op": "rename", "index": 0, "text": "Apples", "to": "Apples, green"})

    page = memory.page(GROCERIES)
    assert "## Fruit & Veg\n\n- [ ] Apples, green [Marge](../people/marge.md) 📅 2026-12-24" in page


def test_a_change_of_the_words_of_a_ticked_item_keeps_its_tick(memory):
    """Given "Cheese", ticked on 1 December. When Bart changes it to "Cheese, grated".
    Then it is still ticked on that day."""
    tap(memory, {"op": "rename", "index": 2, "text": "Cheese", "to": "Cheese, grated"})

    assert "- [x] Cheese, grated ✅ 2026-12-01" in memory.page(GROCERIES)


def test_an_item_that_is_open_already_is_not_added_twice(memory):
    """Given an open "Milk". When Bart adds "milk". Then the add is refused and nothing is written."""
    with pytest.raises(Refused) as refusal:
        tap(memory, {"op": "add", "text": "milk", "section": "Dairy"})

    assert refusal.value.status == 409
    assert "milk is already on Groceries" in str(refusal.value)
    assert memory.page(GROCERIES).count("Milk") == 1
    assert memory.new_commits() == []


def test_an_added_item_is_open_in_the_section_it_was_typed_under(memory):
    """Given the Dairy section. When Bart adds "Butter" under it. Then "Butter" is open in Dairy."""
    tap(memory, {"op": "add", "text": "Butter", "section": "dairy"})

    page = memory.page(GROCERIES)
    assert page.index("- [ ] Butter") > page.index("## Dairy")
    assert "- [ ] Butter" in page.split("## Dairy")[1]


def test_a_list_that_moved_since_the_page_read_it_takes_the_tick_on_the_newest_version(memory):
    """Given Bart's page read the list. When Marge adds "Butter" and Bart ticks "Milk" on the old version.
    Then "Milk" is ticked and "Butter" is still there."""
    _, old = memory.api.card(GROCERIES_ID)
    tap(memory, {"op": "add", "text": "Butter", "section": "Dairy"}, by="marge")

    tap(memory, {"op": "tick", "index": 1, "text": "Milk"}, version=old)

    page = memory.page(GROCERIES)
    assert "- [x] Milk" in page and "- [ ] Butter" in page


def test_a_list_that_moved_so_the_place_no_longer_holds_the_item_answers_412(memory):
    """Given Bart's page read the list. When Marge changes "Milk" to "Oat milk" and Bart ticks "Milk" on the old version.
    Then the answer is 412 and nothing is ticked."""
    _, old = memory.api.card(GROCERIES_ID)
    tap(memory, {"op": "rename", "index": 1, "text": "Milk", "to": "Oat milk"}, by="marge")
    before = memory.page(GROCERIES)

    with pytest.raises(Refused) as refusal:
        tap(memory, {"op": "tick", "index": 1, "text": "Milk"}, version=old)

    assert refusal.value.status == 412
    assert memory.page(GROCERIES) == before


def test_a_tap_on_the_second_milk_ticks_the_second(memory):
    """Given two open items "Milk", in Fruit & Veg and in Dairy. When Bart taps the second.
    Then only the "Milk" in Dairy is ticked."""
    tap(memory, {"op": "tick", "index": 1, "text": "Milk"}, card_id="list-two-milks")

    fruit, dairy = memory.page(TWO_MILKS).split("## Dairy")
    assert "- [ ] Milk" in fruit and "- [x] Milk" in dairy


def test_a_tap_on_the_second_of_two_equal_lines_ticks_the_second(memory):
    """Given "Milk" written twice in the same way. When Bart taps the second.
    Then the second is ticked, because the page names the line it shows."""
    tap(memory, {"op": "tick", "index": 1, "text": "Milk"}, card_id="list-same-milk")

    first, second = memory.page(SAME_MILK).splitlines()[-2:]
    assert first == "- [ ] Milk" and second.startswith("- [x] Milk")


def test_a_change_that_changes_nothing_makes_no_commit(memory):
    """Given "Cheese" is ticked. When Bart ticks "Cheese". Then nothing is written."""
    tap(memory, {"op": "tick", "index": 2, "text": "Cheese"})

    assert memory.new_commits() == []


def test_a_card_that_is_no_list_is_refused(memory):
    """Given a note. When a change of an item is sent to it. Then it is refused and nothing is written."""
    with pytest.raises(Refused) as refusal:
        memory.api.items("note-7f3a9c21e4", {"op": "add", "text": "Butter"}, version='"x"', by="bart")

    assert refusal.value.status == 409
    assert memory.new_commits() == []
