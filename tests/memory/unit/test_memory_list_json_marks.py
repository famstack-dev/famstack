"""`stack memory list add`: a word with stray JSON marks is refused.

A model can send its arguments as the text of a JSON list. The shell then
splits that text into words such as `[einkaufsliste,` and `Vanilleeis,`.
The family would find those marks on the shopping list.

Marge runs the command as `./stack memory list` does, through
`Stack.run_cli_command`, against a fabricated memory (`running_memory`).
A test reads back the list page, because that is what the family sees.
"""

from __future__ import annotations

import shlex

import pytest

from .test_memory_list_names import LIST, lines, memory_with

# What a model sent in place of the words.
RECORDED = '["einkaufsliste", "Vanilleeis", "passierte Tomaten", "Spülmaschinentabs"]'


def _add(memory, *words: str):
    """Marge's add: what the command returned, and Marge."""
    marge = memory.person("marge")
    return marge.runs("memory", "list", ["add", *words, "--as", "marge"]), marge


def test_a_json_list_as_words_adds_nothing(tmp_path):
    """The refusal names the broken words and says how to send them."""
    with memory_with(tmp_path, "Butter") as memory:
        before = memory.page(LIST)
        answer, marge = _add(memory, *shlex.split(RECORDED))

        assert "error" in answer
        assert marge.was_told("[einkaufsliste,", "Vanilleeis,", "Spülmaschinentabs]", "JSON")
        assert memory.page(LIST) == before
        assert memory.new_commits() == []


@pytest.mark.parametrize("word", ["[Eier", "{Eier", "Eier]", "Eier}", "Eier,", "Eier, ", 'Ei"er'])
def test_one_broken_item_stops_the_whole_add(tmp_path, word):
    """Given a good item next to a broken one, then neither is added."""
    with memory_with(tmp_path, "Butter") as memory:
        answer, marge = _add(memory, "einkaufsliste", "Milch", word)

        assert "error" in answer and marge.was_told(word.strip())
        assert lines(memory) == ["- [ ] Butter"] and memory.new_commits() == []


@pytest.mark.parametrize("name", ["[einkaufsliste", "einkaufsliste,", '"einkaufsliste"'])
def test_a_broken_list_name_is_refused(tmp_path, name):
    with memory_with(tmp_path, "Butter") as memory:
        answer, marge = _add(memory, name, "Milch")

        assert "error" in answer and marge.was_told(name)
        assert lines(memory) == ["- [ ] Butter"] and memory.new_commits() == []


def test_a_date_on_a_persons_own_calendar_is_refused_too(tmp_path):
    with memory_with(tmp_path, "Butter") as memory:
        answer, marge = _add(memory, "calendar", "09:00 Zahnarzt]", "--due", "2099-12-02", "--private")

        assert "error" in answer and marge.was_told("09:00 Zahnarzt]", "JSON")
        assert memory.new_commits() == []


@pytest.mark.parametrize("item", ["Tomaten, passiert", "Milch (laktosefrei)"])
def test_a_comma_inside_and_parentheses_are_part_of_an_item(tmp_path, item):
    with memory_with(tmp_path, "Butter") as memory:
        answer, _ = _add(memory, "einkaufsliste", item)

        assert "error" not in answer, answer
        assert f"- [ ] {item}" in lines(memory)
