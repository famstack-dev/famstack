"""Which items of a list a spoken name means for a tick (`memory.lists.changes.match`)."""

from __future__ import annotations

import pytest

from stacklets.memory.lists.changes import Found, ListFile, match


def _pool(*lines: str, kind: str = "todo", slug: str = "einkauf") -> list[Found]:
    """The items of a list, one for each line: "x Milch" is ticked, any other is open."""
    items = "".join(f"- [x] {line[2:]}\n" if line.startswith("x ") else f"- [ ] {line}\n" for line in lines)
    file = ListFile.of(f"family/lists/{slug}.md", f"---\ntype: list\ntitle: Einkauf\nkind: {kind}\n---\n\n{items}",
                       "v1", shared=True)
    return [Found(file, item) for item in file.list.items]


def _means(name: str, *lines: str, **how) -> list[str]:
    return [found.item.text for found in match(name, _pool(*lines, **how))]


@pytest.mark.parametrize("name, lines, meant", [
    pytest.param("Eis", ["Reis", "Eis am Stiel"], ["Eis am Stiel"], id="a whole word"),
    pytest.param("Milch", ["Milch 1,5%", "Milch"], ["Milch"], id="the exact words first"),
    pytest.param("Pizza", ["Pizza Käse", "Pizza Teig"], ["Pizza Käse", "Pizza Teig"], id="several whole words"),
    pytest.param("pizza teig", ["Pizza Käse", "Pizza Teig frisch"], ["Pizza Teig frisch"], id="two words in a row"),
    pytest.param("Pizza frisch", ["Pizza Teig frisch"], [], id="words that are not side by side"),
    pytest.param("Milch", ["Hafermilch", "Milchreis"], [], id="a part of a word"),
    pytest.param("Broetchen", ["Brötchen, 6 Stück"], ["Brötchen, 6 Stück"], id="umlauts and punctuation"),
    pytest.param("!!!", ["Milch"], [], id="no word at all"),
    pytest.param("Milch", [], [], id="an empty list"),
])
def test_a_name_means_the_items_at_the_first_level_that_fits(name, lines, meant):
    assert _means(name, *lines) == meant


def test_a_tick_means_the_open_items():
    assert _means("Milch", "x Milch 1,5%", "Milch fettarm") == ["Milch fettarm"]


def test_with_nothing_open_the_first_ticked_item_answers():
    assert _means("Milch", "x Milch 1,5%", "x Milch fettarm") == ["Milch 1,5%"]


def test_a_line_written_twice_is_one_item():
    assert _means("Joghurt", "Joghurt natur", "Joghurt natur") == ["Joghurt natur"]


def test_an_item_of_the_same_words_on_two_lists_is_two_items():
    pool = _pool("Milch") + _pool("Milch", slug="markt")

    assert [found.file.list.slug for found in match("Milch", pool)] == ["einkauf", "markt"]


def test_a_calendar_entry_is_found_with_the_day_printed_before_it():
    printed = "Mo 19.10. (in 2 Tagen) 17:00 Turnen"

    assert _means(printed, "17:00 Turnen 📅 2026-10-19", kind="calendar") == ["17:00 Turnen"]
    assert _means(printed, "17:00 Turnen") == []
