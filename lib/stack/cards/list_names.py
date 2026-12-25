"""Which list a name in a list command means.

The memory's list command (`stack memory list`) takes a list's name in
its arguments. It is the list itself (`ns.slug`) or a list to move to
(`ns.to`). For some verbs the first item may name a list too. People and
agents say that name as they speak it, not as the list's slug:

    "Wochenmarkt-Liste"  ->  markt         (a list's title)
    "kühlschrank"        ->  kuhlschrank   (spelled as a slug)
    "einkauf"            ->  einkauf       (a slug stays)

`name_by_title` rewrites those arguments in place before the command runs.
`list_name` is the spelling alone. `new_list_slug` is the slug a new list gets.
A name is spelled with `stack.vault.slug`, the rule for every list title.
A list made from its name and one made from its title get the same slug.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from stack.vault import slug

if TYPE_CHECKING:
    from stack.lists import FamilyList

# What people put after a list's name when they say it.
_LIST_WORDS = re.compile(r"[\s-]*(liste|list)$", re.IGNORECASE)
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")


def list_name(name: str | None) -> str:
    """`name` spelled as a list slug (`kühlschrank` is `kuhlschrank`).

    A valid slug stays as it is. A name with no letter or digit stays as
    given, so the caller refuses it with the name the person typed.

    >>> list_name("kühlschrank")
    'kuhlschrank'
    >>> list_name("einkauf")
    'einkauf'
    >>> list_name("!!!")
    '!!!'
    """
    name = (name or "").strip()
    if not name or _SLUG.fullmatch(name):
        return name
    spelled = slug(name)
    # `slug` answers "document" for a name with no letter or digit.
    return name if spelled == "document" and "document" not in name.casefold() else spelled


def new_list_slug(name: str | None, title: str) -> str:
    """The slug of a new list: its name as `list_name` spells it, else its title's.

    >>> new_list_slug("", "Wochenmarkt")
    'wochenmarkt'
    """
    return list_name(name) or slug(title)


def name_by_title(ns, lists: list[tuple[str, FamilyList]]) -> None:
    """Replace a list named by its title ("Wochenmarkt", "Wochenmarkt-Liste")
    with its slug (`markt`), wherever the command `ns` names a list. A slug
    always wins. A name no title matches is spelled with `list_name`:
    always for `ns.slug`, which only names a list, and for `ns.to` and the
    first item only when the spelled name is a list, because they may be a
    section or an item."""
    slugs = {lst.slug for _, lst in lists}

    def slug_for(name: str | None) -> str | None:
        if not name or name in slugs:
            return None
        wanted = _LIST_WORDS.sub("", name.strip()).casefold()
        found = [lst.slug for _, lst in lists
                 if _LIST_WORDS.sub("", lst.title.strip()).casefold() == wanted]
        if len(found) == 1:
            return found[0]
        spelled = list_name(name)
        return spelled if spelled in slugs else None

    for attr in ("slug", "to"):
        if found := slug_for(getattr(ns, attr, None)):
            setattr(ns, attr, found)
    items = getattr(ns, "items", None)
    found = slug_for(items[0]) if items else None
    if found and len(items) > 1:
        ns.items = [found, *items[1:]]
    if getattr(ns, "slug", None):
        ns.slug = list_name(ns.slug)
