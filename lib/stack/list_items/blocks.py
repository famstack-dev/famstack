"""An item with the lines indented under it, moved as one block.

    block = block_of(text, batteries)              # ["- [ ] Batterien AA", "  - 8 Stück"]
    text = without_block(text, batteries)          # the list without both lines
    text = move_item(text, eggs, "Dairy", path=path)
    relinked("- [ ] Eggs [Homer](../people/homer.md)", "family/lists/a.md", "marge/lists/b.md")
    # "- [ ] Eggs [Homer](../../family/people/homer.md)"

A person can write sub-items and notes under an item. A move takes them along, because
they belong to it. The lines move as they were written. Only a relative link is written anew, because it
starts at the file that holds it.

Each `item` is as `read_list` read it from `text`, because its line number points at it.

Pure: no I/O.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import replace

from ..lists import Item, body_of, edit_body, insert_lines, remove_item

__all__ = ["block_of", "move_item", "relinked", "replace_block", "without_block"]

# The address of a Markdown link that is relative to its file: no web address, no anchor, no path from the root.
_RELATIVE = re.compile(r"\]\((?![a-zA-Z][\w+.-]*:|[#/])([^)\s]+)\)")


def block_of(text: str, item: Item) -> list[str]:
    """The lines of `item` and of what is indented under it. The item's own indent is taken off,
    because a sub-item that moves under a heading is an item of its own there."""
    lines = body_of(text).splitlines()
    return [line.removeprefix(item.indent) for line in lines[item.line:_block_end(lines, item.line)]]


def without_block(text: str, item: Item) -> str:
    """`text` without the block of `item`, and without a section heading that it leaves empty."""
    def drop_sub_items(lines: list[str]) -> None:
        del lines[item.line + 1:_block_end(lines, item.line)]
    return remove_item(edit_body(text, drop_sub_items), item)


def replace_block(text: str, item: Item, block: list[str]) -> str:
    """`text` with the lines `block` in place of the block of `item`, at the item's indent."""
    def put(lines: list[str]) -> None:
        lines[item.line:_block_end(lines, item.line)] = [item.indent + line for line in block]
    return edit_body(text, put)


def move_item(text: str, item: Item, section: str, *, path: str) -> str:
    """The list text with `item` under the heading `section` of the same list.

    The block goes to the end of `section`, which gets a heading if it has none. The lines
    move as they were written, because the item's tick, people, date, links and sub-items must not change.
    """
    return insert_lines(without_block(text, item), "\n".join(block_of(text, item)),
                        replace(item, section=section), path=path)


def relinked(line: str, old: str, new: str) -> str:
    """`line` from the file at vault path `old`, with its relative links as they read from `new`."""
    here, there = posixpath.dirname(old), posixpath.dirname(new)
    if here == there:
        return line
    return _RELATIVE.sub(
        lambda link: f"]({posixpath.relpath(posixpath.join(here, link[1]), there)})", line)


def _block_end(lines: list[str], start: int) -> int:
    """The line after the item at `start` and the lines indented deeper under it."""
    def depth(line: str) -> int:
        return len(line) - len(line.lstrip())
    n = start + 1
    while n < len(lines) and lines[n].strip() and depth(lines[n]) > depth(lines[start]):
        n += 1
    return n
