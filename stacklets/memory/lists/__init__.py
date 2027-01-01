"""The family's lists, read and changed for the people who ask: the one service behind `/lists`.

    lists = Lists(store, shared_bucket="family", sync=vault.sync_now)
    lists.show(homer, "groceries").open_items               # [<Milk>, <Bread>]
    outcome, pending = lists.change(homer, ChangeRequest("tick", list="groceries", items=("Milk",)))
    outcome.edits[0].said                                   # "ticked off Milk on Groceries"
    pending                                                 # [], the lists that Forgejo does not have yet

`homer` is a `Who`. The parts:

| Module | What it decides |
|---|---|
| `access.py` | which lists a person and their audience may read |
| `changes.py` | which list a name means, and what a change makes of its items |
| `matching.py` | which items a name means for a tick, an untick or a remove |
| `files.py` | reading the lists that the audience may read from the card store |
| `shape.py` | the JSON of a request, a list and an answer |
| this one | the commits and their one retry |
| `routes.py` | HTTP: who asks, the tokens, the refusals |

Nothing here runs without a request. The curator's container is the one place that
imports this package. A command and the agent send a request instead.
"""

from __future__ import annotations

from collections.abc import Callable

from stack import clock
from stack.cards.audience import SHARED_BUCKET
from stack.cards.list_edit import KIND, change_subject
from stack.lists import FamilyList

from ..bearer import Who
from ..cards import CardChanged, CardStore, Put
from .changes import ChangeRequest, Edit, Outcome, Problem, apply, list_named
from .files import ListFiles

__all__ = ["ChangeRequest", "Lists", "Problem"]


class Lists:
    """The lists of the memory in `store`.

    `sync` brings the clone up to Forgejo before each request, because a person can have
    edited a list there a moment ago. The store's own errors pass through (`cards.StoreError`).
    """

    def __init__(self, store: CardStore, *, shared_bucket: str = SHARED_BUCKET,
                 sync: Callable[[], object] | None = None):
        self._store, self._files = store, ListFiles(store, shared_bucket)
        self._sync = sync or store.sync

    def show(self, who: Who, name: str) -> FamilyList:
        """The list `name`. Raises `Problem` for one that the audience has not."""
        self._sync()
        return list_named(name, self._files.of(who)).list

    def change(self, who: Who, request: ChangeRequest) -> tuple[Outcome, list[str]]:
        """Make the change `request` as `who`: what it did, and the paths that Forgejo does not have yet.

        Each list gets its own commit.
        A list that changed since it was read is read again once. Raises `Problem`
        when it changed a second time, and for a request that cannot be made.
        """
        self._sync()
        today = clock.today().isoformat()  # the family's day: a tick after midnight belongs to the new one
        outcome = apply(request, self._files.of(who), today)
        pending = []
        for path in [edit.file.path for edit in outcome.edits]:
            outcome, waits = self._write(who, outcome, path, today)
            pending += [path] if waits else []
        return outcome, pending

    def _write(self, who: Who, outcome: Outcome, path: str, today: str) -> tuple[Outcome, bool]:
        """Commit the edit of the list at `path`: the outcome as it was written, and whether Forgejo lacks it."""
        for _attempt in range(2):
            edit = next((edit for edit in outcome.edits if edit.file.path == path and edit.changed), None)
            if edit is None:  # ticked already, also by someone else in between
                return outcome, False
            try:
                return outcome, self._commit(who, edit)
            except CardChanged:
                outcome = outcome.again(edit, self._files.again(edit.file), today)
        raise Problem(412, "changed", f"{path} changed twice while this change was made; try again")

    def _commit(self, who: Who, edit: Edit) -> bool:
        """Write `edit` as the person's commit. True while Forgejo does not have it yet."""
        title, body = change_subject(who.actor, edit.file.path, edit.said)
        return self._store.commit([Put(edit.file.path, edit.text, base=edit.file.version)], by=who.actor,
                                  kind=KIND, title=title, body=body).pending
