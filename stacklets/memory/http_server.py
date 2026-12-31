"""The curator's HTTP server: takes each request to the part that answers it, and checks who may read.

    server = serve(CardsAPI(vault=clone), tokens=Tokens(write=write_token, agent=agent_token), port=8090)

Every read needs a token (`bearer.Tokens`). The write token reads every route.
The agent's token reads the routes that apply an audience, and has to send one.
`/fonts` and `/media` need none. A font is no family data, and a browser's request for
a media file carries no token.

The token is checked before the graph, git or a file is read. A caller without one
therefore gets 401 also for a card that does not exist.

The card editor, the card store and the lists check their tokens themselves.
`serving.py` puts the parts together. `cards_api.py` lists the routes.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol
from urllib.parse import parse_qs, unquote, urlparse

from .bearer import Tokens, Unauthorised
from .cards_api import CardsAPI, route_of

__all__ = ["PORT", "CuratorServer", "serve"]

PORT = 8090
_CARDS = "/cards/"
# The routes that need no token.
# shortcut: a media file needs no token, because core passes a browser's request on without one.
# Remove `media` here once core reads it for the device.
_OPEN = ("fonts", "media")
# The routes that the agent's token may read, because they narrow their answer to an audience.
_FOR_AN_AUDIENCE = ("find", "card", "links", "history", "overview", "people")


class Editor(Protocol):
    """What answers `/cards/<id>`: `card_edit.CardEditor`."""

    def answer(self, method: str, card_id: str, headers: dict[str, str],
               body: bytes) -> tuple[int, dict[str, str], bytes]: ...


class Routes(Protocol):
    """What answers a set of routes: `memory.cards.StoreAPI`, `memory.lists.routes.ListsAPI`."""

    def serves(self, path: str) -> bool: ...

    def answer(self, method: str, path: str, headers: dict[str, str],
               body: bytes) -> tuple[int, dict[str, str], bytes]: ...


class CuratorServer(ThreadingHTTPServer):
    """The server with the parts that answer its requests. `serve` starts one."""

    def __init__(self, address: tuple[str, int], api: CardsAPI, *, tokens: Tokens,
                 on_push: Callable[[], None] | None, editor: Editor | None, with_routes: list[Routes]):
        super().__init__(address, _Handler)
        self.api, self.tokens = api, tokens
        self.on_push, self.editor, self.with_routes = on_push, editor, with_routes


def serve(api: CardsAPI, *, tokens: Tokens, host: str = "0.0.0.0", port: int = PORT,
          on_push: Callable[[], None] | None = None,
          editor: Editor | None = None, store_api: Routes | None = None,
          lists_api: Routes | None = None) -> CuratorServer:
    """Start answering on `host:port` in a background thread, and return the server.

    - `tokens` open the reads of `api`. The other parts check their own.
    - `on_push` is called for each `POST /push`.
    - `editor` answers `/cards/<id>` (`card_edit.CardEditor`).
    - `store_api` answers the card store's routes (`memory.cards.StoreAPI`).
    - `lists_api` answers those of the lists (`memory.lists.routes.ListsAPI`).

    Without one of them, its routes are not there.
    """
    server = CuratorServer((host, port), api, tokens=tokens, on_push=on_push, editor=editor,
                           with_routes=[routes for routes in (store_api, lists_api) if routes is not None])
    threading.Thread(target=server.serve_forever, daemon=True, name="cards-api").start()
    return server


class _Handler(BaseHTTPRequestHandler):
    """One request: the store's and the lists' routes first, then `/cards/<id>`, then the rest."""

    server: CuratorServer  # pyright: ignore[reportIncompatibleVariableOverride]

    def do_GET(self):
        if not (self._routed("GET") or self._card("GET")):
            self._reply(*_read(self.server.api, self.server.tokens, self))

    def do_PATCH(self):
        if not (self._routed("PATCH") or self._card("PATCH")):
            self._reply(404, {}, b"")

    def do_POST(self):
        if self._routed("POST") or self._card("POST"):
            return
        # Forgejo sends the push as JSON. Its content is not needed, because
        # the curator reads what changed from git.
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        on_push = self.server.on_push if urlparse(self.path).path == "/push" else None
        if on_push is not None:
            on_push()
        self._reply(404 if on_push is None else 204, {}, b"")

    def _routed(self, method: str) -> bool:
        """Answer a request for one of the store's or the lists' routes; False for any other."""
        path = urlparse(self.path).path
        routes = next((routes for routes in self.server.with_routes if routes.serves(path)), None)
        if routes is None:
            return False
        self._reply(*_answered(routes.answer, method, path, self))
        return True

    def _card(self, method: str) -> bool:
        """Answer a request for `/cards/<id>`; False for any other path."""
        path, editor = urlparse(self.path).path, self.server.editor
        if editor is None or not path.startswith(_CARDS):
            return False
        self._reply(*_answered(editor.answer, method, unquote(path[len(_CARDS):]), self))
        return True

    def _reply(self, status: int, sent: dict[str, str], answer: bytes) -> None:
        self.send_response(status)
        for name, value in sent.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, format, *args):
        pass


def _read(api: CardsAPI, tokens: Tokens, request: BaseHTTPRequestHandler) -> tuple[int, dict[str, str], bytes]:
    """(status, headers, body) for a GET of one of `api`'s routes, or 401 without the token it needs."""
    url = urlparse(request.path)
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    try:
        _check_token(tokens, route_of(url.path)[0], request.headers.get("Authorization") or "", query.get("audience"))
        status, kind, body = api.answer(url.path, query)
    except Unauthorised as e:
        return 401, {"Content-Type": "application/json", "WWW-Authenticate": "Bearer"}, \
            json.dumps({"error": str(e)}).encode()
    except Exception as e:  # one bad card must not take the API down
        status, kind, body = 500, "application/json", json.dumps({"error": str(e)}).encode()
    sent = {"Content-Type": kind + ("; charset=utf-8" if "json" in kind else ""),
            "X-Content-Type-Options": "nosniff"}
    if kind.startswith("font/"):
        sent["Cache-Control"] = "max-age=604800"
    if kind == "application/octet-stream":
        sent["Content-Disposition"] = "attachment"
    return status, sent, body


def _check_token(tokens: Tokens, route: str, authorization: str, audience: str | None) -> None:
    """Raise `Unauthorised` when the request may not read `route`. A route not named here needs the write token."""
    if route in _FOR_AN_AUDIENCE:
        tokens.audience_for(authorization, audience)
    elif route not in _OPEN:
        tokens.require_write(authorization)


def _answered(answer: Callable[..., tuple[int, dict[str, str], bytes]], method: str, what: str,
              request: BaseHTTPRequestHandler) -> tuple[int, dict[str, str], bytes]:
    """`answer(method, what, headers, body)` for `request`, or a 500 when it fails.

    One bad card or a failing write must not take the API down."""
    body = request.rfile.read(int(request.headers.get("Content-Length") or 0))
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        return answer(method, what, headers, body)
    except Exception as e:
        return 500, {"Content-Type": "application/json"}, json.dumps({"error": str(e)}).encode()
