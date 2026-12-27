"""What the tools server answers on which listener, and whether a request
came from the Mac that runs famstack.

The server listens four times. The internal listener is never published.
Only the stack's containers reach it, over the Docker network, and it serves
everything. The public listener is the home address, the published port
(42000).

Docker's port forwarding gives every request through it the same source
address, whether it comes from this Mac or from a phone on the Wi-Fi. An
address therefore says nothing about who is calling. The listener does.

The Mac's address is the third listener, published on 127.0.0.1:42002 only.
A browser on this Mac reaches it. Every container of the stack reaches it
too, through `host.docker.internal`.

The listener alone is therefore not the proof. A request through it is the
Mac's when it carries the admin key as well (`devices/admin_key.py`, ADR-023
D23). Anything else gets the page that asks for the key. It serves every
route:

    here(request)      # True only through 127.0.0.1:42002, with the admin key
    serves(PUBLIC_PORT, "/setup")            # True
    serves(PUBLIC_PORT, "/tools/stack/status")  # False: for containers

Why the listener and not the Host header: a header is what the caller says
about itself. Any device on the home network can send `Host:
localhost:42000` to the home address. A page that showed the family's
passwords for that header would show them to any device. The listener is a
fact of the connection.

A request through the home address is never `here`. That includes the Mac's
own browser on an old bookmark of `localhost:42000`, and that page links to
the Mac's address instead.

The fourth listener is the old address of the family wiki (port 42070).
It serves no route: every path is a redirect to the memory pages on the
home address (`wiki_door.py`).

The home address serves what the browsers in the house open:

- the persistent links (`/<prefix>/...`)
- the dashboard (`/dashboard`) with what it loads
- the setup page (`/setup`)
- the card pages (`/card/<card id>`, `memory_ui`) to read, with their media
  and fonts only (`cards_page.BROWSER_ROUTES`)

Search, logs and status are for the stack's containers. The Mac's address
also serves the card browser's old address (`/cards`), which sends a browser
on to `/card/<card id>`. It serves the card door the `./stack` commands use
(`/cards/api`) as well.

Every change to the server answers only on the Mac's address, and so does
the setup page that makes them. The changes start a stacklet, set the family
or answer setup questions. They also start the AI's downloads and ask for
the AI's first words. A route declares it with `mac_only`, which runs before
the route asks the host API anything:

    @app.post("/dashboard/api/family", dependencies=[Depends(mac_only)])

Through the home address `mac_only` raises `OnlyOnTheMac`. The server
answers it with 403, whatever Host header the request sends. A browser gets
the page "This happens on the Mac that runs famstack". A post gets
`{"error", "mac": "<the Mac's setup page>"}`. The stacker bot starts
stacklets through the host API and not through these routes. The rule does
not touch it.

Reads stay open there to a paired device. Each of the family's devices sees
the stack's state, and a start on the Mac shows live on each of them.

Pure but for one import: Starlette's `Request`, the annotation by which
FastAPI hands a dependency the request. It has no route and no app, because
the rule is tested on its own.
"""

from __future__ import annotations

from starlette.requests import Request

__all__ = ["INTERNAL_PORT", "PUBLIC_PORT", "CARDS_PORT", "WIKI_PORT", "CARDS_PREFIX", "DASHBOARD_PREFIX",
           "MEMORY_PREFIX", "SETUP_PATH", "serves", "here", "mac_only", "OnlyOnTheMac"]

INTERNAL_PORT = 8000
PUBLIC_PORT = 8001
# The Mac's address: published on 127.0.0.1 only (core's compose file), so
# only a browser or a command on this Mac reaches it. It serves every route,
# and a request through it is `here`. Named for the card browser it served
# first.
CARDS_PORT = 8002
CARDS_PREFIX = "/cards"
# The old address of the family wiki, published on 42070 (`wiki_door`).
WIKI_PORT = 8070
# The card pages, one per card of the family memory. Two routes under it
# take a change: `PATCH /card/<id>` and `POST /card/<id>/items`. Both go
# through the card door (`memory_ui/editing`). No other route takes a change.
#
# The prefix names the kind, as the chat link `/go/card/<card id>` does.
# It leaves "memory" free for the memory's own pages.
CARD_PREFIX = "/card"
# The memory's pages, read only (`memory_home`): "My memory" for the person
# on the paired device, the family's page, and the pages they link to.
MEMORY_PREFIX = "/memory"
# The dashboard: its page, its files and its widgets' data, every route under
# this one prefix (`server.py` and the page take it from here).
DASHBOARD_PREFIX = "/dashboard"
# The setup page (`setup_page.py`): the admin's page, apart from the
# family's dashboard, so it can be limited to this Mac or the admin later
# without touching the family's page. It loads the dashboard's files.
SETUP_PATH = "/setup"


def serves(listener_port: int | None, path: str, link_prefix: str = "go") -> bool:
    """Whether a request on `listener_port` for `path` is answered.

    The internal listener and the Mac's address serve every path; any
    other port counts as the network, so a listener added later is closed
    until said otherwise.

        serves(CARDS_PORT, "/setup")             # True
        serves(PUBLIC_PORT, "/go/docs/42")       # True
        serves(PUBLIC_PORT, "/cards")            # False
    """
    if listener_port == INTERNAL_PORT:
        return True
    if listener_port == CARDS_PORT:
        return True
    # The dashboard's reads, the card pages and the memory's pages are
    # answered here for a paired device (the gate in `devices`).
    # The dashboard's changes are not, because each declares `mac_only`.
    # The memory's pages take no write. The card pages take two changes.
    # The card door decides their editor from the device.
    #
    # The root sends a browser on to the dashboard (`server.discover`).
    return (path == "/" or path.startswith(f"/{link_prefix}/") or _under(path, DASHBOARD_PREFIX)
            or path == SETUP_PATH or _under(path, CARD_PREFIX) or _under(path, MEMORY_PREFIX))


def here(request) -> bool:
    """Whether `request` came from the admin's browser on the Mac that runs
    famstack: true only for a request through the Mac's address
    (127.0.0.1:42002) that the gate let in with the admin key
    (`request.state.who`, `devices.admin_key`).

    Reads the listener from the request's ASGI scope (`server`, the
    address and port the connection was accepted on); a request without
    one is not here. Never reads a header: the caller sets those.

        here(request)    # through 127.0.0.1:42002 with the admin key: True
        here(request)    # through <mac>:42000, any Host header: False
    """
    # SAFETY: this decides whether a page shows the family's passwords and
    # takes secret answers. The listener and the admin key decide it, never
    # a header: every container reaches the Mac's listener too, so the
    # gate's verdict (`devices.admin_key`) is asked as well.
    listener = (request.scope.get("server") or (None, None))[1]
    verdict = getattr(getattr(request, "state", None), "who", None)
    return listener == CARDS_PORT and getattr(verdict, "kind", "") == "mac"


class OnlyOnTheMac(Exception):
    """A change that came through the home address: raised by `mac_only`,
    answered by the server with 403 and the page that says where to go.

        POST <mac>:42000/dashboard/api/family    # OnlyOnTheMac("/dashboard/api/family")
    """


def mac_only(request: Request) -> None:
    """Let a request through only when it came from the Mac that runs
    famstack (`here`); raise `OnlyOnTheMac` for any other. A route
    dependency, so it runs before the route reads its body or asks the
    host API anything.

        mac_only(request)    # through 127.0.0.1:42002 with the admin key: returns None
        mac_only(request)    # through <mac>:42000, any Host header: raises OnlyOnTheMac
    """
    # SAFETY: every change to the server goes through here. Through the
    # home address nothing may run: no `stack` command, no file, no speech.
    if not here(request):
        raise OnlyOnTheMac(request.url.path)


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")
