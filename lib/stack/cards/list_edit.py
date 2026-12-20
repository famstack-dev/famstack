"""The wording of a list change's commit: one source for the command, the route and the page.

A person's change to a list is committed as `chore(lists)`.
The subject names who did what. A long answer is counted instead.
The whole sentence then moves to the body.
The list command, the route and the card page share this wording.

    change_subject("marge", "Einkaufsliste", "added Joghurt to Einkaufsliste")
    # ("marge added Joghurt to Einkaufsliste", "")
    ticked("chore(lists): marge ticked off Bananas; Milk on Groceries")
    # ("marge", ["Bananas", "Milk"])

Pure: no I/O.
"""

from __future__ import annotations

import re

from .commits import commit_subject

# The commit grammar's prefix for a person's change to a list (`stack.cards.commits`).
KIND = "chore(lists)"
# A commit subject's length, as git and Forgejo show it without wrapping.
SUBJECT_MAX = 72
# The note an `add` appends when it moved items and was also given people
# or a date. It is for the reader of the answer. A commit subject stops
# before it (`_CLAUSE_END`).
KEPT_OWN = "--for and --due were given to new items only; an item already on the list keeps its own"

# An answer holds clauses. Items inside one are joined by a semicolon.
# Example: `moved A; B from Einkaufsliste to Wochenmarkt`.
# A clause ends only before a quoted item.
# It also ends before another verb, or before the note on --for and --due.
_CLAUSE_END = re.compile(rf"; (?=['\"]|moved |{re.escape(KEPT_OWN)})")
_MOVED = re.compile(r"^moved (?P<items>.+) from (?P<a>.+) to (?P<b>[^;]+)$")
_MOVED_IN = re.compile(r"^moved (?P<items>.+) to section (?P<section>.+) on (?P<list>[^;]+)$")
_TICKED = re.compile(rf"^{re.escape(KIND)}: (?P<who>\S+) ticked off (?P<items>.+) on [^;]+$")
_CHANGED = re.compile(r"^(?P<verb>added|ticked off|reopened|removed) (?P<items>.+) "
                      r"(?P<prep>to|on|from) (?P<list>[^;]+)$")


def change_subject(actor: str, path: str, said: str) -> tuple[str, str]:
    """`marge added Joghurt to Einkaufsliste`, short enough for a subject.

    A long sentence does not fit a subject. The title then counts the items
    instead of naming them. The whole sentence moves to the body. The
    history still says what changed and to which list.
    """
    title = f"{actor} {said}"
    if len(commit_subject(KIND, title)) <= SUBJECT_MAX:
        return title, ""
    return f"{actor} {_counted(said, path)}", said


def ticked(subject: str) -> tuple[str, list[str]] | None:
    """Who ticked which items, read from a tick's commit subject. Any other subject gives None."""
    if not (m := _TICKED.match(subject)):
        return None
    return m["who"], m["items"].split("; ")


def _counted(said: str, path: str) -> str:
    """The first clause of an answer with its items counted: `ticked off 3 items on Einkaufsliste`."""
    clause = _CLAUSE_END.split(said)[0]
    # Within a list first: " from " in an item's name would read as a move
    # to another list, while " to section " marks only a move within one.
    if m := _MOVED_IN.match(clause):
        return f"moved {_items(m['items'])} to section {m['section']} on {m['list']}"
    if m := _MOVED.match(clause):
        return f"moved {_items(m['items'])} from {m['a']} to {m['b']}"
    if m := _CHANGED.match(clause):
        return f"{m['verb']} {_items(m['items'])} {m['prep']} {m['list']}"
    return f"changed {path}"


def _items(names: str) -> str:
    """The items of an answer, joined by "; ", counted: `2 items`."""
    return count(len(names.split("; ")))


def count(n: int) -> str:
    """`1 item`, `3 items`."""
    return "1 item" if n == 1 else f"{n} items"
