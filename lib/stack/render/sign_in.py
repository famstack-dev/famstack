"""Single sign-on (OpenID Connect) between stacklets.

A client stacklet declares `[oidc]`. A provider stacklet declares
`[oidc_provider]`. Neither names the other. The provider's hooks read
`oidc_clients()`, register each client with the identity service and hand
the credentials to `store_oidc_client()`. The client reads them as
`{oidc_issuer}`, `{oidc_client_id}` and `{oidc_client_secret}`.

Credentials are stored in the provider's secret namespace. `stack destroy
<provider>` therefore deletes them, and every client falls back to its own
login on its next `stack up`.
"""

from __future__ import annotations

from collections import defaultdict

from .addresses import own_template_vars, public_url
from .variables import template_vars


def oidc_clients(stack) -> list[dict]:
    """Every stacklet with an `[oidc]` table, as a provider needs it.

    `callbacks` are filled with the client's own variables: `{url}` is the
    client's public URL. `client_id` and `client_secret` are what is stored
    now, None before the first registration.
    """
    provider = _oidc_provider(stack)
    variables = template_vars(stack)
    clients = []
    for s in stack.discover():
        oidc = s["manifest"].get("oidc")
        if oidc is None:
            continue
        own = defaultdict(str, variables)
        own.update(own_template_vars(stack, s["id"], s.get("port", 0)))
        client_id, client_secret = _credentials(stack, provider, s["id"])
        clients.append({
            "stacklet":      s["id"],
            "name":          oidc.get("name") or s["name"],
            "callbacks":     [c.format_map(own) for c in oidc.get("callbacks", [])],
            "client_id":     client_id,
            "client_secret": client_secret,
        })
    return clients


def store_oidc_client(stack, stacklet_id: str, client_id: str, client_secret: str) -> None:
    """Store the credentials the provider issued for a client stacklet.
    Raises ValueError when no stacklet is a provider."""
    provider = _oidc_provider(stack)
    if provider is None:
        raise ValueError("No stacklet declares [oidc_provider]")
    id_key, secret_key = _secret_names(stacklet_id)
    stack.secrets.set(provider["id"], id_key, client_id)
    stack.secrets.set(provider["id"], secret_key, client_secret)


def oidc_template_vars(stack, stacklet: dict) -> dict:
    """`{oidc_*}` for one stacklet: all three set, or all three empty.

    A client without both credentials gets nothing, because a compose
    file switches the login on by testing one variable.
    """
    empty = {"oidc_issuer": "", "oidc_client_id": "", "oidc_client_secret": ""}
    if "oidc" not in stacklet["manifest"]:
        return empty
    provider = _oidc_provider(stack)
    client_id, client_secret = _credentials(stack, provider, stacklet["id"])
    if provider is None or not (client_id and client_secret):
        return empty
    return {
        "oidc_issuer":        public_url(stack, provider["id"], provider.get("port", 0)),
        "oidc_client_id":     client_id,
        "oidc_client_secret": client_secret,
    }


def _oidc_provider(stack) -> dict | None:
    """The stacklet that declares `[oidc_provider]`. The first one found wins."""
    return next((s for s in stack.discover() if "oidc_provider" in s["manifest"]), None)


def _credentials(stack, provider: dict | None, stacklet_id: str) -> tuple[str | None, str | None]:
    if provider is None:
        return None, None
    id_key, secret_key = _secret_names(stacklet_id)
    return stack.secrets.get(provider["id"], id_key), stack.secrets.get(provider["id"], secret_key)


def _secret_names(stacklet_id: str) -> tuple[str, str]:
    """Secret names, in the provider's namespace, for one client stacklet."""
    sid = stacklet_id.upper()
    return f"CLIENT_{sid}_ID", f"CLIENT_{sid}_SECRET"
