"""`stack memory list tick` and `remove`: which item a short name means.

Marge runs the command as `./stack memory list` does, through
`Stack.run_cli_command`, against a fabricated memory (`running_memory`).
A test reads back the list page, because a wrong tick or removal is what
the family would see. The data is the Simpsons' shopping lists.
"""

from __future__ import annotations

import pytest

from stacklets.agent.familiar.toolbox.changes import Reporter
from stacklets.agent.familiar.toolbox.commands import CommandTable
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


# ── A name found only inside an item ────────────────────────────────────

MARKET = "family/lists/markt.md"
MARKET_LIST = "---\ntype: list\ncard_id: list-markt\ntitle: Markt\n---\n\n# Markt\n"


@pytest.mark.parametrize("name, item, others", [
    ("eggs", "pickled eggs", ["Eier"]),
    ("Milch", "Hafermilch", ["Butter"]),
], ids=["a word of the item", "a part of a word"])
@pytest.mark.parametrize("verb", ["tick", "remove", "move"])
def test_a_name_found_only_inside_an_item_changes_nothing(tmp_path, verb, name, item, others):
    """Given "Eier" and "pickled eggs". When Marge ticks, removes or moves "eggs".
    Then nothing changes. She is told "pickled eggs" and the open items.

    The eggs she bought are on the list as "Eier". A change of the pickled
    eggs would hide a thing the family still needs.
    """
    with memory_with(tmp_path, *others, item) as memory:
        memory.edited_in_forgejo({MARKET: MARKET_LIST})
        marge = memory.person("marge")
        before, commits = memory.page(LIST), memory.new_commits()
        to = ["--to", "markt"] if verb == "move" else []
        answer = marge.runs("memory", "list", [verb, "einkaufsliste", name, *to, "--as", "marge"])

        assert "error" in answer
        assert memory.page(LIST) == before
        assert memory.new_commits() == commits
        assert marge.was_told(item, *others)


def test_a_name_found_only_inside_a_ticked_item_opens_nothing(tmp_path):
    """Given "pickled eggs" ticked, when Marge unticks "eggs", then it stays ticked."""
    with memory_with(tmp_path, "Eier", "pickled eggs") as memory:
        marge = memory.person("marge")
        marge.runs("memory", "list", ["tick", "einkaufsliste", "pickled eggs", "--as", "marge"])
        before = memory.page(LIST)
        marge.runs("memory", "list", ["untick", "einkaufsliste", "eggs", "--as", "marge"])

        assert memory.page(LIST) == before
        assert marge.was_told("pickled eggs")


def test_a_name_found_only_inside_a_ticked_item_is_not_told_as_ticked(tmp_path):
    """Given "pickled eggs" ticked and "Eier" open. When Marge ticks "eggs".
    Then she is refused and told that "Eier" is open.

    "Already ticked" would say that the eggs are done.
    """
    with memory_with(tmp_path, "Eier", "pickled eggs") as memory:
        marge = memory.person("marge")
        marge.runs("memory", "list", ["tick", "einkaufsliste", "pickled eggs", "--as", "marge"])
        answer = marge.runs("memory", "list", ["tick", "einkaufsliste", "eggs", "--as", "marge"])

        assert "error" in answer
        assert marge.was_told("Eier")


def test_a_name_found_only_inside_an_item_is_refused_when_no_list_is_named(tmp_path):
    """Given "pickled eggs" on one list. When Marge ticks "eggs" and names no list.
    Then nothing is ticked."""
    with memory_with(tmp_path, "Eier", "pickled eggs") as memory:
        marge = memory.person("marge")
        before = memory.page(LIST)
        marge.runs("memory", "list", ["tick", "eggs", "--as", "marge"])

        assert memory.page(LIST) == before
        assert marge.was_told("pickled eggs")


@pytest.mark.parametrize("name, item", [
    ("Milch", "Milch (laktosefrei)"),
    ("joghurt", "Joghurt natur"),
    ("pickled eggs", "pickled eggs"),
])
def test_a_name_that_starts_an_item_or_is_its_whole_text_ticks_it(tmp_path, name, item):
    """Given one item that starts with the name. When Marge ticks the name. Then it is ticked."""
    with memory_with(tmp_path, "Eier", item) as memory:
        memory.person("marge").runs("memory", "list", ["tick", "einkaufsliste", name, "--as", "marge"])

        other, ticked = lines(memory)
        assert ticked.startswith(f"- [x] {item}")
        assert other == "- [ ] Eier"


def test_the_refusal_reads_as_the_agents_runtime_expects_it(tmp_path):
    """The runtime turns this text into a question (`familiar/toolbox/changes.py`).
    Change both together."""
    with memory_with(tmp_path, "Eier", "pickled eggs") as memory:
        answer = memory.person("marge").runs("memory", "list",
                                             ["tick", "einkaufsliste", "eggs", "--as", "marge"])

        assert answer["error"] == ("no item called 'eggs' on Einkaufsliste, only 'pickled eggs'. "
                                   "Name the item in full. Open items: Eier; pickled eggs")


def with_dairy(*items: str) -> str:
    """The groceries with a section Dairy, which holds "Butter"."""
    page = groceries(*items).replace("title: Einkaufsliste\n", "title: Einkaufsliste\nsections:\n  - Dairy\n")
    return f"{page}\n## Dairy\n\n- [ ] Butter\n"


@pytest.mark.parametrize("to", [["--section", "Dairy"], ["--to", "Dairy"]], ids=["section", "to"])
@pytest.mark.parametrize("name, items, question", [
    ("eggs", ["Eier", "pickled eggs"], "I found no eggs on the list. Do you mean pickled eggs?"),
    ("Milch", ["Hafermilch", "Mandelmilch"], "Which one do you mean by Milch: Hafermilch or Mandelmilch?"),
], ids=["inside one item", "several items"])
def test_a_move_to_a_section_asks_about_an_unclear_name(tmp_path, to, name, items, question):
    """Given a name that is only inside one item, or fits several. When Marge moves
    it to a section of the same list. Then nothing moves, and the agent's runtime
    reads the refusal as its question."""
    with memory_with(tmp_path, *items) as memory:
        memory.edited_in_forgejo({LIST: with_dairy(*items)})
        before = memory.page(LIST)
        answer = memory.person("marge").runs("memory", "list",
                                             ["move", "einkaufsliste", name, *to, "--as", "marge"])

        assert memory.page(LIST) == before
        changes = Reporter(CommandTable.discover([], tool="stack")).turn("en")
        told = changes.ran(f"memory list move einkaufsliste {name}", False, answer["error"])
        assert changes.asking and told.sentence == question


def test_a_move_to_a_section_still_needs_the_full_name(tmp_path):
    """Given "Milch 1,5 %". When Marge moves "Milch" to a section. Then it stays,
    and she is told the full name."""
    with memory_with(tmp_path, "Milch 1,5 %") as memory:
        memory.edited_in_forgejo({LIST: with_dairy("Milch 1,5 %")})
        marge, before = memory.person("marge"), memory.page(LIST)
        marge.runs("memory", "list", ["move", "einkaufsliste", "Milch", "--section", "Dairy", "--as", "marge"])

        assert memory.page(LIST) == before
        assert marge.was_told("Milch 1,5 %")


# ── A calendar entry named without its time ─────────────────────────────

DATES = "family/lists/dates.md"


def dates(*entries: str) -> dict[str, str]:
    body = "".join(f"- [ ] {entry} 📅 2026-12-29\n" for entry in entries)
    return {DATES: f"---\ntype: list\ncard_id: list-dates\ntitle: Dates\nkind: calendar\n---\n\n{body}"}


@pytest.mark.parametrize("entry, name", [
    ("09:00 Dentist", "Dentist"),
    ("9:00 Dentist", "dentist"),
    ("17:00 Turnen Bart", "Turnen"),
    ("17:00 Uhr Turnen Bart", "Turnen"),
    ("17:00 Turnen Bart", "17:00 Turnen"),
])
def test_a_calendar_entry_is_named_by_its_title_without_its_time(tmp_path, entry, name):
    """Given an entry with a time. When Marge removes it by the start of its title.
    Then it is gone, and the other entry stays."""
    with memory_with(tmp_path, "Butter") as memory:
        memory.edited_in_forgejo(dates(entry, "10:00 Haircut"))
        answer = memory.person("marge").runs("memory", "list",
                                             ["remove", "calendar", name, "--as", "marge"])

        assert "error" not in answer, answer
        assert entry not in memory.page(DATES) and "10:00 Haircut" in memory.page(DATES)


def test_a_word_inside_a_calendar_title_is_still_refused(tmp_path):
    """Given "17:00 Turnen Bart". When Marge removes "Bart". Then the entry stays."""
    with memory_with(tmp_path, "Butter") as memory:
        memory.edited_in_forgejo(dates("17:00 Turnen Bart"))
        marge = memory.person("marge")
        marge.runs("memory", "list", ["remove", "calendar", "Bart", "--as", "marge"])

        assert "17:00 Turnen Bart" in memory.page(DATES)
        assert marge.was_told("17:00 Turnen Bart")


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
