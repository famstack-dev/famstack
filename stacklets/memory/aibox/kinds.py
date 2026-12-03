"""kinds: what a box is written from, and by which instructions.

    DIARY_MONTH.group(graph)    # {"2026-11": [Entry, ...], ...}: the whole family's entries by month
    DIARY_MONTH.instructions    # the file the AI is told its task in

A `BoxKind` names one sort of AI box: where its instructions are, how the
entries of the graph fall into boxes (`group`: one box per key, a month for
the diary), and how few entries are too few to write about (`least`). The
writer (`write_due`) knows no kind: a new sort of box is a new `BoxKind`
with its own instructions file, and nothing else changes.

`diary_entries` is what every diary kind starts from: the diary cards the
whole family may read, read back as entries. A card in a person's own
folder is left out here, so no text an AI writes for the family can quote
it, and no count of "newer entries" can give it away.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from stack.cards.audience import readable
from stack.frontmatter import FrontmatterError

from ..bot.diary.card import parse, to_entry
from ..bot.diary.entries import Entry
from ..bot.diary.pages import month_key, year_key
from ..graph import Card, Graph

__all__ = ["BoxKind", "DIARY_MONTH", "diary_entries", "diary_by_month", "whole_family_reads"]

# An audience of two people no folder belongs to: only the shared folder
# and the top level are read by it, which is what "the whole family may read" means.
_EVERYONE = frozenset({"\x00a", "\x00b"})

# Fewer entries than this make a text that only repeats them.
_LEAST_ENTRIES = 3


@dataclass(frozen=True)
class BoxKind:
    """One sort of AI box.

        BoxKind("diary-month", Path("diary-month.md"), 3, diary_by_month)

    `name` keys the kept boxes and `instructions` is the file the AI is
    told its task in, with `{key}`, `{people}` and `{language}` filled in.
    `group` sorts a graph's entries into boxes by key, `least` is the
    fewest entries a box is written for.
    """

    name: str
    instructions: Path
    least: int
    group: Callable[[Graph], dict[str, list[Entry]]]


def whole_family_reads(card: Card) -> bool:
    """Whether every person of the family may read `card`: it is in no person's own folder."""
    return readable(card.path, _EVERYONE)


def diary_entries(graph: Graph) -> list[Entry]:
    """The diary entries the whole family may read, as the compile read them back.

    A card whose file does not read back is no entry, as in the month page.
    """
    found = []
    for card in graph.cards.values():
        if card.type != "diary" or not whole_family_reads(card):
            continue
        try:
            found.append(to_entry(parse(card.text, json.dumps(card.sidecar or {}))))
        except (FrontmatterError, ValueError):
            continue
    return sorted(found, key=lambda e: (e.on, e.at))


def diary_by_month(graph: Graph) -> dict[str, list[Entry]]:
    """The family's diary entries by month (`2026-11`), each month oldest first."""
    months: dict[str, list[Entry]] = {}
    for entry in diary_entries(graph):
        months.setdefault(f"{year_key(entry.on)}-{month_key(entry.on)}", []).append(entry)
    return months


DIARY_MONTH = BoxKind("diary-month", Path(__file__).with_name("prompts") / "diary-month.md",
                      _LEAST_ENTRIES, diary_by_month)
