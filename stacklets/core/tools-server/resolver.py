"""Logical link resolution: stable entity paths to live addresses.

A link in a chat message stays there for years, and the page it names moves.
The message therefore carries a logical path, such as `home.<domain>/go/topic/camping`.
The resolver maps that path to the page's address when somebody opens the link.
A renamed topic, a new hosting mode or another address of Paperless breaks no link.

The path says the kind of thing it names (`docs`, `topic`, `person`), as the command line does.
The resolver never has to guess whether "camping" is a topic or a person.

Where each link lands:

    /go/capture/<event id>      the card's page        /card/<card id>
    /go/diary/<entry id>        the card's page        /card/<card id>
    /go/docs/<n>                the document's card,   /card/<card id>
                                else Paperless         <docs>/documents/<n>/details
    /go/card/<card id>/page/<n> the document's page    /card/<card id>/page/<n>
                                with the link's quote  ?q=<quote>
    /go/topic/diary             the diary's month      /memory/diary
                                page (the newest month)
    /go/topic/camping           the topic's page       /memory/topic/<card id>
    /go/topic/camping/todo      the list's page        /card/<card id>
                                either without a card  /memory
    /go/topic/homer/gravel      the topic's page       /memory/topic/<card id>
    /go/topic/homer/gravel/todo the list's page        /card/<card id>
    /go/person/homer[/todo]     the person's page      /memory/person/homer
    /go/list/<slug>             the list's page,       /card/<card id>
                                the family's first
    /go/card/<card id>          the card's page        /card/<card id>

The link of a card id needs no lookup, because the id is already the card's address.
The card's page decides which card the id names (`memory_ui.pages.open_card`).
A removed card then says the same at its link and at its own address.

A shared topic can exist without a card, for example as a list or as an entry of the ontology.
Its link opens the memory's first page.
A person's own topic without a card that the device may read is a 404, as an unknown topic is.
An id that a topic had before a rename opens the topic (`stack.cards.lookup.renamed_topic`).

A link by another id than the card's own needs a lookup to find the card.
Event ids, entry ids, Paperless numbers and the names of lists are such ids.
The lookup answers the card's id, and the link lands on the card in one redirect (`memory_ui.addresses.card_address`).
A card without an id lands on its file path, which the page sends on.

This module is the pure half: a logical path to a target.
The HTTP layer (`server.py`) passes in the lookups and the public address of Paperless, and sends the redirect.
The module does no I/O, therefore a test needs no server.
"""

from __future__ import annotations

from typing import Callable

from memory_ui.addresses import card_address as address, diary_month, memory_page, page_address, paperless_page
from stack.cards import CARD_ID_FIELDS, is_card_id
from stack.lists import LISTS_DIR
from stack.vault import TOPIC_CARD

# The Memories room's "Open the diary" link, posted into chat before the
# diary had pages of its own. The name stays the link's, because those
# messages still open. Only a lone name is the diary: `family/diary` and its
# todo leaf resolve as any shared topic does.
DIARY_TOPIC = "diary"

__all__ = ["build_redirect"]


def build_redirect(
    kind: str, rest: list[str], *,
    docs_base: str, shared_bucket: str,
    find_card: "Callable[[str, str], str | None] | None" = None,
    find_document: "Callable[[str], str | None] | None" = None,
    find_list: "Callable[[str], str | None] | None" = None,
    find_card_id: "Callable[[str], str | None] | None" = None,
    renamed_topic: "Callable[[str, str], str | None] | None" = None,
    quote: str = "",
) -> str | None:
    """Full redirect URL for a `/<prefix>/<kind>/<rest>` request, or None.

    `kind` is `docs`, `card`, `topic`, `person` or `list`.
    It can also be a card kind from `stack.cards` (`capture`, `diary`).
    `rest` is the remaining path segments.
    `docs_base` is the public address of Paperless, which the HTTP layer reads from its environment.
    None (a 404) answers an unknown kind and a shape that no entity has.
    It also answers a document id that is no number.

    Each lookup answers where the card is: its card id, or its file path when it has none.
    None means that no card answers, or none that the device may read.
    The HTTP layer injects the lookups, to keep the I/O out of here.
    Without its lookup, a link is a 404 and never a guess.

    - `find_card(kind, id)` finds a card by an id of its kind.
    - `find_document(n)` finds the card filed from the Paperless document `n`.
      Without one, the link lands on the document in Paperless.
    - `find_list(slug)` finds the list of that name, the family's or a person's own.
    - `find_card_id(path)` answers the card id of the card at a vault path.
      It finds a topic (`homer/gravel/topic.md`) and a topic's list.
    - `renamed_topic(bucket, slug)` answers the id that a renamed topic has now.

    `quote` is what a link to a document's page asks to mark. The page gets it as it is.

        >>> build_redirect("docs", ["72"], docs_base="http://mac.lan:42020",
        ...                shared_bucket="family", find_document=lambda n: "document-3f9a0c1b2d")
        '/card/document-3f9a0c1b2d'
        >>> build_redirect("docs", ["72"], docs_base="http://mac.lan:42020",
        ...                shared_bucket="family", find_document=lambda n: None)
        'http://mac.lan:42020/documents/72/details'
    """
    if kind == "docs":
        if len(rest) != 1 or not rest[0].isdigit():
            return None
        card = find_document(rest[0]) if find_document else None
        return address(card) if card else paperless_page(docs_base, rest[0]) or None
    if kind == "card":
        return _card_page(rest, quote)
    if kind == "list":
        path = find_list(rest[0]) if find_list and len(rest) == 1 and rest[0] else None
        return address(path) if path else None
    if kind in CARD_ID_FIELDS:
        if len(rest) != 1 or find_card is None:
            return None
        path = find_card(kind, rest[0])
        return address(path) if path else None
    if kind == "person":
        return _person_page(rest)
    if kind != "topic":
        return None
    if rest == [DIARY_TOPIC]:
        return diary_month()
    return _topic_page(rest, shared_bucket, find_card_id, renamed_topic)


# ── A card, or a page of its document ────────────────────────────────

def _card_page(segments: list[str], quote: str) -> str | None:
    """`/card/<card id>` → the card's page, `/card/<card id>/page/<n>` → that page of its document."""
    match segments:
        case [card_id] if is_card_id(card_id):
            return address(card_id)
        case [card_id, "page", number] if is_card_id(card_id) and number.isascii() and number.isdigit():
            return page_address(card_id, int(number), quote)
    return None


# ── The memory pages ────────────────────────────────────────────────

def _person_page(segments: list[str]) -> str | None:
    """`/person/<member>[/todo]` → the person's memory page.

    A person is a top-level bucket, so exactly one scope segment is valid.
    Their todos have no page of their own there; the link opens the
    person's page, which lists what is theirs.
    """
    scope, _ = _split_leaf(segments)
    if len(scope) != 1 or not scope[0]:
        return None
    return memory_page("person", scope[0])


def _topic_page(segments: list[str], shared_bucket: str,
                find_card_id: "Callable[[str], str | None] | None",
                renamed_topic: "Callable[[str, str], str | None] | None") -> str | None:
    """`/topic/[<bucket>/]<slug>[/todo]` → the topic's memory page, or its list's card page.

    A lone slug is a shared topic. A pair names the bucket: a person's own, or the shared one.
    A shared topic without a card opens the memory's first page.
    A person's own is None then, because the answer must not tell that the topic exists.
    """
    scope, page = _split_leaf(segments)
    if not 1 <= len(scope) <= 2:
        return None
    bucket, slug = (shared_bucket, scope[0]) if len(scope) == 1 else scope
    now = renamed_topic(bucket, slug) if renamed_topic else None
    for topic in filter(None, (slug, now)):
        path = f"{bucket}/{LISTS_DIR}/{topic}.md" if page == "todos" else f"{bucket}/{topic}/{TOPIC_CARD}"
        if card_id := find_card_id(path) if find_card_id else None:
            return address(card_id) if page == "todos" else memory_page("topic", card_id)
    return memory_page() if bucket == shared_bucket else None


# ── Details ──────────────────────────────────────────────────────────

# A trailing `todo`/`todos` segment points at the entity's task list instead of
# its overview page. Both spellings accepted — people type either.
_TODO_LEAVES = {"todo", "todos"}


def _split_leaf(segments: list[str]) -> tuple[list[str], str]:
    """Peel a `todo`/`todos` leaf off the path: returns (scope, page)."""
    if segments and segments[-1].lower() in _TODO_LEAVES:
        return segments[:-1], "todos"
    return segments, "about"
