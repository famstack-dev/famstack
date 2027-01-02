"""`stack memory list add`, `move`, `tick`, `untick` and `remove`, as a client of the curator's lists API.

    mark_items(config, {"action": "tick", "words": ["groceries", "Milk"]}, "homer", None,
               several=SeveralItems, change_dates=change_dates)
    # prints "ticked off Milk on Groceries (by homer)" and the list's link
    place_items(config, {"action": "move", "words": ["Eggs"], "to_list": "market"}, "homer", None,
                several=SeveralItems)
    # prints "moved Eggs from Groceries to Market (by homer)" and the link of Groceries

The command sends the words as they were typed. The curator decides which list and which
items they mean (`stacklets/memory/lists/`). It also decides what the person may change.
This module prints the answer. It holds no rule of its own.

The service leaves the untick and the remove of a date to the command. It names the dates of a
request. `list.py` changes those. The other names go back to the service. An add to a
calendar is left to the command as a whole.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from stack.memory import CuratorDown, MemoryAPI, Refused

from .._curator.update import still_to_follow

__all__ = ["combined", "mark_items", "place_items", "told"]


def mark_items(config: Mapping, request: Mapping, actor: str, audience: frozenset[str] | None, *,
               several: Callable[[str, tuple[str, ...], str], object],
               change_dates: Callable[[list[str]], list[dict]]) -> dict | None:
    """Make the change `request` as `actor`, print what happened and return the envelope.

    None when the request names a calendar that `list.py` has to change. Nothing is written then.

    `several` words the message for a name that fits several items. `list.py`
    gives its own (`stack.cards.list_pick.SeveralItems`), because the other verbs answer with it too.

    `change_dates` changes the entries of a calendar with these names, and returns an answer for
    each calendar. It is called for the dates in a request that names no list.

    `unclear` holds one message for each name that fits several items. When
    nothing else was clear, the messages are also the error. A name that
    fits nothing is an error. Nothing changed then, unless the item went while the change
    was made. The lists that were written before are printed.
    """
    try:
        answer = MemoryAPI.from_host(config).change_list(request, by=actor, audience=audience)
    except Refused as e:
        if e.reason != "on_calendar":
            return {"error": str(e)}
        return _with_dates(config, request, list(e.items), actor, audience, several, change_dates) if e.items else None
    except CuratorDown as e:
        return {"error": str(e)}
    return _answered(config, answer, actor, several)


def place_items(config: Mapping, request: Mapping, actor: str, audience: frozenset[str] | None, *,
                several: Callable[[str, tuple[str, ...], str], object]) -> dict | None:
    """Make the add or the move `request` as `actor`, print what happened and return the envelope.

    None when an add goes to a calendar. Nothing is written then, and `list.py` makes the whole add.
    `several` is as for `mark_items`.
    """
    try:
        answer = MemoryAPI.from_host(config).change_list(request, by=actor, audience=audience)
    except Refused as e:
        return None if e.reason == "on_calendar" else {"error": str(e)}
    except CuratorDown as e:
        return {"error": str(e)}
    return _answered(config, answer, actor, several)


def _answered(config: Mapping, answer: Mapping, actor: str, several: Callable) -> dict:
    """Print the service's answer to a change, and return its envelope."""
    unclear = [_which(name, choices, several, answer["action"])
               for name, choices in answer.get("ambiguous", {}).items()]
    # A move has one sentence for its two lists. The list without one is not told.
    results = [_told_of(config, each, actor) for each in answer.get("after", []) if each["said"]]
    if answer.get("not_found"):
        return {"error": answer["said"]}
    if unclear and not results:
        return {"error": "\n".join(unclear), "unclear": unclear}
    if not results:
        print(answer["said"])
        return {"ok": True, "committed": False, "summary": answer["said"]}
    for message in unclear:
        print(message)
    whole = results[0] if len(results) == 1 else {"ok": True, "lists": results}
    return {**whole, **({"unclear": unclear} if unclear else {})}


def _with_dates(config: Mapping, request: Mapping, dates: list[str], actor: str, audience: frozenset[str] | None,
                several: Callable, change_dates: Callable[[list[str]], list[dict]]) -> dict:
    """Change `dates` first, then the other names of `request`, and return one envelope for both.

    A date that is not clear keeps a remove from every list. An untick still changes the clear names.
    """
    answers = change_dates(dates)
    others = [name for word in request.get("words") or request["items"]
              if (name := " ".join(word.split())) and name not in dates]
    if others and not (request["action"] == "remove" and any("error" in answer for answer in answers)):
        # As `items`, because the first of the other words could be read as a list.
        rest = {"action": request["action"], "items": others, "all": request["all"]}
        answers += filter(None, [mark_items(config, rest, actor, audience, several=several, change_dates=change_dates)])
    results = [each for answer in answers for each in answer.get("lists", [answer])]
    if any("error" not in result for result in results):
        for asked in (result for result in results if "error" in result and result.get("unclear")):
            print(asked.pop("error"))
    unclear = [message for answer in answers for message in answer.get("unclear", [])]
    return {**combined(results), **({"unclear": unclear} if unclear else {})}


def combined(results: list[dict]) -> dict:
    """One answer for changes to several lists: each list's, or every error.

    Each error starts a line of its own, because the agent reads one
    question from each line (`SeveralItems` in `stack.cards.list_pick`).
    """
    if len(results) == 1:
        return results[0]
    errors = [r["error"] for r in results if "error" in r]
    return {"error": "\n".join(errors)} if errors else {"ok": True, "lists": results}


def told(config: Mapping, path: str, said: str, actor: str, *, page: str, pending: bool) -> dict:
    """Print a change that was written, with the list's link, and return its envelope.

    `page` is the list's page below `/go`, "" for a list that the change deleted.
    """
    home_url = (config or {}).get("home_url", "").rstrip("/")
    link = f"\n  {home_url}/go{page}" if home_url and page else ""
    print(f"{said} (by {actor}){link}{still_to_follow(pending=pending)}")
    return {"ok": True, "committed": True, "path": path, "by": actor, "summary": said}


def _told_of(config: Mapping, one: Mapping, actor: str) -> dict:
    """What the answer says of one list, printed. A tick of ticked items wrote nothing, for example."""
    if one.get("changed"):
        return told(config, one["path"], one["said"], actor, page=one["page"], pending=bool(one.get("pending")))
    print(one["said"])
    return {"ok": True, "committed": False, "path": one["path"], "summary": one["said"]}


def _which(name: str, choices: list[dict], several: Callable[[str, tuple[str, ...], str], object],
           action: str) -> str:
    """The message for a name that fits several items: the items, or the lists that hold one."""
    lists: dict[str, list[str]] = {}
    for choice in choices:
        lists.setdefault(choice["list"], []).append(choice["name"])
    if len(lists) > 1:
        where = "; ".join(f"{slug}: {', '.join(names)}" for slug, names in lists.items())
        return f"{name!r} is on several lists ({where}). Name the list."
    return str(several(name, tuple(choice.get("label") or choice["name"] for choice in choices), action))
