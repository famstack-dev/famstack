"""A card's values survive the trip to its file and back, line breaks included.

The frontmatter has one line per value. A raw line break in a value would end
it early, add a list item or close the block. These tests write a value to a
real file, because reading a file as text changes a raw carriage return.
"""

import pytest

from stack.frontmatter import dump, parse, with_field

LINE_BREAKS = [
    "a\nb",
    "a\rb",
    "a\r\nb",
    "\n",
    "\r",
    "\na",
    "a\n",
    "a\n\nb",
    "a\n---\nb",
    "a\n- b",
    "a\n  - b",
    "a\ntype: person",
    "a\u2028b",
    "a\u2028",
    "a\u0085",
]

SURROUNDING_QUOTES = [
    '"a\nb"',
    "'a\nb'",
    '"Moe"',
    "'Moe'",
    '""',
    "''",
    '"',
    "'",
    '"Duff" and "Moe"',
    "'Duff' and 'Moe'",
]

BACKSLASHES = ["a\\nb", "a\\rb", "a\\\nb", 'a\\"\nb']

VALUES = LINE_BREAKS + SURROUNDING_QUOTES + BACKSLASHES


def _kept_in_a_file(tmp_path, fields: dict) -> dict:
    """`fields` written to a card's file and read from it."""
    card = tmp_path / "card.md"
    card.write_text(f"---\n{dump(fields)}\n---\n\nBody\n", encoding="utf-8")
    return parse(card.read_text(encoding="utf-8"))


@pytest.mark.parametrize("value", VALUES, ids=ascii)
def test_a_field_reads_back_as_it_was_written(tmp_path, value):
    """Given a value as a field.
    When its card is written and read.
    Then the value is the same."""
    fields = {"title": value, "type": "note"}
    assert _kept_in_a_file(tmp_path, fields) == fields


@pytest.mark.parametrize("value", VALUES, ids=ascii)
def test_a_list_item_reads_back_as_it_was_written(tmp_path, value):
    """Given a value as a list item.
    When its card is written and read.
    Then the list has the same items and no more."""
    fields = {"tags": ["beer", value, "bar"], "type": "note"}
    assert _kept_in_a_file(tmp_path, fields) == fields


@pytest.mark.parametrize("value", VALUES, ids=ascii)
def test_setting_one_field_leaves_the_others(value):
    """Given a card whose title and tag hold the value.
    When both fields are replaced.
    Then no part of the old value stays behind."""
    card = f"---\n{dump({'title': value, 'tags': [value], 'type': 'note'})}\n---\n\nBody\n"
    changed = with_field(with_field(card, "title", "Duff"), "tags", ["beer"])
    assert changed == "---\ntitle: Duff\ntags:\n  - beer\ntype: note\n---\n\nBody\n"


def test_values_without_line_breaks_are_written_as_before():
    """Given values the format always kept.
    When they are written.
    Then the text is unchanged, because an existing card must not get a new
    version from this."""
    fields = {
        "title": "Duff Beer",
        "time": "12:30",
        "path": "C:\\Moe",
        "words": 'the "best" bar',
        "nickname": '"Krusty" Burger',
        "tags": ["beer", "#1", "\u00fcber"],
    }
    assert dump(fields) == (
        "title: Duff Beer\n"
        'time: "12:30"\n'
        'path: "C:\\\\Moe"\n'
        'words: the "best" bar\n'
        'nickname: "\\"Krusty\\" Burger"\n'
        "tags:\n"
        "  - beer\n"
        '  - "#1"\n'
        "  - \u00fcber"
    )
