"""The files of the lists, read from the card store for the people who ask.

    files = ListFiles(store, "family")
    homers = files.of(homer)          # every list that his audience may read
    fresh = files.again(homers[0])    # the same list as the last commit left it

A list outside the audience is never opened (`access.py`). A file that does not
parse as a list is left out, because a broken page must not stop the other lists.
"""

from __future__ import annotations

import re

from stack.lists import LISTS_DIR, ListError

from ..bearer import Who
from ..cards import CardStore
from .access import readable_lists
from .changes import Problem
from .matching import ListFile

__all__ = ["ListFiles"]

# A list's file: `<bucket>/lists/<slug>.md`. An archived month lies one folder deeper.
_LIST_PATH = re.compile(rf"^[^/]+/{LISTS_DIR}/[^/]+\.md$")


class ListFiles:
    """The list files in `store`. `shared_bucket` is the folder that everyone reads."""

    def __init__(self, store: CardStore, shared_bucket: str):
        self._store, self._shared_bucket = store, shared_bucket

    def of(self, who: Who) -> list[ListFile]:
        """Every list the audience may read, by path."""
        # SAFETY: the audience decides on the paths, because another person's list must never be opened.
        paths = readable_lists(who, filter(_LIST_PATH.match, self._store.paths()),
                               shared_bucket=self._shared_bucket)
        return [file for path in paths if (file := self._file(path))]

    def again(self, stale: ListFile) -> ListFile:
        """The list `stale` as it is now. Raises `Problem` when it is gone."""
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
