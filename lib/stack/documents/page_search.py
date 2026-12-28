"""stack.documents.page_search: word search over the pages of one document.

    PageIndex(pages).search("Schlüssel verloren", limit=5)     # [(31, "Schlüsselverlust ..."), ...]

The index lives in memory and is built for each question.
A document of 211 pages takes less than half a second, and a stored index could go stale.
"""

from __future__ import annotations

import re
import sqlite3

from .pages import Page

__all__ = ["PageIndex"]

# Words of a question that say nothing about its subject, in German and English.
_FILLERS = frozenset("""
der die das ein eine einer eines einem einen und oder ist sind war wie was wer wann wo ich mein meine mir mich
für von mit bei zum zur im in an auf aus dem den des es kann muss wird werden the a an of to in on for is are do
does i my what how much many when who which and or with at by from it this that
""".split())
_WORD = re.compile(r"[\w§.-]+")
# Shorter words match letter triples all over a page.
_MIN_TRIPLE_WORD = 4
# How far down one ranking a page still counts, and how much its first ranks lead.
_RANKED, _RANK_OFFSET = 20, 20
_LINES_SHOWN, _SHOWN_CHARS = 3, 500


class PageIndex:
    """The pages of one document, ready to be searched.

        PageIndex(pages).search("Kündigung")     # [(47, "§ 11 Kündigung / ..."), (3, ...)]

    It ranks the pages twice and merges the ranks.
    One ranking counts whole words. The other counts letter triples, because German joins words:
    "Schlüssel" must find "Schlüsselverlust".
    """

    def __init__(self, pages: list[Page]):
        self._pages = {page.number: page for page in pages}
        self._db = sqlite3.connect(":memory:")
        self._db.execute("create virtual table words using fts5(t, tokenize='unicode61 remove_diacritics 2')")
        self._db.execute("create virtual table triples using fts5(t, tokenize='trigram')")
        for table in ("words", "triples"):
            self._db.executemany(f"insert into {table}(rowid, t) values (?, ?)",
                                 [(page.number, page.text) for page in pages])

    def search(self, words: str, limit: int = 6) -> list[tuple[int, str]]:
        """The number and the matching lines of each page that fits `words`, best first.

        Any word may match, and rare words count more. [] when only fillers are left.
        """
        asked = [w for w in _WORD.findall(words.lower()) if w.strip(".-") and w not in _FILLERS]
        score: dict[int, float] = {}
        for table, terms in (("words", asked),
                             ("triples", [w for w in asked if len(w) >= _MIN_TRIPLE_WORD])):
            for rank, number in enumerate(self._ranked(table, terms)):
                score[number] = score.get(number, 0) + 1 / (_RANK_OFFSET + rank)
        best = sorted(score, key=lambda number: -score[number])[:limit]
        return [(number, self._lines(number, asked)) for number in best]

    def _ranked(self, table: str, terms: list[str]) -> list[int]:
        if not terms:
            return []
        # In quotes a word is only a word: `_WORD` lets no quote through, and
        # FTS5 would read a bare `-` or `NEAR` as its query syntax.
        query = " OR ".join(f'"{term}"' for term in terms)
        rows = self._db.execute(f"select rowid from {table} where {table} match ? "
                                f"order by bm25({table}) limit {_RANKED}", (query,))
        return [number for (number,) in rows]

    def _lines(self, number: int, words: list[str]) -> str:
        """The lines of a page that hold most of `words`, each with its neighbours."""
        lines = self._pages[number].text.splitlines()
        found = [sum(w.strip(".") in line.lower() for w in words) for line in lines]
        best = sorted(range(len(lines)), key=lambda i: -found[i])[:_LINES_SHOWN]
        shown = sorted({j for i in best if found[i] for j in (i - 1, i, i + 1) if 0 <= j < len(lines)})
        return " / ".join(lines[j].strip() for j in shown)[:_SHOWN_CHARS]
