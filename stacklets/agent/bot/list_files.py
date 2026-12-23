"""The family's lists by name and title, read from the memory's list files.

A person says "the groceries list", "Groceries-List" or "groceries". The
list command takes the list's name (its slug), and the engine's
sentences use its title. `Lists` reads both from the list files of the
family memory. It finds the one list that a name means. The engine gets
the titles only through its `ContextSource` (`bot.memory_context`),
because the list files are famstack's.

    lists = Lists.at(Path("/data/memory/brain"))
    lists.titles                         # {"groceries": "Groceries", "market": "Market"}
    lists.slug_for("Groceries-List")     # "groceries": the list word does not count
    lists.slug_for("Hardware store")     # None: no list has that name

The reporter (`familiar.toolbox.changes`) tells a change with the list's
title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Lists"]


@dataclass(frozen=True)
class Lists:
    """The family's lists by slug and title, read from the list files.

    A decider names a list as the person said it. `slug_for` finds the one
    list that name means, or None when it means none or several. A list
    word at the end does not count: "list", or the German "Liste" or
    "Zettel".

    >>> lists = Lists({"groceries": "Groceries", "market": "Market"})
    >>> lists.slug_for("Groceries list")
    'groceries'
    >>> lists.slug_for("Hardware store") is None
    True
    """

    titles: dict[str, str]  # slug -> title

    @staticmethod
    def at(vault: Path) -> Lists:
        """The lists in the family memory at `vault`: every `*/lists/*.md`.

        The title is the file's `title:` line, else its name.
        `Lists.at(Path("/data/memory/brain"))` gives
        `Lists({"groceries": "Groceries", ...})`.
        """
        titles = {}
        for path in sorted(Path(vault).glob("*/lists/*.md")):
            head = path.read_text(encoding="utf-8", errors="replace")[:_TITLE_WITHIN]
            match = _TITLE.search(head)
            titles[path.stem] = match.group(1) if match else path.stem
        return Lists(titles)

    def slug_for(self, said: str) -> str | None:
        """The one list `said` names, by its slug or its title, or None."""
        wanted = _plain(said)
        found = {slug for slug, title in self.titles.items()
                 if wanted in (_plain(slug), _plain(title))}
        return found.pop() if len(found) == 1 else None


_LIST_WORD = re.compile(r"[\s-]*(liste|list|zettel)$", re.IGNORECASE)
_TITLE = re.compile(r"^title:\s*[\"']?(.+?)[\"']?\s*$", re.MULTILINE)
# The `title:` line is in the front matter, at the top of the file.
_TITLE_WITHIN = 600


def _plain(name: str) -> str:
    """A list's name without its list word, for comparing: "Groceries-List" -> "groceries"."""
    return _LIST_WORD.sub("", name.strip()).casefold()
