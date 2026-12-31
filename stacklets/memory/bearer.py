"""Whether a request carries one of the curator's tokens.

    carries("Bearer 3f9a...", token)    # True for the token itself

The card store, the card editor and the lists API each ask this for their own
token. An empty token opens nothing, because a container without the secret
would otherwise let every caller in.
"""

from __future__ import annotations

import hmac

__all__ = ["carries"]


def carries(authorization: str, token: str) -> bool:
    """Whether the `Authorization` header `authorization` is a bearer of `token`."""
    scheme, _, given = authorization.partition(" ")
    return bool(token) and scheme.lower() == "bearer" \
        and hmac.compare_digest(given.strip().encode(), token.encode())
