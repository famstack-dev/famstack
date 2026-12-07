"""The head of a topic's page: kicker, title and facts.

    head("Own topic", "Quilt for Lisa", '<span class="count-line">9 cards</span>')

The three sit close together. What ✦ beside an entry means is said by its
own hover text (`memory_ui.entry.made`), in the words of the AI the stack
uses (`memory_ui.ai_route`), so the head carries no line for it.

Pure: no I/O.
"""

from __future__ import annotations

from memory_home.frame import page_head

__all__ = ["head"]


def head(kicker: str, title: str, facts: str) -> str:
    """The head's HTML: `facts` is HTML, already escaped."""
    return f'<div class="topic-head">{page_head("topic", kicker, title, facts)}</div>'
