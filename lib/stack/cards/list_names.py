"""Which list a name in a list command means.

The memory's list command (`stack memory list`) takes a list's name in
its arguments. These are the list itself (`ns.slug`) and a list to move to
(`ns.to`). For some verbs the first item may name a list too. People and
agents say that name as they speak it, not as the list's slug:

    "Wochenmarkt-Liste"  ->  markt         (a list's title)
    "kühlschrank"        ->  kuhlschrank   (spelled as a slug)
    "einkauf"            ->  einkauf       (a slug stays)

`name_by_title` rewrites those arguments in place before the command runs.
`slug_named` is the rule for one name, which the curator's lists API uses too.
`list_name` is the spelling alone, which `create` uses for a new list.
A name is spelled with `stack.vault.slug`, because every list title follows
that rule. A list made from its name and one made from its title get the same slug.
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


def slug_named(name: str | None, lists: list[tuple[str, FamilyList]]) -> str:
    """The slug of the one list that `name` means, "" for none.

    A slug always wins, then a title, then the name spelled as a slug.

        slug_named("Wochenmarkt-Liste", lists)    # "markt"
    """
    slugs = {lst.slug for _, lst in lists}
    if not name or name in slugs:
        return name or ""
    wanted = _LIST_WORDS.sub("", name.strip()).casefold()
    found = [lst.slug for _, lst in lists
             if _LIST_WORDS.sub("", lst.title.strip()).casefold() == wanted]
    if len(found) == 1:
        return found[0]
    spelled = list_name(name)
    return spelled if spelled in slugs else ""


def name_by_title(ns, lists: list[tuple[str, FamilyList]]) -> None:
    """Replace a list named by its title ("Wochenmarkt", "Wochenmarkt-Liste")
    with its slug (`markt`), wherever the command `ns` names a list. A slug
    always wins. A name no title matches is spelled with `list_name`.
    `ns.slug` always is, because it only names a list. `ns.to` and the
    first item are only when the spelled name is a list, because they may
    be a section or an item. A single item names a list only with `--all`
    (`tick Wochenmarkt --all`)."""
    for attr in ("slug", "to"):
        if found := slug_named(getattr(ns, attr, None), lists):
            setattr(ns, attr, found)
    items = getattr(ns, "items", None)
    found = slug_named(items[0], lists) if items else ""
    if found and (len(items) > 1 or getattr(ns, "all", False)):
        ns.items = [found, *items[1:]]
    if getattr(ns, "slug", None):
        ns.slug = list_name(ns.slug)
