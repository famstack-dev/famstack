"""Every address of the card pages, built in one place.

A card of the family memory has one address for its whole life, `/card/<card id>`.
Every link on its page leads to an address of this family: another card, the
card's history or full text, a stored file, the stylesheet. This module is the
only place that spells them. It takes the start from `access.CARD_PREFIX`,
which also decides who may read them.

    card_address("person-homer")             '/card/person-homer'
    card_address("homer/notes/grill.md")     '/card/homer/notes/grill.md'
    history_address("note-0b6e2d91aa")       '/card/note-0b6e2d91aa/history'
    text_address("note-4e1a9b7c2d")          '/card/note-4e1a9b7c2d/text'
    page_address("document-3f9a0c1b2d", 4)   '/card/document-3f9a0c1b2d/page/4'
    media_address("2026/11/Q7uno.pdf")       '/card/api/media/2026/11/Q7uno.pdf'
    asset_address("memory.css")              '/card/static/memory.css'
    paperless_page("http://mac.lan:42020", 72)
                                             'http://mac.lan:42020/documents/72/details'
    memory_page()                            '/memory'
    memory_page("person", "lisa")            '/memory/person/lisa'
    memory_page("tag", "jazz")               '/memory/tag/jazz'
    memory_search()                          '/memory/search'

One place spells them, because two builders of one address can quote it
differently. A stored file whose name holds an umlaut then has two addresses. A
test keeps the other modules from spelling an address.

There is no page at `/card` itself. A link in the chat (`/go/card/<card id>`)
or another card leads to a card's page. The memory's overview and its search
are not part of the card pages.

Every part of a path is quoted, because a browser must send back a space or
an umlaut in an id unchanged. A card named by its file's path
keeps its slashes. The server sends that address on to the card's id
(`pages.landing`).

One address outside the memory is made here too: a Paperless document's page,
from Paperless's public address of the moment. A document's card page links it
("Open in Paperless"). The resolver sends a `/go/docs` link without a card
there. Both import it from this module, because it imports neither the pages
nor the resolver.

The memory's pages (`/memory/...`) are spelled here too, because a card's page
links into them. `memory_home.addresses` builds its own from these functions.
The card pages cannot import `memory_home`, because it imports them.

Pure: strings in, strings out.
"""

from __future__ import annotations

from urllib.parse import quote, urlencode

from access import CARD_PREFIX, MEMORY_PREFIX

__all__ = ["card_address", "history_address", "text_address", "page_address", "picture_address", "media_address",
           "asset_address", "paperless_page", "memory_page", "memory_search"]


def card_address(ref: str) -> str:
    """The address of the card `ref` names.

    `ref` is a card id, or a card's file path when the caller knows only
    that (a link in a card's text, a link found by a Paperless number): the
    path keeps its slashes, and `pages.landing` sends it on to the card's id.

        >>> card_address("person-homer")
        '/card/person-homer'
        >>> card_address("family/documents/2026/10/duff-insurance-policy-p72.md")
        '/card/family/documents/2026/10/duff-insurance-policy-p72.md'
    """
    return f"{CARD_PREFIX}/{_path(ref)}"


def history_address(card_id: str) -> str:
    """Where a card's history is asked for when "History" opens.

        >>> history_address("note-0b6e2d91aa")
        '/card/note-0b6e2d91aa/history'
    """
    return f"{CARD_PREFIX}/{_part(card_id)}/history"


def text_address(card_id: str) -> str:
    """Where a note's full text is asked for when "Full text" opens.

        >>> text_address("note-4e1a9b7c2d")
        '/card/note-4e1a9b7c2d/text'
    """
    return f"{CARD_PREFIX}/{_part(card_id)}/text"


def page_address(card_id: str, number: int, words: str = "") -> str:
    """The page view of page `number` of a card's document, with `words` to mark.

        >>> page_address("document-3f9a0c1b2d", 4, "three months")
        '/card/document-3f9a0c1b2d/page/4?q=three+months'
    """
    page = f"{CARD_PREFIX}/{_part(card_id)}/page/{number}"
    return f"{page}?{urlencode({'q': words})}" if words else page


def picture_address(card_id: str, number: int, mark: str = "") -> str:
    """The picture that the page view shows. `mark` names the marked letters by their places.

        >>> picture_address("document-3f9a0c1b2d", 4, "812-838")
        '/card/document-3f9a0c1b2d/page/4/picture?mark=812-838'
    """
    picture = f"{page_address(card_id, number)}/picture"
    return f"{picture}?{urlencode({'mark': mark})}" if mark else picture


def media_address(path: str) -> str:
    """The address of the media store's file `path` (`2026/11/x.pdf`),
    read through the card pages' read routes.

        >>> media_address("2026/11/Q7uno.pdf")
        '/card/api/media/2026/11/Q7uno.pdf'
        >>> media_address("2026/11/Grüße.jpg")
        '/card/api/media/2026/11/Gr%C3%BC%C3%9Fe.jpg'
    """
    return f"{CARD_PREFIX}/api/media/{_path(path)}"


def asset_address(name: str) -> str:
    """The address of the pages' stylesheet or script.

        >>> asset_address("memory.js")
        '/card/static/memory.js'
    """
    return f"{CARD_PREFIX}/static/{_part(name)}"


def paperless_page(docs_base: str, doc_id: int | str) -> str:
    """The page of Paperless document `doc_id` at `docs_base`, Paperless's
    public address today; "" without one.

    The one place core spells a Paperless document's address. It is made
    when a page is shown or a link is tapped, never stored, so a document
    still opens after Paperless moves to another address.

        >>> paperless_page("http://mac.lan:42020/", 72)
        'http://mac.lan:42020/documents/72/details'
        >>> paperless_page("", 72)
        ''
    """
    if not docs_base:
        return ""
    return f"{docs_base.rstrip('/')}/documents/{doc_id}/details"


# ── The memory's pages ─────────────────────────────────────────────────────

def memory_page(kind: str = "", ref: str = "") -> str:
    """The memory's page of `kind` about `ref`; "My memory" without a kind.

        >>> memory_page()
        '/memory'
        >>> memory_page("topic", "topic-camping")
        '/memory/topic/topic-camping'
        >>> memory_page("documents")
        '/memory/documents'
    """
    if not kind:
        return MEMORY_PREFIX
    return f"{MEMORY_PREFIX}/{kind}" + (f"/{_part(ref)}" if ref else "")


def diary_month(month: str = "", entry: str = "") -> str:
    """The family diary's page of `month` (`2026-11`), or its newest month's
    with no month; `entry` (a card id) is the place on it.

        >>> diary_month("2026-11", "diary-2f8c6d0e7b")
        '/memory/diary/2026/11#diary-2f8c6d0e7b'
    """
    page = f"{memory_page('diary')}/{month[:4]}/{month[5:7]}" if month else memory_page("diary")
    return f"{page}#{_part(entry)}" if entry else page


def memory_search() -> str:
    """The memory's search.

        >>> memory_search()
        '/memory/search'
    """
    return f"{MEMORY_PREFIX}/search"


# ── Quoting ────────────────────────────────────────────────────────────────

def _path(path: str) -> str:
    """`path` with each of its parts quoted and its slashes kept."""
    return "/".join(_part(p) for p in path.split("/"))


def _part(part: str) -> str:
    return quote(part, safe="")
