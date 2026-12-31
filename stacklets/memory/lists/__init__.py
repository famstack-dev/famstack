"""The family's lists, read and changed for the people who ask: the one service behind `/lists`.

    lists = Lists(store, shared_bucket="family", sync=vault.sync_now)
    lists.show(homer, "groceries")
    # {"list": "groceries", "title": "Groceries", "sections": [{"section": "Dairy", "open": [...], ...}]}
    lists.change(homer, ChangeRequest("tick", list="groceries", items=("Milk",)))
    # {"action": "tick", "changes": [{"item": "Milk", "was": "open", "now": "ticked", ...}], ...}

`homer` is a `Who`. The parts:

| Module | What it decides |
|---|---|
| `access.py` | which lists a person and their audience may read |
| `changes.py` | which list and items a name means, and what a change makes of them |
| this one | reading the lists from the card store, the commits and their one retry |
| `routes.py` | HTTP: who asks, the tokens, the refusals |

Nothing here runs without a request. The curator's container is the one place that
imports this package. A command and the agent send a request instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from stack import clock
from stack.cards.audience import SHARED_BUCKET
from stack.cards.list_edit import KIND, change_subject
from stack.lists import LISTS_DIR, ListError

from ..bearer import Who
from ..cards import CardChanged, CardStore, Put
from .access import readable_lists
from .changes import ChangeRequest, Edit, ListFile, Outcome, Problem, apply, list_named

__all__ = ["ChangeRequest", "Lists", "Problem"]

# A list's file: `<bucket>/lists/<slug>.md`. An archived month lies one folder deeper.
_LIST_PATH = re.compile(rf"^[^/]+/{LISTS_DIR}/[^/]+\.md$")


class Lists:
    """The lists of the memory in `store`.

    `sync` brings the clone up to Forgejo before each request, because a person can have
    edited a list there a moment ago. The store's own errors pass through (`cards.StoreError`).
    """

    def __init__(self, store: CardStore, *, shared_bucket: str = SHARED_BUCKET,
                 sync: Callable[[], object] | None = None):
        self._store, self._shared_bucket = store, shared_bucket
        self._sync = sync or store.sync

    def show(self, who: Who, name: str) -> dict:
        """The list `name` as data. Raises `Problem` for one that the audience has not."""
        self._sync()
        return list_named(name, self._read(who)).view()

    def change(self, who: Who, request: ChangeRequest) -> dict:
        """Make the change `request` as `who` and answer what it did. Each list gets its own commit.

        A list that changed since it was read is read again once. Raises `Problem`
        when it changed a second time, and for a request that cannot be made.
        """
        self._sync()
        today = clock.today().isoformat()  # the family's day: a tick after midnight belongs to the new one
        outcome = apply(request, self._read(who), today)
        pending = []
        for path in [edit.file.path for edit in outcome.edits]:
            outcome, waits = self._write(who, outcome, path, today)
            pending += [path] if waits else []
        return outcome.answer(pending=pending)

    def _write(self, who: Who, outcome: Outcome, path: str, today: str) -> tuple[Outcome, bool]:
        """Commit the edit of the list at `path`: the outcome as it was written, and whether Forgejo lacks it."""
        for _attempt in range(2):
            edit = next((edit for edit in outcome.edits if edit.file.path == path and edit.changed), None)
            if edit is None:  # ticked already, also by someone else in between
                return outcome, False
            try:
                return outcome, self._commit(who, edit)
            except CardChanged:
                outcome = outcome.again(edit, self._read_again(edit.file), today)
        raise Problem(412, "changed", f"{path} changed twice while this change was made; try again")

    def _commit(self, who: Who, edit: Edit) -> bool:
        """Write `edit` as the person's commit. True while Forgejo does not have it yet."""
        title, body = change_subject(who.actor, edit.file.path, edit.said)
        return self._store.commit([Put(edit.file.path, edit.text, base=edit.file.version)], by=who.actor,
                                  kind=KIND, title=title, body=body).pending

    # ── Reading ──

    def _read(self, who: Who) -> list[ListFile]:
        """Every list the audience may read, by path. A file that is no list is left out."""
        # SAFETY: the audience decides on the paths, because another person's list must never be opened.
        paths = readable_lists(who, filter(_LIST_PATH.match, self._store.paths()),
                               shared_bucket=self._shared_bucket)
        return [file for path in paths if (file := self._file(path))]

    def _read_again(self, stale: ListFile) -> ListFile:
        fresh = self._file(stale.path)
        if fresh is None:
            raise Problem(404, "no_list", f"{stale.list.title} is no longer there")
        return fresh

    def _file(self, path: str) -> ListFile | None:
        """The list at `path` as the last commit left it, None for a file that is gone or no list."""
        held = self._store.read(path)
        try:
            return held and ListFile.of(path, held.text, held.version,
                                        shared=path.startswith(f"{self._shared_bucket}/"))
        except ListError:
            return None
