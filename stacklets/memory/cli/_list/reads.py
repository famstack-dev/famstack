"""`stack memory list show`, as a client of the curator's lists API.

    every_list(config, None)                                    # [<Groceries>, <Packing list>]
    read = one_list(config, "groceries", None, history=14)
    read.path, read.list.open_items, read.history               # "family/lists/groceries.md", [<Milk>], [<Bread>]

The curator decides which lists the audience may read, which list a name means and which ticks
belong to the history (`stacklets/memory/lists/`). `printed.py` prints what it answers.

`ReadList` and `ReadItem` have the names of `stack.lists`. A command imports nothing of that module
(`tools/arch-check`), and the printer also takes the calendar that `list.py` reads from the vault.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import NamedTuple

from stack.memory import MemoryAPI

from .._curator import behind
from .._graph.shared_bucket import shared_bucket

__all__ = ["HISTORY_DAYS", "Read", "every_list", "one_list"]

# The days of a history when the caller names none.
HISTORY_DAYS = 14


@dataclass(frozen=True)
class ReadItem:
    """An item as the lists API answers it. `called` has the names of the `people`, as the list writes them."""

    text: str
    done: bool = False
    section: str = ""
    people: tuple[str, ...] = ()
    called: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    due: str = ""
    done_on: str = ""


@dataclass(frozen=True)
class ReadList:
    """A list as the lists API answers it, its items in the order of the file."""

    slug: str
    title: str
    kind: str
    description: str = ""
    topics: list[str] = field(default_factory=list)
    items: list[ReadItem] = field(default_factory=list)

    @property
    def open_items(self) -> list[ReadItem]:
        return [item for item in self.items if not item.done]


class Read(NamedTuple):
    """A list, where it is, and the items ticked lately. `history` is None when it was not asked for."""

    path: str
    list: ReadList
    history: list[ReadItem] | None


def every_list(config: Mapping, audience: frozenset[str] | None) -> list[ReadList]:
    """Every list `audience` may read. The items are the open ones, by name only.

    Raises `stack.memory.Refused` and `CuratorDown`, as `one_list` does."""
    answer = MemoryAPI.from_host(config).lists(audience=_listeners(audience, config))
    _say_when_behind(answer)
    return [_list_from(each, [ReadItem(name) for name in each["open"]]) for each in answer["lists"]]


def one_list(config: Mapping, name: str, audience: frozenset[str] | None, *, history: int | None) -> Read:
    """The list `name`, its items in the order of the file. `history` is the number of days to look back for ticks."""
    answer = MemoryAPI.from_host(config).show_list(name, history=history, audience=_listeners(audience, config))
    _say_when_behind(answer)
    lines = [(each["line"], _item_from(each, done=state == "ticked", section=section["section"]))
             for section in answer["sections"] for state in ("open", "ticked") for each in section[state]]
    history_items = [_item_from(each, done=True, section=each["section"]) for each in answer.get("history", ())]
    return Read(answer["path"], _list_from(answer, [item for _, item in sorted(lines, key=lambda line: line[0])]),
                history_items if "history" in answer else None)


def _listeners(audience: frozenset[str] | None, config: Mapping) -> frozenset[str] | None:
    """The audience as the API takes it. An empty one reads the shared lists alone, and the shared folder names it."""
    return frozenset({shared_bucket(config)}) if audience is not None and not audience else audience


def _say_when_behind(answer: Mapping) -> None:
    """Say on stderr when the curator could not read Forgejo's latest."""
    if line := behind(answer["sync"]["state"], answer["sync"]["detail"]):
        print(line, file=sys.stderr)


def _list_from(data: Mapping, items: list[ReadItem]) -> ReadList:
    return ReadList(data["list"], data["title"], data["kind"], data["description"], data["topics"], items)


def _item_from(data: Mapping, *, done: bool, section: str) -> ReadItem:
    """An item from its JSON, which leaves out a field that says nothing."""
    people, called, sources = (tuple(data.get(name, ())) for name in ("people", "called", "sources"))
    return ReadItem(data["name"], done, section, people, called, sources, data.get("due", ""), data.get("on", ""))
