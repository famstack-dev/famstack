"""Logical link construction — the emitter half of the `/go` namespace.

A link a bot posts into a Matrix room is there forever: the timeline is
append-only, so whatever URL was in the message is the URL someone
clicks two years later. Point it straight at a service and it
dies the day the domain changes, the stack flips between port mode and
domain mode, or Paperless moves. Point it at `home.<domain>/go/docs/247`
and it re-resolves at click time.

That indirection has two halves, and they live apart on purpose:

  * this module builds the *logical path* (`/docs/247`) and joins it onto
    the configured `/go` base. It knows the shape of the namespace and
    nothing else.
  * `stacklets/core/tools-server/resolver.py` is the only place that
    knows what a logical path resolves *to*. Nothing here may duplicate
    that mapping.

So an emitter never concatenates a service URL. It asks for a logical
path, hands it the base it was given, and posts whatever comes back.
When the base is unset (core has not rendered `LINK_BASE_URL` yet) the
answer is the empty string, and callers fall back to their unlinked
view — a link that cannot resolve is worse than no link.

Stdlib only: the host CLI imports `lib/stack/` without third-party deps,
and the bot-runner mounts this same tree at `/app/stack`, so host and
containers build links from one implementation.
"""

from __future__ import annotations

from typing import Mapping
from urllib.parse import quote, urlencode

from .cards import card_id_from, card_id_of


# ── Logical paths ─────────────────────────────────────────────────────
#
# Kinds are explicit nouns — the path says whether "camping" is a topic
# or a person, so the resolver never has to guess. They come in two
# families, and which one a new kind belongs to is the whole design:
#
#   entities, addressed by NAME  — `topic`, `person`, `list`
#       A name a person could type, for something that has an identity
#       beyond any one file. A trailing leaf (`todo`) selects a
#       sub-page instead of the overview.
#
#   records, addressed by ID     — `docs`, `capture`, `diary`
#       One artefact, keyed by its card id (`stack.cards`): something
#       assigned once and never re-derived. Never by path: a path
#       encodes where a thing sat on the day the link was written, and
#       these things move.
#
#   any card, by its `card_id`   — `/card/<card_id>`
#       The id names its type (`note-7f3a9c21e4`, `list-markt`), but the
#       path still names its kind, as every other link does, so a gate
#       and a proxy match a prefix. A card that changed its id still
#       answers to the old one (`former_card_ids`). The two families
#       above stay readable for the links already posted.
#
# A link posted into chat is permanent, so the cost of putting a kind in
# the wrong family is paid forever. When in doubt, ask what changes when
# someone renames a topic or corrects a title.

def go_docs(doc_id: int | str) -> str:
    """`/docs/<id>` — a document, wherever it is filed right now.

    >>> go_docs(247)
    '/docs/247'
    """
    return f"/docs/{doc_id}"


def go_document(doc_id: int | str, card_id: str = "") -> str:
    """The link of a filed document: its card's, else `/docs/<id>`.

    A document whose card the memory wrote is linked like any card,
    `/card/<card_id>`. Without one (the memory is not set up, or the write
    failed) the Paperless number stands in: `/docs/<id>` lands on the card
    once it exists, else in Paperless.

    >>> go_document(247, "document-3f9a0c1b2d")
    '/card/document-3f9a0c1b2d'
    >>> go_document(247)
    '/docs/247'
    """
    return go_card({"card_id": card_id}) if card_id else go_docs(doc_id)


def go_document_page(card_id: str, page: int, words: str = "") -> str:
    """`/card/<card_id>/page/<n>?q=<words>`: one page of a filed document, with `words` marked.

    The page marks the words only when they stand on it.

    >>> go_document_page("document-3f9a0c1b2d", 47, "drei Monate")
    '/card/document-3f9a0c1b2d/page/47?q=drei+Monate'
    >>> go_document_page("document-3f9a0c1b2d", 47)
    '/card/document-3f9a0c1b2d/page/47'
    """
    page_path = f"{_record_path('card', card_id)}/page/{page}"
    return f"{page_path}?{urlencode({'q': words})}" if words else page_path


def go_topic(scope: str, leaf: str | None = None) -> str:
    """`/topic/<scope>` — a shared or personal topic page.

    `scope` is either a bare slug (`camping`, resolved under the shared
    bucket) or an explicit vault path (`family/camping`, `homer/gravel`).
    Both forms are passed through verbatim; the resolver takes either.

    >>> go_topic("family/camping", "todo")
    '/topic/family/camping/todo'
    >>> go_topic("camping")
    '/topic/camping'
    """
    return _entity_path("topic", scope, leaf)


def go_capture(capture_id: str) -> str:
    """`/capture/<id>` — one captured note, bookmark or memo.

    A record, so it is addressed by id and never by where it sits. Its
    vault path carries the bucket, the topic slug and the title slug,
    and each of those changes on its own under ordinary use: a capture
    re-scopes when a second person joins the room, a topic gets
    renamed, a title is rewritten by a correction. A path-keyed link
    would break for three reasons the resolver cannot repair, and break
    silently, which is worse than the service URLs it replaced.

    The id is the Matrix event id, assigned once and never rewritten.
    It starts with `$` and can carry `/` in older room versions, so it
    is percent-encoded into a single path segment.

    >>> go_capture("$abc123")
    '/capture/%24abc123'
    """
    return _record_path("capture", capture_id)


def go_diary(entry_id: str) -> str:
    """`/diary/<entry_id>`: one diary card, wherever it is filed now.

    A correction can move a card to another day, and the day is its
    folder; the entry id never changes.

    >>> go_diary("3f9a0c1b2d")
    '/diary/3f9a0c1b2d'
    """
    return _record_path("diary", entry_id)


def go_card(fields: Mapping[str, object]) -> str:
    """The link of a card, by the card id in its frontmatter, or "".

    `fields` is the card's frontmatter, or a search hit carrying the same
    fields. A card with its own `card_id` is `/card/<card_id>`, the link
    to any card (ADR-016). One that has none yet is linked by the id of its kind
    (`/capture/<id>`, `/diary/<id>`), and those links keep resolving. ""
    for a page with neither: a topic, a person, a hand-written page.

    >>> go_card({"type": "note", "card_id": "note-7f3a9c21e4", "capture_id": "$e1"})
    '/card/note-7f3a9c21e4'
    >>> go_card({"type": "diary", "entry_id": "3f9a0c1b2d"})
    '/diary/3f9a0c1b2d'
    >>> go_card({"type": "topic"})
    ''
    """
    if card_id := card_id_from(fields):
        return _record_path("card", card_id)
    card = card_id_of(fields)
    return _record_path(*card) if card else ""


def go_person(slug: str, leaf: str | None = None) -> str:
    """`/person/<slug>` — a person's page.

    >>> go_person("homer")
    '/person/homer'
    >>> go_person("homer", "todo")
    '/person/homer/todo'
    """
    return _entity_path("person", slug, leaf)


def go_list(slug: str) -> str:
    """`/list/<slug>` — one of the family's lists, by its name.

    >>> go_list("einkaufsliste")
    '/list/einkaufsliste'
    """
    return _entity_path("list", slug, None)


def go_page(repo_path: str, fields: Mapping[str, object] | None = None) -> str:
    """Logical link for a vault page, or "" when no stable route exists.

    Edit verbs answer with the page they touched. The reply carries this
    link so the family can open the page. `fields` is the
    page's frontmatter: a note, a bookmark or a diary card is linked by
    the card id it carries, never by its path. Topic, person and list
    pages are linked by the name their path holds. Anything else returns
    "" rather than a path-keyed link that breaks on the next rename.

    >>> go_page("homer/notes/2026/09/errands.md", {"capture_id": "$e1"})
    '/capture/%24e1'

    >>> go_page("family/lists/einkaufsliste.md")
    '/list/einkaufsliste'
    >>> go_page("family/camping/about.md")
    '/topic/family/camping'
    >>> go_page("homer/about.md")
    '/person/homer'
    >>> go_page("homer/notes/2026/09/errands.md")
    ''
    """
    if link := go_card(fields or {}):
        return link
    parts = [p for p in repo_path.strip("/").split("/") if p]
    if len(parts) < 2:
        return ""
    if parts[:2] == ["family", "lists"] and len(parts) == 3 and parts[2].endswith(".md"):
        return go_list(parts[2].removesuffix(".md"))
    if parts[-1] == "about.md":
        leaf = None
    else:
        return ""
    scope = "/".join(parts[:-1])
    if len(parts) == 2 and parts[0] != "family":
        return go_person(parts[0], leaf)
    return go_topic(scope, leaf)


def _record_path(kind: str, card_id: str) -> str:
    """`/<kind>/<id>`, the id percent-encoded into one path segment.

    A capture id is a Matrix event id: it starts with `$` and can carry
    `/` in older room versions.
    """
    return f"/{kind}/{quote(str(card_id), safe='')}"


def _entity_path(kind: str, scope: str, leaf: str | None) -> str:
    """Join `kind`, the scope segments, and an optional leaf into a path.

    Scopes arrive from vault paths and room bindings, which carry stray
    slashes often enough that stripping them here is cheaper than at
    every call site.
    """
    segments = [s for s in str(scope).strip("/").split("/") if s]
    if leaf:
        segments.append(leaf.strip("/"))
    return "/".join(["", kind, *segments])


# ── Public URL ────────────────────────────────────────────────────────

def public(logical: str, base: str) -> str:
    """Absolute, clickable form of a logical path.

    `base` is `LINK_BASE_URL` — core's mode-correct home URL with the
    `/go` prefix already on it. Empty base means the namespace is not
    reachable yet, so there is no honest link to post. An empty logical
    path (the page has no stable route) is no link
    either, not the bare namespace.

    >>> public(go_docs(247), "https://home.example.org/go")
    'https://home.example.org/go/docs/247'
    >>> public(go_docs(247), "")
    ''
    >>> public("", "https://home.example.org/go")
    ''
    """
    if not (base and logical):
        return ""
    return f"{base.rstrip('/')}{logical}"
