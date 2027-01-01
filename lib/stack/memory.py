"""The memory's API, as every part of the stack outside the curator calls it.

The memory stacklet's curator holds the memory's clone and is the memory's
only writer (ADR-019). Every other part reads and writes through the
curator's HTTP API with this one client. These are the archivist and
memory's own code on the host and in the bot runner:

    memory = MemoryAPI.from_host(config)              # a host command's config
    memory = MemoryAPI.from_hook(ctx)                 # one of memory's hooks or migrations
    memory = MemoryAPI.from_container()               # code in the bot runner
    camping = memory.file("family/lists/camping.md")  # File, or None
    memory.files("family/lists")        # every File under the directory, by path
    memory.paths("marge/notes")         # only their paths, sorted
    memory.filed_from("$grill", under="marge/notes")   # the note filed from that message, or None
    written = memory.commit([put(camping.path, new_text, base=camping.version)],
                            by="marge", kind="chore(lists)", title="marge changed Camping")
    written.commit, written.pending

    memory.sync()                       # the curator pulls Forgejo now: an edit made there
    memory.change_list({"action": "tick", "items": ["Milk"]}, by="homer")["said"]
    memory.show_list("groceries", history=14)["history"]   # the ticks of 14 days, from the archive too
    memory.card("person-bart")          # (the card as the editor shows it, its version)
    memory.edit("person-bart", {"description": "Rides a skateboard."}, version=v, by="marge")
    memory.versions("note-3f2a1b9c0d")  # its id now, its path, every version, oldest first

Every commit is by the person a change is for (`by`, its author) and goes
through a bot's account (`via`, its committer, ADR-015): `memory-bot`
unless the caller names its own, as the archivist does.

From the host it reaches the curator through core's card door on this Mac
(`[core] cards_port`, 42002 unless stack.toml names another). It sends the
card write token from the instance's secrets. In a container it reaches the
curator at `stack-memory-curator:8090` on the stack network. The token then
comes from the environment.

What the curator refuses raises `Refused`, whose text is the curator's own
sentence. Its `reason` is one word for code (`changed`, `refused`,
`missing`, `unauthorised`, ...). Its `paths` are the files that moved, and
its `errors` the fields a card change got wrong. No answer at all raises
`CuratorDown`, which says what to start. This module uses the standard
library and the framework's JSON client only, because the host CLI imports
it.

A caller that tells a person why a change was not written words a code, not
the curator's sentence. That sentence is English and may carry paths or
git's output:

    try:
        memory.commit(...)
    except (Refused, CuratorDown) as e:
        log(e)                        # the curator's own words
        code = why_not_written(e)     # 'changed', 'unreachable', ... or 'unknown'

It lives in the framework because more than one stacklet calls the curator.
`stack.forgejo` lives there for the same reason. No stacklet imports
another's code (ADR-019 §2).
"""

from __future__ import annotations

import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from urllib.parse import quote

from stack.http_json import Answer, JsonClient, Unreachable
from stack.own_service import own_service_url

# Core's door to the card browser and the memory's API: published on this
# Mac only (stacklets/core/docker-compose.yml, `127.0.0.1:42002`).
CARDS_PORT = 42002
CURATOR_URL = "http://stack-memory-curator:8090"
TOKEN_SECRET = "memory__CARDS_WRITE_TOKEN"

# A commit answers after it has written its cards and pushed them. A migration
# commits thousands of lines in one request (6 s on an idle Mac), and a loaded
# Mac takes several times that, so it waits longer than a read does.
COMMIT_TIMEOUT_S = 300.0
# The memory's own account in Forgejo, the committer when a caller names none.
MEMORY_BOT = "memory-bot"


@dataclass(frozen=True)
class File:
    """A file of the memory as the curator's clone has it, and its version."""

    path: str
    text: str
    version: str


@dataclass(frozen=True)
class Written:
    """What a write did: its commit ("" when nothing changed), and whether
    it still waits for Forgejo."""

    commit: str
    pending: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.commit)


@dataclass(frozen=True)
class CardVersions:
    """A card's history: the id it carries now (a former id finds it too),
    where it is, and every version of it as JSON, oldest first
    (`stack.cards.history.Version.from_json` reads one)."""

    card_id: str
    path: str
    versions: tuple[dict, ...]


@dataclass(frozen=True)
class Synced:
    """How the curator's clone stands against Forgejo: `state` ("ok",
    "unreachable", "refused", "diverged", "missing", or "unknown" before the
    curator's first cycle), what git said, the commits that wait, and, after
    a sync, the commit the clone stands at."""

    state: str
    detail: str = ""
    waiting: tuple[dict, ...] = ()
    head: str = ""


class Refused(Exception):
    """The curator answered, and did not do what was asked.

    `items` are the names in a change of the lists that are dates (`on_calendar`).
    """

    def __init__(self, status: int, reason: str, detail: str, *, paths: tuple[str, ...] = (),
                 errors: tuple[dict, ...] = (), items: tuple[str, ...] = ()):
        self.status, self.reason, self.paths, self.errors, self.items = status, reason, paths, errors, items
        super().__init__(detail)


class CuratorDown(Exception):
    """No answer from the curator, or from core's door to it."""


# ── Why a change was not written ──
# The reasons a person can be told, each a code every surface words in its
# own language: the card changed meanwhile, a card field was wrong, the
# curator refused the change, the memory has no clone yet, nobody answered.
NOT_WRITTEN = ("changed", "invalid", "refused", "missing", "unreachable")
# Any other answer: a fault of the stack itself (a malformed request, a git
# failure, a missing token) that the person cannot act on.
UNKNOWN = "unknown"


def why_not_written(e: Refused | CuratorDown) -> str:
    """The code for why the memory did not write a change: one of
    `NOT_WRITTEN`, else `UNKNOWN`. Never the curator's sentence."""
    if isinstance(e, CuratorDown):
        return "unreachable"
    return e.reason if e.reason in NOT_WRITTEN else UNKNOWN


def put(path: str, text: str, *, base: str) -> dict:
    """A change that writes `text` at `path`, made from the file at `base`
    ("" for a file that must not exist yet)."""
    return {"path": path, "text": text, "base": base}


def remove(path: str, *, base: str) -> dict:
    """A change that removes the file at `path`, read at `base`."""
    return {"path": path, "remove": True, "base": base}


class MemoryAPI:
    """The curator's API at `base_url`, with the card write `token`."""

    def __init__(self, base_url: str, *, token: str, where: str):
        self._http = JsonClient(base_url, token=token)
        self.token = token
        self._where = where

    @classmethod
    def from_host(cls, config: Mapping) -> MemoryAPI:
        """The API through core's card door on this Mac, as a host command,
        hook or migration reaches it."""
        core = ((config or {}).get("stack") or {}).get("core") or {}
        token = ((config or {}).get("secrets") or {}).get(TOKEN_SECRET, "")
        return cls(f"{own_service_url(core.get('cards_port') or CARDS_PORT)}/cards/api",
                   token=token, where="core's card door on this Mac (`stack up core`)")

    @classmethod
    def from_hook(cls, ctx) -> MemoryAPI:
        """The API through core's card door, as one of memory's hooks or
        migrations on this Mac reaches it: stack.toml and the token from
        the hook context (`ctx.stack`, `ctx.secret`)."""
        return cls.from_host({"stack": ctx.stack.config,
                              "secrets": {TOKEN_SECRET: ctx.secret("CARDS_WRITE_TOKEN") or ""}})

    @classmethod
    def from_container(cls, environ: Mapping[str, str] = os.environ) -> MemoryAPI:
        """The API on the stack network, as code in the bot runner reaches it."""
        return cls(environ.get("MEMORY_API_URL") or CURATOR_URL,
                   token=environ.get("CARDS_WRITE_TOKEN", ""),
                   where="the memory's curator (`stack up memory`)")

    # ── Files and commits ──

    def file(self, path: str) -> File | None:
        """`path` as the curator's clone has it, None when it is not there."""
        answer = self._ask("GET", f"/files/{quote(path)}")
        if answer.status == 404:
            return None
        body = self._ok(answer)
        return File(body["path"], body["text"], body["version"])

    def files(self, under: str) -> list[File]:
        """Every file under the directory `under`, at any depth, by path, as
        the curator's clone has it; none when there is no such directory."""
        body = self._ok(self._ask("GET", f"/tree/{quote(under)}"))
        return [File(f["path"], f["text"], f["version"]) for f in body["files"]]

    def filed_from(self, source_id: str, *, under: str) -> File | None:
        """The note filed from the message `source_id`, under the directory
        `under` at any depth, as the curator's clone has it; None when none was.

        A capture is found again by the messages it was filed from: a
        source of role `original` in a note's sidecar, or the `capture_id`
        of a note with no sidecar. A reply's id finds nothing.

            memory.filed_from("$grill", under="marge/notes").path
            # 'marge/notes/2025/11/grill-charcoal-0c401e.md'
        """
        answer = self._ask("GET", f"/filed-from/{quote(source_id, safe='')}/{quote(under)}")
        if answer.status == 404:
            return None
        body = self._ok(answer)
        return File(body["path"], body["text"], body["version"])

    def paths(self, under: str = "") -> list[str]:
        """The path of every file under the directory `under`, at any depth,
        or of every file of the memory with no `under`, sorted."""
        return list(self._ok(self._ask("GET", f"/paths/{quote(under)}" if under else "/paths"))["paths"])

    def commit(self, changes: list[dict], *, by: str, kind: str, title: str, body: str = "",
               trailers: Mapping[str, str] | None = None, via: str = MEMORY_BOT) -> Written:
        """Write `changes` (`put`, `remove`) as one commit by `by`, through the
        bot `via`; pushed to Forgejo before it returns, or pending."""
        answer = self._ask("POST", "/commits", {
            "kind": kind, "title": title, "body": body, "trailers": dict(trailers or {}),
            "by": by, "via": via, "changes": changes}, timeout=COMMIT_TIMEOUT_S)
        sent = self._ok(answer)
        return Written(sent["commit"], bool(sent["pending"]))

    def sync(self) -> Synced:
        """Ask the curator to pull Forgejo and push what waits, now."""
        return _synced(self._ok(self._ask("POST", "/sync", {})))

    def pending(self) -> Synced:
        """What waits for Forgejo, and how the curator's last cycle went."""
        return _synced(self._ok(self._ask("GET", "/pending")))

    def versions(self, card_id: str) -> CardVersions:
        """The card's history; `Refused` with status 404 when no card has the id."""
        body = self._ok(self._ask("GET", f"/cards/{quote(card_id, safe='')}/versions"))
        return CardVersions(body["card_id"], body["path"], tuple(body["versions"]))

    # ── One card's fields, through the card editor ──

    def card(self, card_id: str) -> tuple[dict, str]:
        """The card as the editor shows it (`card_id`, `path`, `fields`,
        `body`, `rendered`) and its version, to change it on."""
        answer = self._ask("GET", f"/cards/{quote(card_id, safe='')}")
        return self._ok(answer), answer.headers.get("etag", "")

    def edit(self, card_id: str, fields: Mapping[str, object], *, version: str, by: str) -> dict:
        """Change the card's `fields` (a merge patch, RFC 7396) as `by`, on
        the `version` it was read at; the card as it is now."""
        answer = self._ask("PATCH", f"/cards/{quote(card_id, safe='')}", {"fields": dict(fields)},
                           headers={"Content-Type": "application/merge-patch+json",
                                    "If-Match": version, "Famstack-Actor": by})
        return self._ok(answer)

    def items(self, card_id: str, change: Mapping[str, object], *, version: str, by: str) -> dict:
        """Tick, untick, rename or add one item of a list as `by`.

        `change` is `{"op", "index", "text", "to", "section"}` (`stacklets/memory/list_edit.py`),
        made on `version`. The answer is the list as it is now."""
        answer = self._ask("POST", f"/cards/{quote(card_id, safe='')}/items", dict(change),
                           headers={"If-Match": version, "Famstack-Actor": by})
        return self._ok(answer)

    # ── The family's lists ──
    #
    # `audience` names the people who will see the answer. None is the admin, who sees every
    # list. The JSON is the one of the curator's routes (`stacklets/memory/lists/routes.py`).
    # Each call raises `Refused` with the API's `code` as its `reason`.

    def lists(self, *, audience: Collection[str] | None = None) -> dict:
        """Every list, with the names of its open items."""
        return self._ok(self._ask("GET", "/lists", headers=_seen_by(audience)))

    def show_list(self, name: str, *, history: int | None = None, audience: Collection[str] | None = None) -> dict:
        """The list `name`. `history` adds what was ticked in that many days."""
        days = "" if history is None else f"?history={history}"
        return self._ok(self._ask("GET", f"/lists/{quote(name, safe='')}{days}", headers=_seen_by(audience)))

    def change_list(self, change: Mapping[str, object], *, by: str,
                    audience: Collection[str] | None = None) -> dict:
        """Change items of the family's lists as `by`, and answer what that did.

        `change` and the answer are those of `POST /lists/changes`.

            memory.change_list({"action": "tick", "list": "groceries", "items": ["Milk"]},
                               by="homer", audience=["homer", "marge"])["said"]
            # "ticked off Milk on Groceries"
        """
        return self._ok(self._ask("POST", "/lists/changes", dict(change),
                                  headers={"Famstack-Actor": by, **_seen_by(audience)}, timeout=COMMIT_TIMEOUT_S))

    # ── Asking ──

    def _ask(self, method: str, path: str, body: object = None, *,
             headers: dict[str, str] | None = None, timeout: float | None = None) -> Answer:
        try:
            return self._http.request(method, path, body, headers=headers, timeout=timeout)
        except Unreachable as e:
            raise CuratorDown(f"{self._where} does not answer ({e.reason})") from e

    def _ok(self, answer: Answer) -> dict:
        if answer.ok:
            return answer.body
        if answer.status == 401 and not self.token:
            raise Refused(401, "unauthorised", "there is no card write token here yet: "
                                               "`stack up memory` makes it")
        raise Refused(answer.status, str(answer.body.get("reason") or answer.body.get("code") or ""), answer.detail,
                      paths=tuple(answer.body.get("paths") or ()),
                      errors=tuple(answer.body.get("errors") or ()),
                      items=tuple(answer.body.get("items") or ()))


def _seen_by(audience: Collection[str] | None) -> dict[str, str]:
    """The header that names the people who will see the answer, none for the admin."""
    # SAFETY: an empty audience is sent too, because a request without one is the admin's.
    return {} if audience is None else {"Famstack-Audience": ",".join(sorted(audience))}


def _synced(body: dict) -> Synced:
    return Synced(str(body.get("state") or "unknown"), str(body.get("detail") or ""),
                  tuple(body.get("commits") or ()), str(body.get("head") or ""))
