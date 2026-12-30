"""Where the stack and its services open: on this Mac, at home, under the domain."""

from __future__ import annotations

import socket
from urllib.parse import urlsplit


def _lan_ip(stack) -> str:
    """The host of port-mode URLs and of `{ip}`: `[core] host`, else this
    Mac's address on the home network, else "localhost" when it is offline.

    An admin sets `[core] host` when the address found is not reachable (a
    VPN), or to use a name such as `my-laptop.local`.
    """
    if configured := stack._cfg("core", "host"):
        return configured
    try:
        # Connecting a UDP socket sends nothing. The kernel only picks the
        # interface it would route through.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "localhost"


def _domain_scheme(stack) -> str:
    """https once the proxy serves certificates, http until then.

    The proxy has certificates when `[core] dns_provider` is set. `[core]
    https = true` says that another proxy in front terminates TLS. `_cfg`
    returns a boolean as text, and "False" is truthy, so it is compared.
    """
    if stack._cfg("core", "dns_provider") or stack._cfg("core", "https").lower() == "true":
        return "https"
    return "http"


def public_url(stack, stacklet_id: str, port: int, subdomain: str | None = None) -> str:
    """The URL a person opens to reach a service: `<subdomain>.<domain>` in
    domain mode, `http://<ip>:<port>` in port mode.

    `subdomain` is the manifest's, which can differ from the id: the memory's
    is `wiki`. Without it, the manifest is looked up.
    """
    domain = stack._cfg("core", "domain")
    if not domain:
        return f"http://{_lan_ip(stack)}:{port}"
    if subdomain is None:
        found = stack._find_stacklet(stacklet_id)
        subdomain = found["subdomain"] if found else stacklet_id
    return f"{_domain_scheme(stack)}://{subdomain}.{domain}"


def browser_url(stack, stacklet_id: str, port: int, subdomain: str | None = None) -> str:
    """The address for a browser on this Mac: `public_url` in domain mode,
    localhost in port mode.

    A web app that needs WebCrypto (Element) runs only over HTTPS or on
    localhost. Other devices use an app and `public_url`.
    """
    if stack._cfg("core", "domain"):
        return public_url(stack, stacklet_id, port, subdomain)
    return f"http://localhost:{port}"


def own_template_vars(stack, stacklet_id: str, port: int) -> dict:
    """The variables whose value depends on the stacklet. `{url_host}` is the
    host of `{url}`. SSH uses it, because it is served under the same name."""
    url = public_url(stack, stacklet_id, port)
    return {"url": url, "url_host": urlsplit(url).hostname or "", "ip": _lan_ip(stack),
            "browser_url": browser_url(stack, stacklet_id, port)}


def remote_pages(stack, remote: str, page: str) -> tuple[str, str]:
    """`browser_url` and `url` of a stacklet served at `remote`: that
    server's root with `page`. Another device reaches a server on this Mac's
    loopback at the Mac's address on the home network.

        remote_pages(stack, "http://localhost:8000/v1", "/admin")
        # ("http://localhost:8000/admin", "http://192.168.1.20:8000/admin")
    """
    parts = urlsplit(remote)
    here = f"{parts.scheme}://{parts.netloc}{page}"
    host = parts.hostname or ""
    if host != "localhost" and not host.startswith("127."):
        return here, here
    port = f":{parts.port}" if parts.port else ""
    return here, f"{parts.scheme}://{_lan_ip(stack)}{port}{page}"


def home_url(stack) -> str:
    """The base of core's pages and of the `/go` links: the bare domain, or
    core's own port in port mode, where no proxy runs.

    A `{home_url}/go/...` link survives a rename and a change of the mode,
    because it is resolved when someone opens it.
    """
    domain = stack._cfg("core", "domain")
    return f"{_domain_scheme(stack)}://{domain}" if domain else f"http://{_lan_ip(stack)}:42000"
