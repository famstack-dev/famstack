"""`stack memory list tick`, as a client of the curator's lists API.

    tick(config, {"words": ["groceries", "Milk"]}, "homer", None, several=SeveralItems)
    # prints "ticked off Milk on Groceries (by homer)" and the list's link

The command sends the words as they were typed. The curator decides which list and which
items they mean (`stacklets/memory/lists/`). It also decides what the person may change.
This module prints the answer. It holds no rule of its own.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from stack.memory import CuratorDown, MemoryAPI, Refused

from .._curator.update import still_to_follow

__all__ = ["tick", "told"]


def tick(config: Mapping, named: Mapping, actor: str, audience: frozenset[str] | None, *,
         several: Callable[[str, tuple[str, ...], str], object]) -> dict:
    """Tick the items that `named` means as `actor`, print what happened and return the envelope.

    `named` has the fields of the request that say which items: the typed `words`, or `list`,
    `items` and `all`. `several` words the message for a name that fits several items. `list.py`
    gives its own (`stack.cards.list_pick.SeveralItems`), because the other verbs answer with it too.

    `unclear` holds one message for each name that fits several items. When
    nothing else was clear, the messages are also the error. A name that
    fits nothing is an error, and nothing is ticked.
    """
    try:
        answer = MemoryAPI.from_host(config).change_list({"action": "tick", **named},
                                                         by=actor, audience=audience)
    except (Refused, CuratorDown) as e:
        return {"error": str(e)}
    if answer.get("not_found"):
        return {"error": answer["said"]}
    unclear = [_which(name, choices, several) for name, choices in answer.get("ambiguous", {}).items()]
    results = [_told_of(config, each, actor) for each in answer.get("lists", [])]
    if not results:
        return {"error": "\n".join(unclear), "unclear": unclear}
    for message in unclear:
        print(message)
    whole = results[0] if len(results) == 1 else {"ok": True, "lists": results}
    return {**whole, **({"unclear": unclear} if unclear else {})}


def told(config: Mapping, path: str, said: str, actor: str, *, page: str, pending: bool) -> dict:
    """Print a change that was written, with the list's link, and return its envelope.

    `page` is the list's page below `/go`, "" for a list that the change deleted.
    """
    home_url = (config or {}).get("home_url", "").rstrip("/")
    link = f"\n  {home_url}/go{page}" if home_url and page else ""
    print(f"{said} (by {actor}){link}{still_to_follow(pending=pending)}")
    return {"ok": True, "committed": True, "path": path, "by": actor, "summary": said}


def _told_of(config: Mapping, one: Mapping, actor: str) -> dict:
    """What the answer says of one list, printed. A tick of ticked items wrote nothing."""
    if one.get("changed"):
        return told(config, one["path"], one["said"], actor, page=one["page"], pending=bool(one.get("pending")))
    print(one["said"])
    return {"ok": True, "committed": False, "path": one["path"], "summary": one["said"]}


def _which(name: str, choices: list[dict], several: Callable[[str, tuple[str, ...], str], object]) -> str:
    """The message for a name that fits several items: the items, or the lists that hold one."""
    lists: dict[str, list[str]] = {}
    for choice in choices:
        lists.setdefault(choice["list"], []).append(choice["name"])
    if len(lists) > 1:
        where = "; ".join(f"{slug}: {', '.join(names)}" for slug, names in lists.items())
        return f"{name!r} is on several lists ({where}). Name the list."
    return str(several(name, tuple(choice.get("label") or choice["name"] for choice in choices), "tick"))
