"""chips.py: the marks and chips every memory page draws one way.

    chip("Homer", lead=avatar("Homer", "0"), href="/memory/person/homer", count=3)
    chip_row("People", [chip(...)])    # the labelled row under a card, or on home

A person is an avatar on their tone (`person_tone`) and a topic is its
icon, on home, a card's page and a topic's links, so one kind of thing
looks the same everywhere. `count` is the number beside a chip on a page
that counts (home). Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Mapping
from html import escape

from memory_ui.frame import ICONS, icon

__all__ = ["type_icon", "avatar", "chip", "chip_row", "person_name"]

# A type without an icon of its own name: a diary entry is drawn by its text, any other as a note.
TYPE_ICONS = {"diary": "diary-text"}
FALLBACK_ICON = "note"


def type_icon(card_type: str, *, kind: str = "", size: int = 14) -> str:
    """The type's icon on the type's colour; a document is drawn by the
    icon of its kind when there is one (`Receipt`), else as a document."""
    if card_type == "document" and kind.lower() in ICONS:
        name = kind.lower()
    else:
        name = card_type if card_type in ICONS else TYPE_ICONS.get(card_type, FALLBACK_ICON)
    return f'<span class="ti" data-type="{escape(card_type)}">{icon(name, size)}</span>'


def avatar(name: str, tone: str) -> str:
    """The person's initial on their `tone` (`person_tone`), as the dashboard
    draws people."""
    return (f'<span class="avatar" data-tone="{tone}" aria-hidden="true">'
            f'{escape(name[:1].upper())}</span>')


def chip(text: str, *, lead: str, href: str = "", count: int | None = None, cls: str = "",
         attrs: str = "") -> str:
    """One chip: `lead` (an icon or avatar, HTML), `text`, and `count` when
    the page counts. With `href` it is a link; without, a plain label.
    `cls` adds a class, `attrs` adds attributes (HTML, already escaped)."""
    number = f' <span class="n">{count}</span>' if count is not None else ""
    inside = f"{lead}{escape(text)}{number}"
    mark = f'class="chip{" " + cls if cls else ""}"{attrs}'
    if href:
        return f'<a {mark} href="{escape(href)}">{inside}</a>'
    return f'<span {mark}>{inside}</span>'


def chip_row(label: str, chips: list[str]) -> str:
    """The labelled row of `chips`; "" when there are none."""
    if not chips:
        return ""
    return f'<div class="field"><p class="label">{escape(label)}</p><div class="chiprow">{"".join(chips)}</div></div>'


def person_name(person: str, names: Mapping[str, str]) -> str:
    """The name a chip shows for a person's id: their name from `names`, or the id with a capital."""
    return names.get(person.lower()) or (person[:1].upper() + person[1:])
