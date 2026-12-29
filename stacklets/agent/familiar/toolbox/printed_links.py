"""A link the model wrote, as a command printed it.

The model copies an address from a command's output into its answer, or into a
message to a person. It sometimes mistypes the host, and the link then does not open. The runtime
knows what the commands of the turn printed. It puts the printed link in
the place of the mistyped one.

    printed = ["http://192.168.1.20:42020/go/docs/74"]   # in a command's output
    with_printed_links("Page 10: http://192.192.1.20:42020/go/docs/74", printed)
    # ("Page 10: http://192.168.1.20:42020/go/docs/74", [])

The second value holds the links that no command printed. The answer keeps
them (`familiar.loop`). A message to a person is not sent with one
(`familiar.household.sending`).

An address counts as a link when it starts with `http://` or `https://`, or
when a path follows its host (`example.org/boats`). A bare host such as
`www.example.org` is not checked and passes as text. A pattern for bare hosts
would also take words with dots, such as `z.B.` or a file name, for links.

In the answer only the chat's text changes. The conversation keeps the
model's message, because the engine's cache needs the same bytes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

__all__ = ["links_in", "with_printed_links"]

# An address up to the marks that text, markdown and JSON put around it. One
# without `https://` counts when a path follows its host (`example.org/boats`),
# because a chat app makes a link of it too.
_LINK = re.compile(r"""(?:https?://|(?<![\w.@/:-])(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?/)"""
                   r"""[^\s<>\[\]"'`|\\]+""", re.IGNORECASE)
# Marks at the end of an address that belong to the text around it.
_AFTER = ".,;:!?)}*_…“”’»"
_HOST = re.compile(r"(?:https?://)?[^/?#]*", re.IGNORECASE)


def with_printed_links(text: str, outputs: Iterable[str]) -> tuple[str, list[str]]:
    """`text` with its links as they were printed, and the links no output has.

    A link that no output has is replaced by the printed link with the same
    path and query.

    A link stays as written when no printed link fits, or more than one. A
    link without a path fits none, because it names only a host. The fragment
    (`#page=10`) does not count, because it names a place on the same page.
    """
    printed = {link for output in outputs for link in links_in(output)}
    unprinted: list[str] = []

    def as_printed(found: re.Match) -> str:
        link = found[0].rstrip(_AFTER)
        if link in printed:
            return found[0]
        page = _page(link)
        fitting = [p for p in printed if _page(p) == page] if page.strip("/") else []
        if len(fitting) != 1:
            unprinted.append(link)
            return found[0]
        return fitting[0] + found[0][len(link):]

    return _LINK.sub(as_printed, text), unprinted


def links_in(text: str) -> list[str]:
    """The addresses in `text` that this module counts as links (`_LINK`)."""
    return [link.rstrip(_AFTER) for link in _LINK.findall(text)]


def _page(link: str) -> str:
    """The address after its host, without the fragment."""
    return _HOST.sub("", link, count=1).partition("#")[0]
