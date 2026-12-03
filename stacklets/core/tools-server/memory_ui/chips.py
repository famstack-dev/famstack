"""chips.py: the marks and chips every memory page draws one way.

    type_icon("topic")                      # the type's icon on the type's colour
    avatar("Homer", "0")                    # the initial on the person's tone
    chip("Homer", href="/memory/person/homer", lead=avatar("Homer", "0"), count=3)
    chip_row("People", [chip(...), ...])    # the labelled row of chips under a card

A person is an avatar and a topic is its icon, whichever page shows them
(the memory's home, a card's page, a topic's links), so a reader knows a
kind of thing by its mark. Home and the card page both draw through here
because two drawings of one chip drift apart. `count` is the number
beside a chip on a page that counts (home); a card's page passes none.

Pure: no I/O. `tone` is a person's avatar tone (`person_tone`).
"""

from __future__ import annotations

from html import escape

from memory_ui.frame import ICONS, icon

__all__ = ["type_icon", "avatar", "chip", "chip_row"]

# The icon of a card type that has no icon of its own name: a diary entry
# by its text, which is what every entry has.
TYPE_ICONS = {"diary": "diary-text"}
# Any other type without an icon is drawn as a note, so no chip or line is
# left with an empty mark.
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


def chip(text: str, *, lead: str, href: str = "", count: int | None = None) -> str:
    """One chip: `lead` (an icon or avatar, HTML), `text`, and `count` when
    the page counts. With `href` it is a link; without, a plain label."""
    number = f' <span class="n">{count}</span>' if count is not None else ""
    inside = f"{lead}{escape(text)}{number}"
    if href:
        return f'<a class="chip" href="{escape(href)}">{inside}</a>'
    return f'<span class="chip">{inside}</span>'


def chip_row(label: str, chips: list[str]) -> str:
    """The labelled row of `chips`; "" when there are none."""
    if not chips:
        return ""
    return f'<div class="field"><p class="label">{escape(label)}</p><div class="chiprow">{"".join(chips)}</div></div>'
