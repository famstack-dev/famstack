"""`stack memory list tick` and `remove`: which item a short name means.

Marge runs the command as `./stack memory list` does, through
`Stack.run_cli_command`, against a fabricated memory (`running_memory`).
A test reads back the list page, because a wrong tick or removal is what
the family would see. The data is the Simpsons' shopping lists.
"""

from __future__ import annotations

import pytest

from tests.memory.unit.instance import running_memory

LIST = "family/lists/einkaufsliste.md"
PERSON = "family/people/marge.md"
PEOPLE = {PERSON: "---\ntype: person\ntitle: Marge Simpson\naccount: marge\n---\n"}


def groceries(*items: str) -> str:
    body = "".join(f"- [ ] {item}\n" for item in items)
    return f"---\ntype: list\ncard_id: list-einkaufsliste\ntitle: Einkaufsliste\n---\n\n# Einkaufsliste\n\n{body}"


def memory_with(tmp_path, *items: str):
    return running_memory(tmp_path, {**PEOPLE, LIST: groceries(*items)}, seeded_by="marge",
                          seeded_as="chore(lists): marge started the list")


def lines(memory) -> list[str]:
    return [ln for ln in memory.page(LIST).splitlines() if ln.startswith("- [")]


def test_a_name_at_the_start_of_one_item_and_inside_another_is_refused(tmp_path):
    """Given "Milch 1,5 %" and "Hafermilch", when Marge ticks "Milch", then
    nothing is ticked and she is told both candidates.

    Ticking either one for "Milch" could hide a thing the family still needs.
    """
    with memory_with(tmp_path, "Milch 1,5 %", "Hafermilch") as memory:
        marge = memory.person("marge")
        before = memory.page(LIST)
        marge.runs("memory", "list", ["tick", "einkaufsliste", "Milch", "--as", "marge"])

        assert memory.page(LIST) == before
        assert marge.was_told("Milch 1,5 %", "Hafermilch")


def test_a_name_that_fits_several_items_is_not_removed(tmp_path):
    """Given "Milch 1,5 %" and "Hafermilch", when Marge removes "Milch", then
    both items stay and she is told both candidates."""
    with memory_with(tmp_path, "Milch 1,5 %", "Hafermilch", "Butter") as memory:
        marge = memory.person("marge")
        marge.runs("memory", "list", ["remove", "einkaufsliste", "Milch", "--as", "marge"])

        assert lines(memory) == ["- [ ] Milch 1,5 %", "- [ ] Hafermilch", "- [ ] Butter"]
        assert marge.was_told("Milch 1,5 %", "Hafermilch")


def test_two_items_starting_with_the_name_are_refused_with_both_names(tmp_path):
    """Given "Milch 1,5 %" and "Milch laktosefrei", when Marge ticks "Milch",
    then nothing changes and she is told both candidates.

    A wrong tick is worse than a question.
    """
    with memory_with(tmp_path, "Milch 1,5 %", "Milch laktosefrei") as memory:
        marge = memory.person("marge")
        before = memory.page(LIST)
        marge.runs("memory", "list", ["tick", "einkaufsliste", "Milch", "--as", "marge"])

        assert memory.page(LIST) == before
        assert marge.was_told("Milch 1,5 %", "Milch laktosefrei")
        assert memory.new_commits() == []


@pytest.mark.parametrize("named", ["Broetchen", "brötchen,", "BROETCHEN"])
def test_umlaut_spelling_and_punctuation_do_not_stop_a_match(tmp_path, named):
    """Given "Brötchen" and "Butter", when Marge names the rolls as "Broetchen",
    "brötchen," or in capitals, then the rolls are ticked and the butter is not."""
    with memory_with(tmp_path, "Brötchen", "Butter") as memory:
        memory.person("marge").runs("memory", "list", ["tick", "einkaufsliste", named, "--as", "marge"])

        ticked, other = lines(memory)
        assert ticked.startswith("- [x] Brötchen")
        assert other == "- [ ] Butter"


# ── A list named with an umlaut ─────────────────────────────────────────

FRIDGE = "family/lists/kuhlschrank.md"


def test_a_list_named_with_an_umlaut_is_created_and_found_by_the_same_spelling(tmp_path):
    """Given no list Kühlschrank, when Marge creates `kühlschrank` and then
    adds "Milch" to `kühlschrank`, then the list `kuhlschrank` holds "Milch"."""
    with memory_with(tmp_path, "Butter") as memory:
        marge = memory.person("marge")
        made = marge.runs("memory", "list",
                          ["create", "kühlschrank", "--title", "Kühlschrank", "--as", "marge"])
        assert "error" not in made, made
        assert "kuhlschrank" in str(made)

        added = marge.runs("memory", "list", ["add", "kühlschrank", "Milch", "--as", "marge"])
        assert "error" not in added, added
        assert "Milch" in memory.page(FRIDGE)


def test_a_name_of_only_signs_is_still_refused(tmp_path):
    with memory_with(tmp_path, "Butter") as memory:
        made = memory.person("marge").runs("memory", "list",
                                           ["create", "!!!", "--title", "Kühlschrank", "--as", "marge"])
        assert "error" in made
