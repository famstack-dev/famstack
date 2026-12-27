"""A link in the answer, as a command printed it.

The model copies an address from a command's output into its answer. It
sometimes mistypes the host, and the link then does not open. The runtime
knows what the commands of the turn printed. It puts the printed link in
the place of the mistyped one.

    printed = ["http://192.168.1.20:42020/go/docs/74"]   # in a command's output
    with_printed_links("Page 10: http://192.192.1.20:42020/go/docs/74", printed)
    # "Page 10: http://192.168.1.20:42020/go/docs/74"

Only the chat's text changes. The conversation keeps the model's message,
because the engine's cache needs the same bytes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

__all__ = ["with_printed_links"]

# An address up to the marks that text, markdown and JSON put around it.
_LINK = re.compile(r"""https?://[^\s<>\[\]"'`|\\]+""")
# Marks at the end of an address that belong to the text around it.
_AFTER = ".,;:!?)}*_…“”’»"
_HOST = re.compile(r"https?://[^/?#]*")


def with_printed_links(answer: str, outputs: Iterable[str]) -> str:
    """`answer` with each link that no output has replaced by the printed link
    with the same path and query.

    A link stays as written when no printed link fits, or more than one. A
    link without a path fits none, because it names only a host. The fragment
    (`#page=10`) does not count, because it names a place on the same page.
    """
    printed = {link for output in outputs for link in _links(output)}

    def as_printed(found: re.Match) -> str:
        link = found[0].rstrip(_AFTER)
        page = _page(link)
        fitting = [p for p in printed if _page(p) == page] if page.strip("/") else []
        if link in printed or len(fitting) != 1:
            return found[0]
        return fitting[0] + found[0][len(link):]

    return _LINK.sub(as_printed, answer)


def _links(text: str) -> list[str]:
    return [link.rstrip(_AFTER) for link in _LINK.findall(text)]


def _page(link: str) -> str:
    """The address after its host, without the fragment."""
    return _HOST.sub("", link, count=1).partition("#")[0]
