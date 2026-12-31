"""The curator's two tokens, and whom a request with one of them reads for.

    carries("Bearer 3f9a...", token)              # True for the token itself
    tokens = Tokens(write=write_token, agent=agent_token)
    tokens.audience_for("Bearer 3f9a...", "homer,marge")    # frozenset({"homer", "marge"})

| Token | What it opens |
|---|---|
| the write token | every route. Without an audience it reads as the admin, who sees every card |
| the agent's token | the lists and the reads of cards, always for named people |

An empty token opens nothing, because a container without the secret would
otherwise let every caller in.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from stack.cards.audience import audience_of

__all__ = ["Tokens", "Unauthorised", "carries"]


class Unauthorised(Exception):
    """The request carries no token that opens what it asks for. The text says what it needs."""


def carries(authorization: str, token: str) -> bool:
    """Whether the `Authorization` header `authorization` is a bearer of `token`."""
    scheme, _, given = authorization.partition(" ")
    return bool(token) and scheme.lower() == "bearer" \
        and hmac.compare_digest(given.strip().encode(), token.encode())


@dataclass(frozen=True)
class Tokens:
    """The two tokens of the curator's API, and the one rule of what a reader has to send.

        Tokens(write="w", agent="a").audience_for("Bearer w", None)     # None: the admin's view
        Tokens(write="w", agent="a").audience_for("Bearer a", ",")      # raises Unauthorised
    """

    write: str
    agent: str

    def is_agent(self, authorization: str) -> bool:
        return carries(authorization, self.agent)

    def require_write(self, authorization: str) -> None:
        """Raise `Unauthorised` for a request without the write token."""
        if not carries(authorization, self.write):
            raise Unauthorised("this needs the memory's write token")

    def audience_for(self, authorization: str, audience: str | None) -> frozenset[str] | None:
        """The people that a request with either token reads for. None is the admin's view.

        `audience` is what the request sent, or None when it sent none.
        Raises `Unauthorised` without a token, and for the agent's token when
        `audience` names nobody.
        """
        agent = self.is_agent(authorization)
        if not agent and not carries(authorization, self.write):
            raise Unauthorised("the memory is read with a token")
        # SAFETY: a value that names nobody is an empty audience, never the admin's view.
        people = None if audience is None else audience_of(audience) or frozenset()
        if agent and not people:
            raise Unauthorised("this token needs the people who will see the answer")
        return people
