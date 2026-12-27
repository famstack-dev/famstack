"""The view of the documents page: every document, or those of one kind.

    documents_view(graph, "", audience, today, part=1)          # `documents`
    documents_view(graph, "Receipt", audience, today, part=2)   # `documents/Receipt`

`views.py` calls it for these two addresses. The sections it answers are in
the table of the package's docstring.
"""

from __future__ import annotations

from datetime import date

from ..graph import Graph
from .attention import needs_attention
from .items import NoSuchPage, part_of
from .scope import document_kind, entries
from .sections import documents, lists_of, senders
from .tally import counts, links

__all__ = ["documents_view"]


def documents_view(graph: Graph, kind: str, audience: frozenset[str] | None, today: date,
                   part: int) -> dict:
    """The sections of the documents page, with part `part` of its list.

    `kind` narrows the list to one kind, "" is every document. Raises
    `NoSuchPage` for a kind the audience has no document of. The kinds'
    tiles count every document on every part. Only the page of all documents
    answers `attention`, the documents that ask the family to act.
    """
    everything = entries(graph)
    docs = [c for c in everything if c.type == "document"]
    shown = [d for d in docs if document_kind(d) == kind] if kind else docs
    if kind and not shown:
        raise NoSuchPage(f"no documents of the kind {kind!r}")
    asking = {} if kind else {"attention": needs_attention(graph, docs, lists_of(everything), today)}
    return {**asking,
            "documents": {**documents(docs, kind=kind, limit=0), **part_of(shown, part)},
            "senders": senders(graph, docs),
            "links": links(graph, shown),
            "counts": counts(shown)}
