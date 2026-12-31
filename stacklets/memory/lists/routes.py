"""The lists API over HTTP: who asks, the two tokens, and the refusals.

    GET  /lists/<name>       one list: its sections with their open and ticked items
    POST /lists/changes      {"action": "tick", "list": "groceries", "items": ["Milk"]}

A tick names its items and their list. Without a list, the items are looked up on every list.
With `"all": true`, a name means every item it fits on that list.
A command sends the words a person typed in place of both: `{"action": "tick", "words": ["groceries", "Milk"]}`.

The headers say who asks. The body never does, because a model can write it:

| Header | Value |
|---|---|
| `Authorization` | `Bearer <token>`, the write token or the agent's lists token |
| `Famstack-Actor` | the person the change is by |
| `Famstack-Audience` | the people who will see the answer, `homer,marge` |

The write token works without an audience. That is the admin on the Mac, who sees every
list. The agent's token always needs one, and it opens no other route of the curator.

A refusal is a problem document (RFC 9457) with a `code`:

| Status | `code` | When |
|---|---|---|
| 401 | `unauthorised` | no token of these routes. Also the agent's token without an audience and a change by nobody |
| 403 | `not_in_room` | the person is not in the audience |
| 404 | `no_list` | the audience may read no list by that name. `lists` names those it may |
| 405 | `method` | another method |
| 412 | `changed` | the list changed twice while the change was made |
| 422 | `bad_request`, `refused` | a field does not fit, or the card store refused the write |
| 503 | `no_clone`, `migrating` | no clone of the memory yet, or the agent waits for a migration |
| 500 | `failed` | git failed |

An unclear or an unknown item name is no refusal. The answer names it (`ambiguous`, `not_found`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from urllib.parse import unquote

from stack.cards.audience import audience_of

from ..bearer import carries
from ..cards import CloneMissing, Refused, StoreError
from . import Lists
from .access import Who
from .changes import ChangeRequest, Problem

__all__ = ["ListsAPI"]

Reply = tuple[int, dict[str, str], bytes]

_LISTS, _CHANGES = "/lists/", "/lists/changes"
ACTOR, AUDIENCE = "famstack-actor", "famstack-audience"


class ListsAPI:
    """Answers the routes above for the curator's HTTP server (`cards_api.serve`).

        api = ListsAPI(Lists(store), write_token=write_token, agent_token=lists_token)
        if api.serves(path):
            status, headers, body = api.answer("POST", path, headers, body)

    `unmigrated` names the migrations that the memory still waits for. The agent's
    requests are refused meanwhile, as the host API holds the agent's commands.
    """

    def __init__(self, lists: Lists, *, write_token: str, agent_token: str,
                 unmigrated: Callable[[], list[str]] = list):
        self._lists = lists
        self._write_token, self._agent_token = write_token, agent_token
        self._unmigrated = unmigrated

    def serves(self, path: str) -> bool:
        return path.startswith(_LISTS)

    def answer(self, method: str, path: str, headers: Mapping[str, str], body: bytes) -> Reply:
        """(status, headers, body) for `method` on a route. `headers` are looked up by lower-case name."""
        allowed = "POST" if path == _CHANGES else "GET"
        try:
            who = self._who_of(headers)
            if method != allowed:
                raise Problem(405, "method", f"{path} is a {allowed}")
            answer = self._change(who, body) if method == "POST" else \
                self._lists.show(who, unquote(path[len(_LISTS):]))
            return 200, {"Content-Type": "application/json"}, _json(answer)
        except Problem as e:
            return _refusal(e)
        except StoreError as e:
            return _refusal(_problem_of(e))

    def _change(self, who: Who, body: bytes) -> dict:
        if not who.actor:
            raise Problem(401, "unauthorised", "a change needs the person it is by (`Famstack-Actor`)")
        try:
            request = json.loads(body or b"null")
        except ValueError:
            raise Problem(422, "bad_request", "a change is a JSON object, and this body is not JSON") from None
        return self._lists.change(who, ChangeRequest.from_json(request))

    def _who_of(self, headers: Mapping[str, str]) -> Who:
        """Who asks, from the headers alone. Raises `Problem` for a caller who may not ask."""
        sent = headers.get("authorization", "")
        agent = carries(sent, self._agent_token)
        if not agent and not carries(sent, self._write_token):
            raise Problem(401, "unauthorised", "the lists need a token")
        # SAFETY: a header that names nobody is an empty audience, never the admin's view.
        audience = audience_of(headers[AUDIENCE]) or frozenset() if AUDIENCE in headers else None
        if agent and not audience:
            raise Problem(401, "unauthorised", "this token needs the people who will see the answer "
                                               "(`Famstack-Audience`)")
        if agent and (waiting := self._unmigrated()):
            raise Problem(503, "migrating", f"the memory waits for its migrations: {', '.join(waiting)}")
        actor = headers.get(ACTOR, "").strip()
        if actor and audience is not None and actor.lower() not in audience:
            raise Problem(403, "not_in_room", f"{actor} is not among the people who will see the answer")
        return Who(actor, audience)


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
            **({"lists": list(problem.lists)} if problem.lists is not None else {})}
    headers = {"Content-Type": "application/problem+json",
               **({"WWW-Authenticate": "Bearer"} if problem.status == 401 else {})}
    return problem.status, headers, _json(body)


def _json(body: dict) -> bytes:
    return json.dumps(body, ensure_ascii=False).encode()
