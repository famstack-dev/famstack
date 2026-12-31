"""The family memory's cards as JSON, for pages that show them.

The memory stacklet owns the cards and serves them, and core's pages render them.
The routes are the read operations of the card graph (`graph.py`).
`stack memory find`, `card` and `links` print the same ones, which keeps a page and the CLI in agreement.

    GET /find?q=<words>&type=&person=&since=&until=&sort=newest&limit=&audience=
                               a list's line names its `topics` and counts its `open_items`
    GET /card/<id>?audience=       also `topic/<id>`, by the id a topic has or had
    GET /links/<id>?depth=2&audience=
    GET /history?limit=&audience=  what changed lately, newest first (`stack.cards.activity`)
    GET /overview/<view>?audience= the sections of a memory page for one person (`overview/`)
        &part=2                       the part of a page's long list (`kind/note`, `topic/<id>`, ...)
    GET /people
    GET /report                where the memory does not meet its format yet
    GET /media/<path>?audience= a photo or recording a card embeds
    GET /fonts/<file>          the famstack faces (`memory/fonts/`)
    POST /push                 Forgejo's notice of a push to the memory repo
    GET|PATCH /cards/<id>  one card to change, and the change (`card_edit.py`)
    POST /commits, GET /pending, GET /cards/<id>/versions
                           the card store: writes, what waits, a card's history
                           (`memory.cards.StoreAPI`)
    GET /lists/<name>, POST /lists/changes
                           the family's lists, for a caller with a token (`memory.lists`)

The cards are the files of the vault.
A card comes as its type's renderer writes it (`rendered`, ADR-016 §4).
The chat and `stack memory card` show the same markdown.

`POST /push` is the one route that is no read.
The memory repo's webhook calls it on every push, and the curator then pulls at once.
It carries no secret, because all it can do is make the curator look sooner.

`/cards/<id>` is the card write endpoint, the one way to change a card.
`serve` takes it as `editor`, because it needs `jsonschema` and a Forgejo token.
Only the curator's container has them.

`audience` is who will see the answer, as person ids with commas between them.
A card in a person's own bucket is shown only when that person is the whole audience.
No audience is the admin's view.
The report is the admin's and takes none (`format_check.py`, the same as `stack memory check-format`).

A file of the media archive is served only to an audience that may read a card with the file.
"View as" therefore cannot open another person's photo.
The admin reads every file, and nothing outside the archive is served.

The API listens on the stack's network only and is never published.
A browser reaches it only through core's card page, which passes reads through.
The curator starts it (`serve`).
It uses the standard library only, like the curator.

The graph is built from the files and the git log.
It is kept per version of the vault and built again only when the vault moved.
"""

from __future__ import annotations

import json
import mimetypes
import subprocess
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, unquote, urlparse


from .format_check import format_report
from .bot.diary.card import DIARY_TYPE, diary_sources
from .note_card import card_sources
from .graph import Card, Graph, load_graph, media_of, person_slug, tags_of
from .aibox import BoxStore
from .overview import NoSuchPage, overview
from stack import clock
from stack.cards import ARCHIVE, blob_id
from stack.cards.audience import audience_of
from stack.cards.activity import card_files, log_command, parse_log
from stack.cards.sources import SourcesMismatch
from stack.links import go_page
from stack.lists import FamilyList, ListError, read_list
from stack.tags import tag_label

PORT = 8090
# What a result page lists at most; a page asks for more by narrowing.
FIND_LIMIT = 60
HISTORY_LIMIT = 40
# How many commits a history page reads per change it answers: commits that
# touch no card the audience may read (a removed file, another person's
# bucket) are read and left out.
_HISTORY_SCAN = 5
# The cards a change lists at most; `count` says how many it touched.
CARDS_PER_CHANGE = 6
_FRONTMATTER_END = "\n---\n"
# What a browser may show in the page from the media archive. Any other
# file is sent as bytes to download, so nothing in the archive runs as a
# page (an SVG or HTML a family member filed).
_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".heic": "image/heic",
    ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
    ".pdf": "application/pdf",
}
_NOT_FOUND = (404, "application/json", b'{"error": "no such file"}')
_CARDS = "/cards/"


class Editor(Protocol):
    """What answers `/cards/<id>`: `card_edit.CardEditor`."""

    def answer(self, method: str, card_id: str, headers: dict[str, str],
               body: bytes) -> tuple[int, dict[str, str], bytes]: ...


class Routes(Protocol):
    """What answers a set of routes: `memory.cards.StoreAPI`, `memory.lists.routes.ListsAPI`."""

    def serves(self, path: str) -> bool: ...

    def answer(self, method: str, path: str, headers: dict[str, str],
               body: bytes) -> tuple[int, dict[str, str], bytes]: ...


@dataclass
class CardsAPI:
    """Answers the routes above for one copy of the family memory.

        api = CardsAPI(vault=Path("/data/memory/vault"))
        status, kind, body = api.answer("/card/person/homer", {})
    """

    vault: Path
    fonts: Path | None = None
    media: Path | None = None
    shared_bucket: str = "family"
    # The instance's, for the labels of tags on a card and on a tag's page.
    language: str = "en"
    _graphs: dict = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def answer(self, path: str, query: dict[str, str]) -> tuple[int, str, bytes]:
        """(status, content type, body) for a GET of `path` with `query`."""
        route, _, rest = path.strip("/").partition("/")
        if route == "fonts":
            return self._font(rest)
        if route == "report":
            return _json(format_report(self._graph(None)))
        audience = audience_of(query.get("audience"))
        graph = self._graph(audience)
        if route == "media":
            return self._media(unquote(rest), graph, audience)
        if route == "find":
            return _json(_found(graph, query))
        if route == "card":
            card = graph.card(unquote(rest))
            # `etag` is the file's blob id on disk, the version a page sends as `If-Match`.
            return _json({**_full(card, graph, self.language),
                          "etag": blob_id((self.vault / card.path).read_bytes())}) if card else _missing(rest)
        if route == "links":
            card = graph.card(unquote(rest))
            if card is None:
                return _missing(rest)
            depth = max(1, min(_int(query.get("depth"), 1), 3))
            return _json({"card": _summary(card), "around": _around(graph, card, depth)})
        if route == "history":
            return _json(self._history(graph, _int(query.get("limit"), HISTORY_LIMIT)))
        if route == "overview":
            try:
                return _json(overview(graph, unquote(rest), audience=audience, today=clock.today(),
                                      part=_part(query.get("part")),
                                      boxes=BoxStore.open, language=self.language))
            except NoSuchPage as e:
                return 404, "application/json", json.dumps({"error": str(e)}).encode()
        if route == "people":
            return _json({"people": [_summary(c) for c in graph.cards.values()
                                     if c.type == "person"]})
        return 404, "application/json", b'{"error": "no such route"}'

    def _graph(self, audience: frozenset[str] | None) -> Graph:
        key = (_head(self.vault), audience)
        with self._lock:
            if key not in self._graphs:
                self._graphs = {k: g for k, g in self._graphs.items() if k[0] == key[0]}
                self._graphs[key] = load_graph(self.vault, audience=audience,
                                               shared_bucket=self.shared_bucket)
            return self._graphs[key]

    def _history(self, graph: Graph, limit: int) -> dict:
        """The latest changes, newest first as git has them: when, who, what
        kind of change (`stack.cards.commits.kind_of`) and the cards it touched.

        A change touching no card the audience may read is left out, so
        "view as" never shows that something private changed. A change
        over many cards (a migration) is one entry with a `count`, how many
        of each type (`types`) and its first few cards.
        """
        r = subprocess.run(log_command(str(self.vault), limit * _HISTORY_SCAN),
                           capture_output=True, text=True)
        names = graph.person_names()
        changes = []
        for commit in parse_log(r.stdout):
            cards = list({c.id: c for f in card_files(commit.files)
                          if (c := graph.at(f)) is not None}.values())
            if not cards:
                continue
            changes.append({
                "sha": commit.sha, "at": commit.at, "day": clock.day_of(commit.at),
                "who": commit.who, "who_name": names.get(commit.who, ""),
                "machine": commit.machine, "kind": commit.kind,
                "asked_by": commit.trailers.get("Requested-By", ""),
                "subject": commit.subject, "count": len(cards),
                "types": dict(Counter(c.type for c in cards).most_common()),
                "cards": [{**_summary(c), "link": go_page(c.path, c.meta)}
                          for c in cards[:CARDS_PER_CHANGE]]})
            if len(changes) == limit:
                break
        return {"changes": changes}

    def _media(self, rel: str, graph: Graph, audience: frozenset[str] | None) -> tuple[int, str, bytes]:
        """A file of the media archive, for an audience a card refers to it for.

        A file no card of theirs refers to is answered as missing, so an
        audience cannot learn which photos another person keeps.
        """
        parts = rel.split("/")
        if not self.media or not rel or "" in parts or ".." in parts:
            return _NOT_FOUND
        if audience is not None and rel not in graph.media:
            return _NOT_FOUND
        root = self.media.resolve()
        file = (root / rel).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            return _NOT_FOUND
        kind = _MEDIA_TYPES.get(file.suffix.lower(), "application/octet-stream")
        return 200, kind, file.read_bytes()

    def _font(self, name: str) -> tuple[int, str, bytes]:
        file = (self.fonts / Path(name).name) if self.fonts else None
        if not file or not file.is_file() or file.suffix != ".woff2":
            return 404, "application/json", b'{"error": "no such font"}'
        return 200, "font/woff2", file.read_bytes()


# ── What a card looks like as JSON ───────────────────────────────────────

def _summary(card: Card) -> dict:
    """A card as a line: what every answer that lists cards gives of each.
    A person card adds `person_page`, the id their memory page goes by
    (`bart`)."""
    page = {"person_page": person_slug(card)} if card.type == "person" else {}
    return {**page, "id": card.id, "name": card.name, "type": card.type, "title": card.title,
            "day": card.day,
            "version": card.version, "path": card.path, "persons": list(card.persons),
            "links": len(card.links_out | card.links_in),
            # The files of the media store it embeds or links: a list marks a
            # note made from a file without reading the card whole.
            "media": sorted(media_of(card))}


def _with_pages(card: Card) -> dict:
    """A card as a line, with the page each name in its `persons` opens, as
    the graph linked it for this audience ("" for none, `Card.person_pages`):
    for the answers whose readers link a card's people, the full card and
    `find`."""
    return {**_summary(card), "person_pages": dict(card.person_pages)}


def _found_line(card: Card) -> dict:
    """A card as a line of `find`. A list adds the ids of the topics it
    serves (`topics`) and how many of its items are open (`open_items`), so
    a reader finds a topic's lists without opening each one."""
    line = _with_pages(card)
    if card.type == "list":
        family_list = _read_list(card)
        line["topics"] = [str(t) for t in family_list.topics] if family_list else []
        line["open_items"] = len(family_list.open_items) if family_list else 0
    return line


def _full(card: Card, graph: Graph, language: str) -> dict:
    """A card with everything a reader can show.

    These are its fields, its text, the markdown its type's renderer writes from them, its history and its links.
    """
    body = card.text.split(_FRONTMATTER_END, 1)[1] if card.text.startswith("---") \
        and _FRONTMATTER_END in card.text else card.text
    full = {**_with_pages(card), "meta": _plain(card.meta), "text": body.strip(),
            "rendered": graph.rendered(card, language=language).markdown,
            # A topic tag is its id; a reader sees its label (ADR-017 §4).
            "tag_labels": {t: tag_label(t, graph.ontology, language) for t in tags_of(card)},
            # The topic each tag names, "" for none, and the sender's card:
            # what the graph linked, so a reader opens the same page.
            "tag_topics": dict(card.tag_topics), "sender_page": card.sender_card,
            "changes": [{"sha": c.sha, "day": c.day, "at": c.at, "who": c.who, "subject": c.subject}
                        for c in card.changes[:12]],
            **_walk(card, graph)}
    if card.type in ("list", ARCHIVE):
        full["items"] = _items(card, graph)
    if card.type == "list":
        full["archive"] = _archive(card, graph)
    if card.sidecar is not None or card.type == DIARY_TYPE:
        full.update(_provenance(card))
    return full


def _provenance(card: Card) -> dict:
    """Where a card's sources came from and how it was made, from its sidecar
    (ADR-018 §3): each source with its quote, the filer, and `made`.

    The same list a refile reads (`note_card.card_sources`), so a reader
    shows what the model was given. A note whose quotes and sources do
    not pair up shows none; the format report names it. A diary card is
    read as the diary reads it (`diary_sources`): its quotes are the
    family's words also without a sidecar, or with a quote a person added.
    """
    read = diary_sources if card.type == DIARY_TYPE else card_sources
    try:
        sources = [s.shown() for s in read(card.text, card.sidecar or {})]
    except SourcesMismatch:
        sources = []
    side = card.sidecar or {}
    return {"sources": sources, "filed_by": str(side.get("filed_by") or ""),
            "made": dict(side.get("made") or {})}


def _walk(card: Card, graph: Graph) -> dict:
    """The cards on either side of `card`, as a page walks them: what links
    to it (`linked_from`) and what it links to (`links_to`).

    A link both ways is shown once, with what the card links to, and marked
    `both`, so a person and their note are not listed twice (review G11).
    """
    both = card.links_out & card.links_in
    return {"linked_from": _groups(card.links_in - both, graph, both=set()),
            "links_to": _groups(card.links_out, graph, both=both)}


def _groups(ids: set[str], graph: Graph, *, both: set[str]) -> list[dict]:
    """`ids` by card type, the largest group first, newest first inside one:
    `[{"type": "note", "count": 2, "cards": [...]}]`."""
    by_type: dict[str, list[Card]] = {}
    for cid in ids:
        if other := graph.cards.get(cid):
            by_type.setdefault(other.type, []).append(other)
    groups = []
    for kind, cards in sorted(by_type.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        cards.sort(key=lambda c: (c.day or "", c.title), reverse=True)
        groups.append({"type": kind, "count": len(cards),
                       "cards": [{**_summary(c), "both": c.id in both} for c in cards]})
    return groups


def _items(card: Card, graph: Graph) -> list[dict]:
    """A list card's items, as `stack memory list show` reads them.

    Each item also names the records it came from that `graph` holds (`sources`: `[{"id": ..., "title": ...}]`), so a reader
    links a letter's to-do to the letter. A record the audience may not
    read is not in the graph and is not named.
    """
    family_list = _read_list(card)
    if family_list is None:  # a list file that does not parse shows as its text
        return []
    return [{"text": i.text, "done": i.done, "section": i.section, "due": i.due,
             "done_on": i.done_on, "people": list(i.people),
             "sources": _sources(i.sources, graph)}
            for i in family_list.items]


def _read_list(card: Card) -> FamilyList | None:
    """The list in `card`'s file, or None for a file that does not parse as one."""
    try:
        return read_list(card.text, path=card.path)
    except ListError:
        return None


def _sources(paths: tuple[str, ...], graph: Graph) -> list[dict]:
    """The records at `paths` that `graph` holds, by id and title."""
    return [{"id": c.id, "title": c.title} for path in paths if (c := graph.at(path))]


def _archive(card: Card, graph: Graph) -> list[dict]:
    """A list's months in its archive, newest first, each with its card id
    and how many items it holds: `[{"id": "list-markt-2026-10", "month":
    "2026-10", "items": 24}]`. A month card links its list (`graph._link`),
    so the months are the list's archive cards that link to it."""
    months = [graph.cards[i] for i in card.links_in
              if i in graph.cards and graph.cards[i].type == ARCHIVE]
    found = [{"id": m.id, "month": m.path.rsplit("/", 1)[-1].removesuffix(".md"),
              "items": len(_items(m, graph))} for m in months]
    return sorted(found, key=lambda m: m["month"], reverse=True)


def _around(graph: Graph, card: Card, depth: int) -> list[dict]:
    """The cards within `depth` links, each with the nearer card it was reached
    through (`via`), so a page can draw the path: the card itself for the first ring."""
    found = graph.neighbours(card.id, depth)
    rings: dict[int, set[str]] = {0: {card.id}}
    for distance, _, other in found:
        rings.setdefault(distance, set()).add(other.id)
    around = []
    for distance, how, other in found:
        nearer = rings.get(distance - 1, set())
        via = next((i for i in sorted(other.links_in | other.links_out) if i in nearer), card.id)
        around.append({"distance": distance, "how": how, "via": via, "card": _summary(other)})
    return around


def _found(graph: Graph, query: dict[str, str]) -> dict:
    limit = max(1, min(_int(query.get("limit"), FIND_LIMIT), 200))
    cards = graph.find(query.get("q", ""), kind=query.get("type", ""),
                       since=query.get("since", ""), until=query.get("until", ""),
                       person=query.get("person", ""), newest=query.get("sort") == "newest",
                       limit=10_000)
    types: dict[str, int] = {}
    for card in graph.cards.values():
        types[card.type] = types.get(card.type, 0) + 1
    return {"total": len(cards), "cards": [_found_line(c) for c in cards[:limit]],
            "types": dict(sorted(types.items(), key=lambda t: -t[1]))}


def _plain(value):
    """Frontmatter as JSON can carry it: dates and other values as text."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


# A part number has at most this many digits: a million parts of 40 cards
# is more than any memory holds, and a longer string is no part.
PART_DIGITS = 6


def _part(value: str | None) -> int:
    """The part of a page's long list a query names: 1 without `part`; the
    number for ASCII digits (at most `PART_DIGITS`); else 0, which no list
    has, so `part=abc` or `part=²` is 404 and never part 1 under a second
    address."""
    if value is None:
        return 1
    return int(value) if value.isascii() and value.isdigit() and len(value) <= PART_DIGITS else 0


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value else default
    except ValueError:
        return default


def _head(repo: Path | None) -> str:
    if repo is None:
        return ""
    r = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                       text=True)
    return r.stdout.strip()


def _json(data: dict) -> tuple[int, str, bytes]:
    return 200, "application/json", json.dumps(data, ensure_ascii=False).encode()


def _missing(ref: str) -> tuple[int, str, bytes]:
    return 404, "application/json", json.dumps({"error": f"no card {unquote(ref)!r}"}).encode()


# ── Serving ───────────────────────────────────────────────────────────────

def serve(api: CardsAPI, *, host: str = "0.0.0.0", port: int = PORT,
          on_push: Callable[[], None] | None = None,
          editor: Editor | None = None, store_api: Routes | None = None,
          lists_api: Routes | None = None) -> ThreadingHTTPServer:
    """Start answering on `host:port` in a background thread, and return the server.

    - `on_push` is called for each `POST /push`.
    - `editor` answers `/cards/<id>` (`card_edit.CardEditor`).
    - `store_api` answers the card store's routes (`memory.cards.StoreAPI`).
    - `lists_api` answers those of the lists (`memory.lists.routes.ListsAPI`).

    Without one of them, its routes are not there.
    """
    with_routes = [routes for routes in (store_api, lists_api) if routes is not None]

    class Handler(BaseHTTPRequestHandler):
        def _routed(self, method: str) -> bool:
            """Answer a request for one of the store's or the lists' routes; False for any other."""
            path = urlparse(self.path).path
            routes = next((routes for routes in with_routes if routes.serves(path)), None)
            if routes is None:
                return False
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k.lower(): v for k, v in self.headers.items()}
            try:
                status, sent, answer = routes.answer(method, path, headers, body)
            except Exception as e:  # a failing write must not take the API down
                status, sent = 500, {"Content-Type": "application/json"}
                answer = json.dumps({"error": str(e)}).encode()
            self._reply(status, sent, answer)
            return True

        def _reply(self, status: int, sent: dict[str, str], answer: bytes) -> None:
            self.send_response(status)
            for name, value in sent.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def _card(self, method: str) -> bool:
            """Answer a request for `/cards/<id>`; False for any other path."""
            path = urlparse(self.path).path
            if editor is None or not path.startswith(_CARDS):
                return False
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k.lower(): v for k, v in self.headers.items()}
            try:
                status, sent, answer = editor.answer(method, unquote(path[len(_CARDS):]), headers, body)
            except Exception as e:  # one bad card must not take the API down
                status, sent = 500, {"Content-Type": "application/json"}
                answer = json.dumps({"error": str(e)}).encode()
            self._reply(status, sent, answer)
            return True

        def do_PATCH(self):
            if not (self._routed("PATCH") or self._card("PATCH")):
                self._not_found()

        def _not_found(self):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            if self._routed("POST") or self._card("POST"):
                return
            # Forgejo sends the push as JSON; its content is not needed,
            # the curator reads what changed from git.
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            found = urlparse(self.path).path == "/push" and on_push is not None
            if found and on_push is not None:
                on_push()
            self.send_response(204 if found else 404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            if self._routed("GET") or self._card("GET"):
                return
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                status, kind, body = api.answer(url.path, query)
            except Exception as e:  # one bad card must not take the API down
                status, kind = 500, "application/json"
                body = json.dumps({"error": str(e)}).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind + ("; charset=utf-8" if "json" in kind else ""))
            self.send_header("Content-Length", str(len(body)))
            if kind.startswith("font/"):
                self.send_header("Cache-Control", "max-age=604800")
            self.send_header("X-Content-Type-Options", "nosniff")
            if kind == "application/octet-stream":
                self.send_header("Content-Disposition", "attachment")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="cards-api").start()
    return server


mimetypes.add_type("font/woff2", ".woff2")
