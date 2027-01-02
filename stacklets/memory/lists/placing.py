"""Where an add or a move puts items: the lists and the section that a request means.

    outcome = place(ChangeRequest("add", items=("Yogurt",)), lists, archives=files.archives)
    outcome.edits[0].said         # "added Yogurt to Groceries", on the list where it was last bought
    outcome = place(ChangeRequest("move", list="groceries", items=("Eggs",), to_list="market"), lists, ...)
    [edit.file.path for edit in outcome.edits]      # both lists of the move, the one that the items left first

An add opens a ticked item again when the name is its exact name or whole words of it
(`matching.bought`). Any other name gets a new line. The list and the section come from `stack.cards.list_add`.

A move takes the exact name only, because a part of a name would move the wrong item. `moving.py` makes the
edits of a move.

An add to a calendar is left to the command (`stack memory list`), which asks for its day.

Pure: no I/O of its own. The caller passes `archives`, which reads the archived months of some lists.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from stack.cards.list_add import plan_add, with_added
from stack.cards.list_pick import NotOneItem, section_named, section_of
from stack.lists import FamilyList

from .changes import Edit, Outcome, Reached, items_of, no_item
from .matching import ListFile, bought, match_every
from .moving import move_across, move_within
from .request import ChangeRequest, Problem, bad_request, list_and_names, list_named, on_calendar

__all__ = ["place"]

# The archived months of some lists, each with the path of its list.
Archives = Callable[[Sequence[ListFile]], list[tuple[str, FamilyList]]]


def place(request: ChangeRequest, lists: Sequence[ListFile], archives: Archives) -> Outcome:
    """What the add or the move `request` makes of `lists`. They are the ones that its audience may read.

    The request of the outcome names the list, because a second try must look for the items on the same one.
    Raises `Problem` for a request that cannot be made.
    """
    named, names = list_and_names(request, lists)
    if not names:
        raise bad_request("name at least one item")
    typed = bool(request.words)
    request = replace(request, items=tuple(names), words=(), list=named.list.slug if named else "")
    try:
        if request.action == "add":
            return _add(request, lists, named, archives)
        source = named or _holding(request, lists, typed=typed)
        return _move(request, lists, source) if isinstance(source, ListFile) else source
    except NotOneItem as e:  # a section or a list that is not there, in the words of the command
        raise bad_request(str(e)) from e


# ── Add ───────────────────────────────────────────────────────────────────

def _add(request: ChangeRequest, lists: Sequence[ListFile], named: ListFile | None, archives: Archives) -> Outcome:
    """Each item on the named list, or on the one where it was last bought."""
    files = [named] if named else [file for file in lists if not request.topic or request.topic in file.list.topics]
    by_path = {file.path: file for file in files}
    plan = plan_add(request.items, {path: file.list for path, file in by_path.items()}, archives(files),
                    named=named.path if named else "", section=request.section, topic=request.topic)
    if any(by_path[path].is_calendar for path in plan):
        raise on_calendar()
    edits = []
    for path, entries in plan.items():
        added = with_added(by_path[path].text, entries, path=path, bought=bought)
        edits.append(Edit(by_path[path], added.text, added.said, tuple(Reached(*each) for each in added.items)))
    return Outcome(request, tuple(edits))


# ── Move ──────────────────────────────────────────────────────────────────

def _move(request: ChangeRequest, lists: Sequence[ListFile], source: ListFile) -> Outcome:
    """The items of `source` to another list, or to a section of their own list."""
    request = replace(request, list=source.list.slug)
    target, section = _destination(request, source, lists)
    if target.path == source.path:
        return move_within(request, source, section)
    return move_across(request, source, target, section_of(target.list, section))


def _holding(request: ChangeRequest, lists: Sequence[ListFile], *, typed: bool) -> ListFile | Outcome:
    """The one list with the items, or the outcome that says which names are on none or on several.

    `typed` says that a person typed the words, and the first one could have been a list.
    """
    pool = items_of(lists)
    fits = {name: match_every(name, pool, "move") for name in request.items}
    first, *others = request.items
    if typed and others and not fits[first]:
        # A misspelt list reads as the first item. The lists to choose from say more than "no item".
        slugs = [file.list.slug for file in lists]
        raise Problem(404, "no_list", f"{first!r} names no list and no item. Lists: {', '.join(slugs) or '(none yet)'}",
                      lists=slugs)
    if missing := tuple(name for name, found in fits.items() if not found):
        return Outcome(request, not_found=missing, said=no_item(missing, None))
    holding = {name: {each.file.path: each.file for each in found} for name, found in fits.items()}
    if unclear := {name: fits[name] for name, files in holding.items() if len(files) > 1}:
        return Outcome(request, ambiguous=unclear)
    sources = {path: file for files in holding.values() for path, file in files.items()}
    if len(sources) > 1:
        raise bad_request(f"the items are on several lists ({', '.join(sorted(f.list.slug for f in sources.values()))}). "
                          "Move them one list at a time.")
    return next(iter(sources.values()))


def _destination(request: ChangeRequest, source: ListFile, lists: Sequence[ListFile]) -> tuple[ListFile, str]:
    """The list that the items go on, and the section asked for.

    `to_list` can also be a section of the source, because a model writes it there. It is matched against
    the sections that the list names. Otherwise a misspelt list would become a heading. A list of that name wins.
    """
    to, section = request.to_list, request.section
    if not to:
        return source, section
    try:
        return list_named(to, lists), section
    except Problem as e:
        if e.code != "no_list":
            raise
        title, sections = source.list.title, source.list.sections
        here = section_named(source.list, to)
        if not here:
            raise Problem(404, "no_list", f"--to {to!r} names no list and no section of {title}. Lists: "
                          f"{', '.join(e.lists or ())}. Sections of {title}: {'; '.join(sections) or '(none)'}",
                          lists=e.lists) from e
        if section and section_of(source.list, section) != here:
            raise bad_request(f"--to {to!r} and --section {section!r} name two sections of {title}; name one") from e
        return source, here
