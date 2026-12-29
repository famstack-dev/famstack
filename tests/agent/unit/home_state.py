"""What a turn can change in a home, and what the turn did.

    before = state_of(memory)
    before["lists"]["groceries"]["Milch"]["ticked"]     # False
    before["reminders"]                                 # {"remind-homer-3f9a1c": {"text": "Müll", ...}}
    record_of(event, bot, homeserver)["answer"]         # what the person read

A design of the benchmark holds its lists itself (`Design`). They then count
in place of the memory's lists of the same name.

The benchmark's judge compares two of these states (`bench/judge.py`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple, Protocol

from stack.lists import FamilyList, read_list

from stacklets.agent.familiar import TypedTool
from tests.memory.unit.instance import RunningMemory

from .home_reminders import reminders_in
from .matrix_bot import Bot
from .stand_ins import Homeserver
from .tool_calls import tool_calls

__all__ = ["Design", "TurnSeen", "record_of", "state_of"]


class Design(Protocol):
    """A tool set that exists only as a design, with its lists in memory (`bench/designs/`)."""

    typed_tools: Sequence[TypedTool]

    def lists(self) -> dict[str, dict[str, dict]]:
        """The lists in the shape of `state_of`: `{list: {item: fields}}`."""
        ...


class TurnSeen(NamedTuple):
    """The home before and after a turn, and the turn's record with the `answer`."""

    before: dict
    after: dict
    record: dict


def record_of(event: str, bot: Bot, homeserver: Homeserver) -> dict:
    """The agent's record of the turn that `event` started, with the `answer` and the `tool_calls`.

    `{}` when the agent kept none.
    """
    record = next((r for r in bot.turns() if r["event"] == event), None)
    if record is None:
        return {}
    answer = "\n".join(m["body"] for m in homeserver.sent
                       if m["event_id"] in record["sent"] and m["msgtype"] == "m.text")
    return {**record, "answer": answer, "tool_calls": tool_calls(bot, event)}


def state_of(memory: RunningMemory, sent: Sequence[list[str]], design: Design | None = None) -> dict:
    """The home as `{"lists": {list: {item: fields}}, "titles": ..., "cards": [paths],
    "reminders": ..., "sent": ...}`.

    The fields are `ticked`, `section`, `people` and `date`. A person's own
    list is `<person>/<list>`. An archive is no list here. `cards` are the
    pages outside the folders of the lists. The lists of a `design` take the
    place of those of the same name.

    `titles` has the `title` and the `kind` of each list in the memory,
    because a list can change without any change of its items.
    `reminders` are those of the scheduler (`home_reminders`). `sent` are
    the messages to a person so far, as `[person, text]`.
    """
    lists, titles, cards = {}, {}, []
    for path, text in memory.pages(".").items():
        folder, *between, name = path.split("/")
        if "lists" not in between:
            cards.append(path)
        if between != ["lists"]:
            continue
        slug = name.removesuffix(".md")
        key = slug if folder == "family" else f"{folder}/{slug}"
        page = read_list(text, path=path)
        lists[key], titles[key] = _items(page), {"title": page.title, "kind": page.kind}
    return {"lists": lists | (design.lists() if design else {}), "titles": titles,
            "cards": sorted(cards), "reminders": reminders_in(memory), "sent": list(sent)}


def _items(page: FamilyList) -> dict[str, dict]:
    items: dict[str, dict] = {}
    for item in page.items:
        name = item.text
        while name in items:  # a second item of the same name is one more item
            name += " (again)"
        items[name] = {"ticked": item.done, "section": item.section,
                       "people": sorted(item.people), "date": item.due}
    return items
