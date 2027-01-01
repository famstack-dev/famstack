"""The curator's HTTP server: checks who may ask, and takes each request to the part that answers it.

    server = serve(CardsAPI(vault=clone), tokens=Tokens(write=write_token, agent=agent_token), port=8090)

`_ACCESS` is the one table of what each route needs. A route that it does not
name needs the write token. The part that answers gets the caller as a `Who`
and checks no token itself (`bearer.py`).

The token is checked before the graph, git or a file is read. A caller without one
therefore gets 401 also for a card that does not exist.

`serving.py` puts the parts together. `cards_api.py` lists the routes.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol
from urllib.parse import ParseResult, parse_qs, unquote, urlparse

from .bearer import AUDIENCE_BOUND, OPEN, WRITE, Tokens, Unauthorised, Who
from .cards_api import CardsAPI, route_of

__all__ = ["PORT", "CuratorServer", "serve"]

PORT = 8090
_CARDS = "/cards/"
Reply = tuple[int, dict[str, str], bytes]
# What a route needs, by the whole first part of its path: `card` is a read, `cards` the card editor.
# SAFETY: a route is audience-bound only when it narrows its answer to `Who.audience`.
_ACCESS = {
    "fonts": OPEN,  # no family data
    "push": OPEN,   # Forgejo's notice, which only makes the curator look sooner
    "find": AUDIENCE_BOUND,
    "card": AUDIENCE_BOUND,
    "links": AUDIENCE_BOUND,
    "history": AUDIENCE_BOUND,
    "overview": AUDIENCE_BOUND,
    "people": AUDIENCE_BOUND,  # the one answer that is the same for every audience (`people/`)
    "media": AUDIENCE_BOUND,
    "lists": AUDIENCE_BOUND,
}


class Routes(Protocol):
    """What answers a set of routes: `cards.StoreAPI`, `lists.routes.ListsAPI` and `_Editing`."""

    def serves(self, path: str) -> bool: ...

    def answer(self, method: str, path: str, who: Who, headers: dict[str, str], body: bytes,
               query: str = "") -> Reply:
        """(status, headers, body). `query` is what follows the `?` of the address."""
        ...

    def unauthorised(self, detail: str) -> Reply:
        """The 401 in the shape that the clients of these routes read."""
        ...


class Editor(Protocol):
    """What changes one card: `card_edit.CardEditor`. It knows no address, only the card's id."""

    def answer(self, method: str, card_id: str, actor: str, headers: dict[str, str], body: bytes) -> Reply: ...

    def unauthorised(self, detail: str) -> Reply: ...


class _Editing:
    """The routes `/cards/<card id>` of an `Editor`."""

    def __init__(self, editor: Editor):
        self._editor = editor
        self.unauthorised = editor.unauthorised

    def serves(self, path: str) -> bool:
        return path.startswith(_CARDS)

    def answer(self, method: str, path: str, who: Who, headers: dict[str, str], body: bytes,
               query: str = "") -> Reply:
        return self._editor.answer(method, unquote(path.removeprefix(_CARDS)), who.actor, headers, body)


class CuratorServer(ThreadingHTTPServer):
    """The server with the parts that answer its requests. `serve` starts one."""

    def __init__(self, address: tuple[str, int], api: CardsAPI, *, tokens: Tokens,
                 on_push: Callable[[], None] | None, parts: list[Routes]):
        super().__init__(address, _Handler)
        self.api, self.tokens, self.on_push, self.parts = api, tokens, on_push, parts


def serve(api: CardsAPI, *, tokens: Tokens, host: str = "0.0.0.0", port: int = PORT,
          on_push: Callable[[], None] | None = None,
          editor: Editor | None = None, store_api: Routes | None = None,
          lists_api: Routes | None = None) -> CuratorServer:
    """Start answering on `host:port` in a background thread, and return the server.

    - `tokens` open the routes, as `_ACCESS` says.
    - `on_push` is called for each `POST /push`.
    - `editor` answers `/cards/<id>` (`card_edit.CardEditor`).
    - `store_api` answers the card store's routes (`memory.cards.StoreAPI`).
    - `lists_api` answers those of the lists (`memory.lists.routes.ListsAPI`).

    Without one of them, its routes are not there.
    """
    # The store comes before the editor, because `/cards/<id>/versions` is the store's.
    parts = (store_api, _Editing(editor) if editor else None, lists_api)
    server = CuratorServer((host, port), api, tokens=tokens, on_push=on_push,
                           parts=[part for part in parts if part is not None])
    threading.Thread(target=server.serve_forever, daemon=True, name="cards-api").start()
    return server


class _Handler(BaseHTTPRequestHandler):
    """One request: who asks, then the part that serves the path, else the reads of the cards."""

    server: CuratorServer  # pyright: ignore[reportIncompatibleVariableOverride]

    def do_GET(self):
        self._reply(*self._answered("GET"))

    def do_PATCH(self):
        self._reply(*self._answered("PATCH"))

    def do_POST(self):
        self._reply(*self._answered("POST"))

    def _answered(self, method: str) -> Reply:
        url = urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        headers = {k.lower(): v for k, v in self.headers.items()}
        part = next((part for part in self.server.parts if part.serves(url.path)), None)
        try:
            who = _who(self.server.tokens, url, headers)
        except Unauthorised as e:
            return part.unauthorised(str(e)) if part else _unauthorised(str(e))
        try:
            return part.answer(method, url.path, who, headers, body, url.query) if part else self._own(method, url, who)
        except Exception as e:  # one bad card or a failing write must not take the API down
            return 500, {"Content-Type": "application/json"}, json.dumps({"error": str(e)}).encode()

    def _own(self, method: str, url: ParseResult, who: Who) -> Reply:
        """The answer to a request that no part serves: Forgejo's notice, or a read of the cards."""
        if route_of(url.path)[0] == "push":
            return self._pushed(method, url.path)
        return _read(self.server.api, url, who) if method == "GET" else (404, {}, b"")

    def _pushed(self, method: str, path: str) -> Reply:
        """Forgejo sends the push as JSON. Its content is not needed, because
        the curator reads what changed from git."""
        if (method, path) != ("POST", "/push") or self.server.on_push is None:
            return 404, {}, b""
        self.server.on_push()
        return 204, {}, b""

    def _reply(self, status: int, sent: dict[str, str], answer: bytes) -> None:
        self.send_response(status)
        for name, value in sent.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, format, *args):
        pass


def _who(tokens: Tokens, url: ParseResult, headers: dict[str, str]) -> Who:
    """Who asks for `url`. Raises `Unauthorised` for a caller who may not."""
    who = tokens.who(_ACCESS.get(route_of(url.path)[0], WRITE), headers)
    # SAFETY: an audience in the address is not read. Ignored, it would give the admin's view.
    if "audience" in parse_qs(url.query, keep_blank_values=True):
        raise Unauthorised("the audience is named in the `Famstack-Audience` header, not in the address")
    return who


def _read(api: CardsAPI, url: ParseResult, who: Who) -> Reply:
    """The answer to a GET of one of `api`'s routes."""
    status, kind, body = api.answer(url.path, {k: v[0] for k, v in parse_qs(url.query).items()}, who.audience)
    sent = {"Content-Type": kind + ("; charset=utf-8" if "json" in kind else ""),
            "X-Content-Type-Options": "nosniff"}
    if kind.startswith("font/"):
        sent["Cache-Control"] = "max-age=604800"
    if kind == "application/octet-stream":
        sent["Content-Disposition"] = "attachment"
    return status, sent, body


def _unauthorised(detail: str) -> Reply:
    return 401, {"Content-Type": "application/json", "WWW-Authenticate": "Bearer"}, \
        json.dumps({"error": detail}).encode()
