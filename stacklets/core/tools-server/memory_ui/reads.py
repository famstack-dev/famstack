"""What the memory's pages read from the memory: its cards API over HTTP,
and its repository's history for a removed card.

The memory stacklet owns the cards and serves them through its cards API
(`stacklets/memory/cards_api.py`). Core's pages only read. Every read here
goes through the route check of `cards_page.upstream`. The pages have their own
list of routes for it (`PAGE_ROUTES`), on the stack network. A browser's list
(`cards_page.BROWSER_ROUTES`) is narrower, because the pages render here and a
browser reads only their media and fonts.

    memory = Reads("http://stack-memory-curator:8090", audience="marge")
    status, card = await memory.card("note-0b6e2d91aa")
    names = await memory.names()            # {"homer": "Homer", ...}
    kept = await memory.kept("2026/11/Q7uno.pdf")   # {"filename": ..., "size": ...}
    changes = await memory.history(limit=5)          # the dashboard's widget, the home
    status, mine = await memory.overview("me")       # the sections of "My memory"

    memory = Reads("http://stack-memory-curator:8090", vault=Path("/vault"))
    gone = await memory.removal("note-6e5d4c3b2a")   # Removal(who="marge", day="2026-11-03", ...)
    document = await memory.document_of(card)        # 72, the Paperless document it was filed from

Every read is for the audience of one request (`Who.audience`):

- a person's slug on their own phone;
- the shared folder's name on a household device;
- "" on the Mac's address only, which is the admin's view.

The memory answers a card outside the audience as missing
(`stack.cards.audience.readable`). Its history and text are never read for
another person. The page says only whose card it is (`owner`), from the
folder's name. Reads are made per request for that reason.

A memory that does not answer is not an error here. Each read then gives None,
and the page says that the memory does not answer.

Two reads do not go through the cards API, because only the memory's git history
knows the answer. Core reads it from its read-only mount of the memory's repository:

- who removed a card (`stack.cards.lookup.removal_of`);
- which document the archivist filed a card from (`stack.cards.lookup.document_of`).

A removal is told only when the removed file's folder is one the audience
reads, because git knows no audience.

This is the I/O edge of the pages and of the dashboard's activity widget. The
pages themselves are pure (`card_page.py`, `home.py`, `history.py`), and
`pages.py` joins the reads to them.
"""

from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

import httpx

import cards_page
from stack.cards.audience import audience_of, readable
from stack.cards.lookup import Removal, document_of, find_by_card_id, removal_of

__all__ = ["Reads"]

# The cards API's routes the pages read, one per method of `Reads` below.
# A route no method uses stays off it, so a page never asks for more than
# it shows.
PAGE_ROUTES = re.compile(r"^(card/.+|people|history|find|cards/[^/]+/versions"
                         r"|media/[\w./-]+\.json|overview/.+)$")
# A read of one card or a list waits this long; the history, git, longer.
TIMEOUT_SECS = 10
HISTORY_TIMEOUT_SECS = 30
# How many cards a search or a filter lists, and how many changes the home shows.
FOUND_LIMIT = 50
CHANGES_LIMIT = 20


class Reads:
    """The memory's cards API at `base`, read for the pages for `audience`,
    and the memory's repository at `vault` for who removed a card.
    `shared_bucket` is the shared folder's name, which every audience reads.

        status, card = await Reads(base, audience="homer").card("note-0b6e2d91aa")  # (200, {...})
        status, card = await Reads(base, audience="marge").card("note-0b6e2d91aa")  # (404, None)
    """

    def __init__(self, base: str, *, audience: str, vault: Path | None = None,
                 shared_bucket: str = "family"):
        self.base = base
        self.audience = audience
        self.vault = vault
        self.shared_bucket = shared_bucket
        # The people's names, read once: a card's page and its frame both
        # need them, and one `Reads` serves one request.
        self._names: asyncio.Future[dict[str, str]] | None = None

    def seen_by(self, person: str) -> Reads:
        """The same reads for the audience of one `person` (`homer`).

        For a page that is that person's on a device that reads more: the
        admin's "My memory" on the Mac's address, which reads every card,
        shows what the admin's own phone shows.

            Reads(base, audience="").seen_by("homer").audience   # 'homer'
        """
        return Reads(self.base, audience=person, vault=self.vault, shared_bucket=self.shared_bucket)

    async def card(self, ref: str) -> tuple[int | None, dict | None]:
        """The status the memory answers `card/<ref>` with for the audience,
        and the card; (None, None) when it does not answer."""
        status, body = await self._get(f"card/{quote(ref)}", self._for_audience())
        return status, (body if status == 200 else None)

    async def removal(self, card_id: str) -> Removal | None:
        """Who removed the card with `card_id` and when, from the memory's
        history; None for an id no card ever had, a text that is no card
        id, or no repository to read. Ask it only after the cards API
        found no card: a card written again after its removal is there.
        git runs in a worker thread, not on the loop."""
        if self.vault is None:
            return None
        removal = await asyncio.to_thread(removal_of, card_id, repo=self.vault)
        if removal is None:
            return None
        audience = audience_of(self.audience)
        if audience is not None and not readable(removal.path, audience,
                                                 shared_bucket=self.shared_bucket):
            return None
        return removal

    async def document_of(self, card: dict) -> int | None:
        """The Paperless document that the archivist filed `card` from (`stack.cards.lookup.document_of`).

        None for a card of another kind, and for one that a person wrote or
        moved. None also without a history to read. This is the one rule for a
        page of a document and for the link to it on the card's page. git runs
        in a worker thread, and only for a document's card.
        """
        if self.vault is None:
            return None
        fields = {**(card.get("meta") or {}), "type": card.get("type")}
        try:
            return await asyncio.to_thread(document_of, str(card.get("path") or ""), fields, repo=self.vault)
        except (OSError, subprocess.SubprocessError):
            # SAFETY: without the history nobody knows whose document it is.
            return None

    async def owner(self, card_id: str) -> str | None:
        """The person whose own folder holds the card with `card_id` when
        the audience may not read it (`homer`); None when no card has the
        id, the card is in a folder the audience reads, it is in the shared
        folder, or there is no repository to read. Ask it only after the
        cards API found no card. Only the folder's name leaves: no field of
        the card. The scan runs in a worker thread, not on the loop."""
        if self.vault is None:
            return None
        found = await asyncio.to_thread(find_by_card_id, card_id, root=self.vault)
        audience = audience_of(self.audience)
        bucket, _, rest = found.path.partition("/") if found else ("", "", "")
        if not rest or bucket == self.shared_bucket:
            return None
        if audience is None or readable(found.path, audience, shared_bucket=self.shared_bucket):
            return None
        return bucket.lower()

    async def names(self) -> dict[str, str]:
        """Each person's id and the name a reader knows them by, from the
        person cards the audience may read: `{"homer": "Homer"}` for
        `family/people/homer.md`, "Homer Simpson". Asked of the memory once
        per `Reads`, also when two parts of a page ask at the same time."""
        if self._names is None:
            self._names = asyncio.ensure_future(self._read_names())
        return dict(await self._names)

    async def _read_names(self) -> dict[str, str]:
        # SAFETY: a person card in someone's own folder is that person's
        # text; its name reaches only the audience that may read the card.
        _, body = await self._get("people", self._for_audience())
        names = {}
        for person in (body or {}).get("people", []):
            slug = str(person.get("path") or "").rsplit("/", 1)[-1].removesuffix(".md")
            title = str(person.get("title") or "").strip()
            if slug and title:
                names[slug.lower()] = title.split()[0]
        return names

    async def history(self, limit: int = CHANGES_LIMIT) -> dict | None:
        """What changed lately (`/history`) that the audience may see, None
        when the memory does not answer.

        It asks for one change more than `limit`, so a reader knows whether
        there is more.

            await memory.history(limit=5)   # {"changes": [...]}
        """
        params = {"limit": str(limit + 1), **self._for_audience()}
        status, body = await self._get("history", params, timeout=HISTORY_TIMEOUT_SECS)
        return body if status == 200 else None

    async def overview(self, view: str, part: int = 1) -> tuple[int | None, dict | None]:
        """The sections of the memory's page `view` for the audience
        (`/overview/<view>`, the memory stacklet's `overview/`), and the
        status the memory answers with: 404 for a view the audience may not
        see or that does not exist; (None, None) when it does not answer.
        `part` picks the part of a page of one list (`kind/note`), 404
        outside it.

            await memory.overview("me")              # (200, {"view": "me", "lists": [...], ...})
            await memory.overview("person/homer")    # the admin's view, on the Mac
        """
        query = {**self._for_audience(), **({"part": str(part)} if part != 1 else {})}
        status, body = await self._get(f"overview/{quote(view, safe='/')}", query)
        return status, (body if status == 200 else None)

    async def find(self, query: str, kind: str) -> list[dict] | None:
        """The cards a search and a type filter find, newest first when only
        a type is asked; None when the memory does not answer."""
        found = await self.search(query, kind)
        return found[0] if found is not None else None

    async def search(self, query: str, kind: str = "") -> tuple[list[dict], int] | None:
        """(the first `FOUND_LIMIT` cards found, how many the memory found
        in all) for a search and a type filter; None when the memory does
        not answer. The total says when there are more than the list holds.

            await memory.search("dentist")    # ([{"id": "note-...", ...}, ...], 3)
        """
        params = {k: v for k, v in {"q": query, "type": kind, "limit": str(FOUND_LIMIT),
                                    "sort": "" if query else "newest"}.items() if v}
        params.update(self._for_audience())
        status, body = await self._get("find", params)
        if status != 200:
            return None
        cards = (body or {}).get("cards", [])
        return cards, int((body or {}).get("total", len(cards)))

    async def lists(self) -> list[dict]:
        """The family's lists, each read whole for its items."""
        found = await self.find("", "list") or []
        cards = [await self.card(c["id"]) for c in found]
        return [card for _, card in cards if card]

    async def versions(self, card_id: str) -> list[dict] | None:
        """The card's versions, oldest first; None when the memory does not
        answer, has no such card, or the audience may not read it."""
        # SAFETY: the card store's history knows no audience, so the card
        # itself is read for the audience first.
        if self.audience and (await self.card(card_id))[0] != 200:
            return None
        status, body = await self._get(f"cards/{quote(card_id, safe='')}/versions",
                                       timeout=HISTORY_TIMEOUT_SECS)
        return (body or {}).get("versions", []) if status == 200 else None

    async def kept(self, path: str) -> dict | None:
        """What the media store knows of its file `path` (`2026/11/x.pdf`):
        the `.json` beside it, with the file's `filename`, `mime` and `size`
        (docs/memory-format.md, "Media"). None when the store has no such
        file, or no record of it, or the memory does not answer: a copy of
        the memory without its files shows no panel for it. A page asks it
        only for the files of a card the audience read, so it sends no
        audience: the store's audience check knows the files, not their
        records."""
        stem, dot, _ = path.rpartition(".")
        if not dot:
            return None
        status, body = await self._get(f"media/{stem}.json")
        return body if status == 200 and isinstance(body, dict) else None

    def _for_audience(self) -> dict[str, str]:
        """The query that narrows a read to the audience; none for the admin."""
        return {"audience": self.audience} if self.audience else {}

    async def _get(self, path: str, params: dict | None = None, *,
                   timeout: float = TIMEOUT_SECS) -> tuple[int | None, dict | None]:
        url = cards_page.upstream(path, params or {}, self.base, routes=PAGE_ROUTES)
        if url is None:
            return 404, None
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.get(url)
        except httpx.HTTPError:
            return None, None
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None
