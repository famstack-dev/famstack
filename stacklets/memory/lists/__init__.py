"""The family's lists, read and changed for the people who ask: the one service behind `/lists`.

    lists = Lists(store, shared_bucket="family", sync=vault.sync_now)
    lists.show(homer, "groceries").file.list.open_items     # [<Milk>, <Bread>]
    lists.show(homer, "groceries", history=14).history      # the ticks of 14 days, from the archive too
    outcome, pending = lists.change(homer, ChangeRequest("tick", list="groceries", items=("Milk",)))
    outcome.edits[0].said                                   # "ticked off Milk on Groceries"
    pending                                                 # [], the lists that Forgejo does not have yet

`homer` is a `Who`. The parts:

| Module | What it decides |
|---|---|
| `access.py` | which lists a person and their audience may read |
| `request.py` | what a request asks, which list it names, and the refusals |
| `matching.py` | which items a name means |
| `changes.py` | what a tick, an untick or a remove makes of the items |
| `placing.py` | on which list and in which section an add or a move puts the items |
| `moving.py` | what a move makes of its lists |
| `reads.py` | which list a read means, and which ticks belong to its history |
| `files.py` | reading the lists that the audience may read from the card store, and writing them |
| `shape.py` | the JSON of a change: the request and the answer |
| `read_shape.py` | the JSON of the lists in a read |
| this one | which edits are one commit, and the one retry |
| `routes.py` | HTTP: who asks, the tokens, the refusals |

Nothing here runs without a request. The curator's container is the one place that
imports this package. A command and the agent send a request instead.
"""

from __future__ import annotations

from collections.abc import Callable

from stack import clock
from stack.cards.audience import SHARED_BUCKET

from ..bearer import Who
from ..cards import CardChanged, CardStore, Sync
from .changes import ChangeRequest, Outcome, Problem, apply
from .files import ListFiles
from .placing import place
from .reads import Overview, Shown, list_to_read, ticked_in

__all__ = ["ChangeRequest", "Lists", "Problem"]


class Lists:
    """The lists of the memory in `store`.

    `sync` brings the clone up to Forgejo before each request, because a person can have
    edited a list there a moment ago. The store's own errors pass through (`cards.StoreError`).
    """

    def __init__(self, store: CardStore, *, shared_bucket: str = SHARED_BUCKET,
                 sync: Callable[[], Sync] | None = None):
        self._files = ListFiles(store, shared_bucket)
        self._sync = sync or store.sync

    def overview(self, who: Who) -> Overview:
        """Every list the audience may read."""
        sync = self._sync()
        return Overview(self._files.of(who), sync)

    def show(self, who: Who, name: str, *, history: int | None = None) -> Shown:
        """The list `name`, with the ticks of the last `history` days.

        Raises `Problem` for a list that the audience has not, and for the history of a calendar.
        """
        sync = self._sync()
        file = list_to_read(name, self._files.of(who), lambda slug: self._files.why_no_list(who, slug))
        if history is None:
            return Shown(file, sync)
        return Shown(file, sync, ticked_in(history, file, self._files.archives, clock.today()))

    def change(self, who: Who, request: ChangeRequest) -> tuple[Outcome, list[str]]:
        """Make the change `request` as `who`: what it did, and the paths that Forgejo does not have yet.

        Each list gets its own commit. A move is one commit of both its lists.
        A list that changed since it was read is read again once. Raises `Problem`
        when it changed a second time, and for a request that cannot be made.
        """
        self._sync()
        if request.action in ("add", "move"):
            return self._place(who, request)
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
                return outcome, self._files.write(who, [edit])
            except CardChanged:
                outcome = outcome.again(edit, self._files.again(edit.file), today)
        raise _changed_twice(path)

    def _place(self, who: Who, request: ChangeRequest, *, again: bool = False) -> tuple[Outcome, list[str]]:
        """Add or move the items of `request`: as `change` answers.

        After a change in between, the request runs `again` from the start for the names of that commit.
        A new item is on no list yet, and a move looks at two lists. Therefore every list is read once more.
        """
        outcome = place(request, self._files.of(who), self._files.archives)
        commits = [outcome.edits] if request.action == "move" else [(edit,) for edit in outcome.edits]
        pending: list[str] = []
        for edits in commits:
            paths = [edit.file.path for edit in edits]
            if not any(edit.changed for edit in edits):  # each item is there already
                continue
            try:
                pending += paths if self._files.write(who, edits) else []
            except CardChanged:
                if again:
                    raise _changed_twice(paths[0]) from None
                newer, waits = self._place(who, outcome.request.only(edits[0].names), again=True)
                outcome = outcome.replacing(edits, newer)
                pending += waits
        return outcome, pending


def _changed_twice(path: str) -> Problem:
    return Problem(412, "changed", f"{path} changed twice while this change was made; try again")
