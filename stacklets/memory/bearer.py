"""Who a request to the curator is from: its token, its person and its audience.

    tokens = Tokens(write=write_token, agent=agent_token)
    tokens.who(AUDIENCE_BOUND, {"authorization": "Bearer 3f9a...", "famstack-audience": "homer,marge"})
    # Who(actor="", audience=frozenset({"homer", "marge"}), agent=True)

| Token | What it opens |
|---|---|
| the write token | every route. Without an audience it reads as the admin, who sees every card |
| the agent's token | the audience-bound routes, always for named people |

`http_server.py` says which access each route needs, and hands the `Who` to the part that answers.

| Header | Value |
|---|---|
| `Authorization` | `Bearer <token>` |
| `Famstack-Audience` | the people who will see the answer, `homer,marge`. The shared folder's name (`family`) asks for the shared cards alone |
| `Famstack-Actor` | the person a change is by |

An empty token opens nothing, because a container without the secret would
otherwise let every caller in.
"""

from __future__ import annotations

import hmac
from collections.abc import Mapping
from dataclasses import dataclass

from stack.cards.audience import audience_of

__all__ = ["ACTOR", "AUDIENCE", "AUDIENCE_BOUND", "OPEN", "WRITE", "Tokens", "Unauthorised", "Who"]

ACTOR, AUDIENCE = "famstack-actor", "famstack-audience"
# What a route needs: nothing, either token (its answer is narrowed to the audience), or the write token.
OPEN, AUDIENCE_BOUND, WRITE = "open", "audience-bound", "write"


class Unauthorised(Exception):
    """The request carries no token that opens what it asks for. The text says what it needs."""


@dataclass(frozen=True)
class Who:
    """The person a request is by, and the people who will see its answer.

    `audience` is None for the admin, who sees every card. `actor` is "" for a
    request that names nobody. `agent` is true for the agent's token.
    """

    actor: str
    audience: frozenset[str] | None = None
    agent: bool = False


@dataclass(frozen=True)
class Tokens:
    """The two tokens of the curator's API, and the one rule of what a caller has to send.

        Tokens(write="w", agent="a").who(WRITE, {"authorization": "Bearer w"})             # Who("", None)
        Tokens(write="w", agent="a").who(AUDIENCE_BOUND, {"authorization": "Bearer a"})    # raises Unauthorised
    """

    write: str
    agent: str

    def who(self, access: str, headers: Mapping[str, str]) -> Who:
        """Who asks for a route that needs `access`. `headers` are looked up by lower-case name.

        Raises `Unauthorised` without a token that opens the route. It does so too for an
        audience that names nobody, and for the agent's token without one.
        """
        if access == OPEN:
            return Who("", frozenset())
        sent, audience = headers.get("authorization", ""), headers.get(AUDIENCE)
        agent = access == AUDIENCE_BOUND and _carries(sent, self.agent)
        if not agent and not _carries(sent, self.write):
            raise Unauthorised("the memory is read with a token" if access == AUDIENCE_BOUND
                               else "this needs the memory's write token")
        people = audience_of(audience)
        # SAFETY: a value that names nobody must never become the admin's view.
        if not people and (agent or audience is not None):
            raise Unauthorised("`Famstack-Audience` names the people who will see the answer")
        return Who(headers.get(ACTOR, "").strip(), people, agent)


def _carries(authorization: str, token: str) -> bool:
    """Whether the `Authorization` header `authorization` is a bearer of `token`."""
    scheme, _, given = authorization.partition(" ")
    return bool(token) and scheme.lower() == "bearer" \
        and hmac.compare_digest(given.strip().encode(), token.encode())
