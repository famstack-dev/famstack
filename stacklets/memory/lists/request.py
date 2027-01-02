"""What a caller asks of the lists: the request, the list that it names, and the refusals.

    request = ChangeRequest("add", words=("groceries", "Milk"))
    named, names = list_and_names(request, lists)      # <Groceries>, ["Milk"]
    raise bad_request("name at least one item")

`routes.py` turns a `Problem` into a problem document (RFC 9457). `changes.py` and `placing.py`
make the change.

Pure: no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from stack.cards.list_names import slug_named

from .matching import ListFile

__all__ = ["ChangeRequest", "Problem", "bad_request", "list_and_names", "list_named", "on_calendar"]

# The name of the family calendar for every caller, whatever its file is called here.
CALENDAR_NAME = "calendar"


# ── The request ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ChangeRequest:
    """What a caller asks for, in the fields of `POST /lists/changes`.

    `list` and `items` name the list and its items. `words` are what a person
    typed, in place of both: the first word can name the list. `every` is the
    field `all`: each name means every item it fits, and no name means the whole
    list. `excepted` is the field `except`: the items that stay as they are then.

    `ids` are the handles of the items (`stack.list_items.item_id`), in place of their names. They go with `list`.

    `section` is where an add or a move puts the items. `topic` narrows the lists of an add
    that names none. `to_list` is the other list of a move.
    """

    action: str
    list: str = ""
    items: tuple[str, ...] = ()
    words: tuple[str, ...] = ()
    every: bool = False
    excepted: tuple[str, ...] = ()
    section: str = ""
    topic: str = ""
    to_list: str = ""
    ids: tuple[str, ...] = ()

    def only(self, names: tuple[str, ...]) -> ChangeRequest:
        """The same request for the items `names` alone."""
        return replace(self, items=names)


# ── The refusals ──────────────────────────────────────────────────────────

class Problem(Exception):
    """A request that is refused: its HTTP `status`, a `code` for programs and a sentence for a person.

    `lists` are the names of the lists to choose from, for a name that fits none.
    `items` are the names of the items that the refusal is about.
    """

    def __init__(self, status: int, code: str, detail: str, *, lists: Sequence[str] | None = None,
                 items: Sequence[str] | None = None):
        super().__init__(detail)
        self.status, self.code, self.lists, self.items = status, code, lists, items


def bad_request(detail: str) -> Problem:
    """The refusal of a request that does not fit, with `detail` as its sentence."""
    return Problem(422, "bad_request", detail)


def on_calendar(dates: Sequence[str] | None = None) -> Problem:
    """The refusal of a change that the command makes. `dates` are the names on a calendar when no list is named."""
    return Problem(422, "on_calendar", "the command changes the calendar: stack memory list", items=dates)


# ── The list that a name means ────────────────────────────────────────────

def list_named(name: str, lists: Sequence[ListFile]) -> ListFile:
    """The list that `name` means: a slug, a title, a slug's spelling, or `calendar`.

    `calendar` is the family's calendar, unless a list really has that name.
    Raises `Problem` for a name of no list, with the names to choose from. It
    does so too for a name that two folders hold.
    """
    slug = slug_named(name, [(file.path, file.list) for file in lists])
    if not slug and name.casefold() == CALENDAR_NAME:
        found = [file for file in lists if file.shared and file.is_calendar][:1]
    else:
        found = [file for file in lists if file.list.slug == slug]
    if not found:
        slugs = [file.list.slug for file in lists]
        raise Problem(404, "no_list", f"no list {name!r}. Lists: {', '.join(slugs) or '(none yet)'}", lists=slugs)
    if len(found) > 1:
        raise bad_request(f"{slug!r} is a list in several buckets: {', '.join(file.path for file in found)}")
    return found[0]


def list_and_names(request: ChangeRequest, lists: Sequence[ListFile]) -> tuple[ListFile | None, list[str]]:
    """The list that the request names, None for any list. Then the names of its items, each once."""
    name, names = request.list, list(dict.fromkeys(request.words or request.items))
    if names and request.words and _is_a_list(names, lists, every=request.every):
        name = names.pop(0)
    return (list_named(name, lists) if name else None), names


def _is_a_list(typed: list[str], lists: Sequence[ListFile], *, every: bool) -> bool:
    """Whether the first of the `typed` words names a list.

    `calendar` and a slug always do. A title does when an item follows or with `all`.
    Otherwise a single word such as "Pharmacy" can be an item too.
    """
    first = typed[0]
    return first.casefold() == CALENDAR_NAME or any(file.list.slug == first for file in lists) \
        or ((every or len(typed) > 1) and bool(slug_named(first, [(file.path, file.list) for file in lists])))
