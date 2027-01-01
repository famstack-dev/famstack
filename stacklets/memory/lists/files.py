"""The files of the lists in the card store, read for the people who ask and written in their name.

    files = ListFiles(store, "family")
    homers = files.of(homer)          # every list that his audience may read
    fresh = files.again(homers[0])    # the same list as the last commit left it
    files.archives(homers)            # [("family/lists/groceries.md", <Groceries, 2026-10>), ...]
    files.write(homer, edits)         # one commit by Homer

A list outside the audience is never opened (`access.py`). A file that does not
parse as a list is left out, because a broken page must not stop the other lists.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from stack.cards.list_edit import KIND, change_subject
from stack.lists import ARCHIVE_DIR, LISTS_DIR, FamilyList, ListError

from ..bearer import Who
from ..cards import CardStore, File, Put
from .access import readable_lists
from .changes import Edit, Problem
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
        return [file for path in self._readable(who) if (file := self._file(path))]

    def why_no_list(self, who: Who, slug: str) -> str:
        """Why the file with the name `slug` does not parse as a list. "" when the audience has no such file."""
        for path in self._readable(who):
            if path.endswith(f"/{slug}.md") and (held := self._store.read(path)):
                try:
                    self._parsed(held)
                except ListError as e:
                    return str(e)
        return ""

    def again(self, stale: ListFile) -> ListFile:
        """The list `stale` as it is now. Raises `Problem` when it is gone."""
        fresh = self._file(stale.path)
        if fresh is None:
            raise Problem(404, "no_list", f"{stale.list.title} is no longer there")
        return fresh

    def archives(self, files: Sequence[ListFile]) -> list[tuple[str, FamilyList]]:
        """Every archived month of `files`, each with the path of its list.

        Whoever may read a list may read its archive too, because both lie in the same folder.
        """
        return [(file.path, month.list) for file in files
                for held in self._store.files(f"{file.path.rsplit('/', 1)[0]}/{ARCHIVE_DIR}/{file.list.slug}")
                if (month := self._read(held))]

    def write(self, who: Who, edits: Sequence[Edit]) -> bool:
        """Write `edits` as one commit of the person. True while Forgejo does not have it yet.

        Each file goes with the version it was read at, also one that does not change. The store then raises
        `CardChanged` when a list changed in between. The first edit has the sentence for the commit's subject.
        """
        first = edits[0]
        title, body = change_subject(who.actor, first.file.path, first.said)
        return self._store.commit([Put(edit.file.path, edit.text, base=edit.file.version) for edit in edits],
                                  by=who.actor, kind=KIND, title=title, body=body).pending

    def _readable(self, who: Who) -> list[str]:
        """The paths of the lists the audience may read."""
        # SAFETY: the audience decides on the paths, because another person's list must never be opened.
        return readable_lists(who, filter(_LIST_PATH.match, self._store.paths()), shared_bucket=self._shared_bucket)

    def _file(self, path: str) -> ListFile | None:
        """The list at `path` as the last commit left it, None for a file that is gone or no list."""
        held = self._store.read(path)
        return held and self._read(held)

    def _read(self, held: File) -> ListFile | None:
        """What the file says, None for one that is no list."""
        try:
            return self._parsed(held)
        except ListError:
            return None

    def _parsed(self, held: File) -> ListFile:
        """What the file says. Raises `ListError` for one that is no list."""
        return ListFile.of(held.path, held.text, held.version, shared=held.path.startswith(f"{self._shared_bucket}/"))
