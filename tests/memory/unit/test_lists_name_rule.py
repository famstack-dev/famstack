"""Which items of a list a spoken name means for a tick, an untick or a remove (`memory.lists.changes.match`)."""

from __future__ import annotations

import pytest

from stacklets.memory.lists.changes import Found, ListFile, match, match_every


def _pool(*lines: str, kind: str = "todo", slug: str = "einkauf") -> list[Found]:
    """The items of a list, one for each line: "x Milch" is ticked, any other is open."""
    items = "".join(f"- [x] {line[2:]}\n" if line.startswith("x ") else f"- [ ] {line}\n" for line in lines)
    file = ListFile.of(f"family/lists/{slug}.md", f"---\ntype: list\ntitle: Einkauf\nkind: {kind}\n---\n\n{items}",
                       "v1", shared=True)
    return [Found(file, item) for item in file.list.items]


def _means(name: str, *lines: str, action: str = "tick", **how) -> list[str]:
    return [found.item.text for found in match(name, _pool(*lines, **how), action)]


def _every(name: str, *lines: str) -> list[str]:
    return [found.item.text for found in match_every(name, _pool(*lines), "tick")]


@pytest.mark.parametrize("name, lines, meant", [
    pytest.param("Eis", ["Reis", "Eis am Stiel"], ["Eis am Stiel"], id="a whole word"),
    pytest.param("Milch", ["Milch 1,5%", "Milch"], ["Milch"], id="the exact words first"),
    pytest.param("Pizza", ["Pizza Käse", "Pizza Teig"], ["Pizza Käse", "Pizza Teig"], id="several whole words"),
    pytest.param("pizza teig", ["Pizza Käse", "Pizza Teig frisch"], ["Pizza Teig frisch"], id="two words in a row"),
    pytest.param("Pizza frisch", ["Pizza Teig frisch"], [], id="words that are not side by side"),
    pytest.param("Milch", ["Hafermilch", "Milchreis"], ["Hafermilch"], id="the end of a word, never its start"),
    pytest.param("Milch", ["Hafermilch", "Milch"], ["Milch"], id="the exact words before a word end"),
    pytest.param("Milch", ["Hafermilch", "Milch 1,5%"], ["Milch 1,5%"], id="a whole word before a word end"),
    pytest.param("Milch", ["Hafermilch", "Vollmilch"], ["Hafermilch", "Vollmilch"], id="several word ends"),
    pytest.param("Brot", ["Vollkornbrot geschnitten"], ["Vollkornbrot geschnitten"], id="the end of any word"),
    pytest.param("Käse", ["Schnittkaese"], ["Schnittkaese"], id="a word end with an umlaut"),
    pytest.param("Eis", ["Reis"], [], id="three letters are too short for a word end"),
    pytest.param("Milch frisch", ["Vollmilch frisch"], [], id="two words have no word end"),
    pytest.param("Bananne", ["Bananen"], ["Bananen"], id="a near spelling"),
    pytest.param("Zahnpastas", ["Zahnpasta", "Zahnseide"], ["Zahnpasta"], id="a plural"),
    pytest.param("Bananne", ["Bananen", "Banane"], ["Banane"], id="the nearest spelling only"),
    pytest.param("Tomate", ["Tomaten rot", "Tomaten gelb"], ["Tomaten rot", "Tomaten gelb"],
                 id="several spellings as near"),
    pytest.param("Banane", ["Bananen", "Kochbanane"], ["Kochbanane"], id="a word end before a near spelling"),
    pytest.param("Kasse", ["Käse"], [], id="another word is no near spelling"),
    pytest.param("Reis", ["Eis"], [], id="a word of three letters on the list is not near"),
    pytest.param("Eis", ["Ei", "Milch"], [], id="a name of three letters is not near"),
    pytest.param("Pizza Teigg", ["Pizza Käse", "Pizza Teig frisch"], ["Pizza Teig frisch"],
                 id="a near spelling next to an exact word"),
    pytest.param("Eis Vanile", ["Vanille", "Reis Vanille", "Eis Vanille"], ["Eis Vanille"],
                 id="a short word must be there as it is"),
    pytest.param("Mehl 1000g", ["Mehl 100g"], [], id="a number is never near another"),
    pytest.param("Broetchen", ["Brötchen, 6 Stück"], ["Brötchen, 6 Stück"], id="umlauts and punctuation"),
    pytest.param("!!!", ["Milch"], [], id="no word at all"),
    pytest.param("Milch", [], [], id="an empty list"),
])
def test_a_name_means_the_items_at_the_first_level_that_fits(name, lines, meant):
    assert _means(name, *lines) == meant


def test_a_tick_means_the_open_items():
    assert _means("Milch", "x Milch 1,5%", "Milch fettarm") == ["Milch fettarm"]


def test_a_ticked_item_of_that_name_answers_before_an_open_word_end():
    assert _means("Milch", "Vollmilch", "x Milch") == ["Milch"]


def test_all_means_only_the_items_that_the_question_offered():
    """The word ends and the nearest spellings, never the items at a later level."""
    assert _every("Milch", "Hafermilch", "Vollmilch", "Milchh") == ["Hafermilch", "Vollmilch"]
    assert _every("Bananne", "Bananen", "Banane") == ["Banane"]


def test_with_nothing_open_the_first_ticked_item_answers():
    assert _means("Milch", "x Milch 1,5%", "x Milch fettarm") == ["Milch 1,5%"]


def test_an_untick_means_the_ticked_items_and_else_the_first_open_one():
    assert _means("Milch", "Milch fettarm", "x Milch 1,5%", action="untick") == ["Milch 1,5%"]
    assert _means("Milch", "Milch fettarm", "Milch 1,5%", action="untick") == ["Milch fettarm"]


def test_an_open_item_of_that_name_answers_an_untick_before_a_ticked_word_end():
    assert _means("Milch", "x Vollmilch", "Milch", action="untick") == ["Milch"]


@pytest.mark.parametrize("name, lines, meant", [
    pytest.param("milch", ["Buttermilch", "Milch"], ["Milch"], id="any case"),
    pytest.param("Milch", ["Buttermilch", "Milch 1,5%", "Milchh"], [], id="no word, word end or spelling"),
    pytest.param("Broetchen", ["Brötchen"], [], id="an umlaut is not spelled out"),
    pytest.param("Milch", ["x Milch", "Milch"], ["Milch"], id="the open one first"),
    pytest.param("Milch", ["x Milch"], ["Milch"], id="else the ticked one"),
])
def test_a_remove_means_only_the_exact_name(name, lines, meant):
    assert _means(name, *lines, action="remove") == meant


def test_a_line_written_twice_is_one_item():
    assert _means("Joghurt", "Joghurt natur", "Joghurt natur") == ["Joghurt natur"]


def test_an_item_of_the_same_words_on_two_lists_is_two_items():
    pool = _pool("Milch") + _pool("Milch", slug="markt")

    assert [found.file.list.slug for found in match("Milch", pool, "tick")] == ["einkauf", "markt"]


def test_a_calendar_entry_is_found_with_the_day_printed_before_it():
    printed = "Mo 19.10. (in 2 Tagen) 17:00 Turnen"

    assert _means(printed, "17:00 Turnen 📅 2026-10-19", kind="calendar") == ["17:00 Turnen"]
    assert _means(printed, "17:00 Turnen") == []
    for action in ("untick", "remove"):
        assert _means(printed, "17:00 Turnen 📅 2026-10-19", kind="calendar", action=action) == ["17:00 Turnen"]


def test_a_calendar_entry_named_with_its_day_is_not_a_near_one():
    entries = ["17:00 Turnier 📅 2026-10-19", "17:00 Turnen 📅 2026-10-19"]

    assert _means("Mo 19.10. (in 2 Tagen) 17:00 Turnen", *entries, kind="calendar") == ["17:00 Turnen"]
