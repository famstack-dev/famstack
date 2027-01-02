"""The lists API over HTTP: who may ask, and the refusals.

    GET  /lists              every list, with the names of its open items
    GET  /lists/<name>       one list: its sections with their open and ticked items
                             `?history=14` adds the ticks of the last 14 days, from the archive too
    POST /lists/changes      {"action": "tick", "list": "groceries", "items": ["Milk"]}

The `action` is `add`, `move`, `tick`, `untick` or `remove`. A change names its items and their list. Without a
list, the items are looked up on every list. An add then goes where the item was last bought, on the lists
of `topic` when it is given.

An add and a move take a `section`. `to_list` is the other list of a move, or a section of the same list.

With `"all": true`, a name means every item it fits on that list. `all` without a name means the
whole list, and `"except": ["Bread"]` names what stays as it is. Only a tick and an untick take the two.

`"ids"` takes the place of `items` in a tick or an untick of a named `list`. It holds the handles that the
choices of an unclear name have (`id`), and the change reaches exactly those items.

A command sends the words a person typed in place of both: `{"action": "tick", "words": ["groceries", "Milk"]}`.

The headers say who asks (`bearer.py`). The body never does, because a model can write it.
The HTTP server checks the token and hands over the `Who`.

A refusal is a problem document (RFC 9457) with a `code`:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorised` | no token of these routes, or a change by nobody. Also an audience that names nobody |
| 403 | `not_in_room` | the person is not in the audience |
| 404 | `no_list` | the audience may read no list by that name, or `to_list` is neither a list nor a section. `lists` names those it may |
| 405 | `method` | another method |
| 412 | `changed` | the list changed twice while the change was made |
| 422 | `bad_request`, `refused` | a field does not fit, such as a section that the list does not have. Or an item to add was on no list before, or the card store refused the write |
| 422 | `broken_list` | the file with this name is no list. `detail` says why |
| 422 | `needs_list` | `all` names no list, and several have items to change. `lists` names them |
| 422 | `on_calendar` | an add, an untick, a remove or `all` on a calendar. The command makes this change itself. `items` are the dates among the names when no list is named |
| 503 | `no_clone`, `migrating` | no clone of the memory yet, or the agent waits for a migration |
| 500 | `failed` | git failed |

An unclear or an unknown item name is no refusal. The answer names it (`ambiguous`, `not_found`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from urllib.parse import unquote

from ..bearer import Who
from ..cards import CloneMissing, Refused, StoreError
from . import Lists
from .read_shape import history_from, overview_of, read_of
from .request import Problem, bad_request
from .shape import answer_of, request_from

__all__ = ["ListsAPI"]

Reply = tuple[int, dict[str, str], bytes]

_EVERY, _LISTS, _CHANGES = "/lists", "/lists/", "/lists/changes"


class ListsAPI:
    """Answers the routes above for the curator's HTTP server (`http_server.serve`).

        api = ListsAPI(Lists(store))
        if api.serves(path):
            status, headers, body = api.answer("POST", path, who, headers, body)

    `unmigrated` names the migrations that the memory still waits for. The agent's
    requests are refused meanwhile, as the host API holds the agent's commands.
    """

    def __init__(self, lists: Lists, *, unmigrated: Callable[[], list[str]] = list):
        self._lists = lists
        self._unmigrated = unmigrated

    def serves(self, path: str) -> bool:
        return path == _EVERY or path.startswith(_LISTS)

    def answer(self, method: str, path: str, who: Who, headers: Mapping[str, str], body: bytes,
               query: str = "") -> Reply:
        """(status, headers, body) for `method` on a route, asked by `who`."""
        try:
            self._check(who)
            # A GET of "changes" reads the list with that name, because a list can be called so.
            if method not in ("GET", "POST") or (method == "POST" and path != _CHANGES):
                raise Problem(405, "method", f"{path} is a GET")
            answer = self._change(who, body) if method == "POST" else self._read(who, path, query)
            return 200, {"Content-Type": "application/json"}, _json(answer)
        except Problem as e:
            return _refusal(e)
        except StoreError as e:
            return _refusal(_problem_of(e))

    def unauthorised(self, detail: str) -> Reply:
        return _refusal(Problem(401, "unauthorised", detail))

    def _read(self, who: Who, path: str, query: str) -> dict:
        history = history_from(query)
        if path != _EVERY:
            return read_of(self._lists.show(who, unquote(path[len(_LISTS):]), history=history))
        if history is not None:
            raise bad_request("`history` goes with one list: /lists/<name>?history=14")
        return overview_of(self._lists.overview(who))

    def _change(self, who: Who, body: bytes) -> dict:
        if not who.actor:
            raise Problem(401, "unauthorised", "a change needs the person it is by (`Famstack-Actor`)")
        try:
            request = json.loads(body or b"null")
        except ValueError:
            raise Problem(422, "bad_request", "a change is a JSON object, and this body is not JSON") from None
        outcome, pending = self._lists.change(who, request_from(request))
        return answer_of(outcome, pending=pending)

    def _check(self, who: Who) -> None:
        """Raise `Problem` for the agent while the memory waits, and for a person outside the audience."""
        if who.agent and (waiting := self._unmigrated()):
            raise Problem(503, "migrating", f"the memory waits for its migrations: {', '.join(waiting)}")
        if who.actor and who.audience is not None and who.actor.lower() not in who.audience:
            raise Problem(403, "not_in_room", f"{who.actor} is not among the people who will see the answer")


# ── Refusals ──────────────────────────────────────────────────────────────

def _problem_of(error: StoreError) -> Problem:
    """The card store's error as a refusal, in the store's own words."""
    if isinstance(error, CloneMissing):
        return Problem(503, "no_clone", str(error))
    if isinstance(error, Refused):
        return Problem(422, "refused", str(error))
    return Problem(500, "failed", str(error))


def _refusal(problem: Problem) -> Reply:
    body = {"type": "about:blank", "status": problem.status, "code": problem.code, "detail": str(problem),
            **({"lists": list(problem.lists)} if problem.lists is not None else {}),
            **({"items": list(dict.fromkeys(problem.items))} if problem.items is not None else {})}
    headers = {"Content-Type": "application/problem+json",
               **({"WWW-Authenticate": "Bearer"} if problem.status == 401 else {})}
    return problem.status, headers, _json(body)


def _json(body: dict) -> bytes:
    return json.dumps(body, ensure_ascii=False).encode()
