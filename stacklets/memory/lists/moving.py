"""What a move makes of the lists: to a section of the same list, or to another list.

    move_within(request, groceries, "Dairy").edits[0].said      # "moved Eggs to section Dairy on Groceries"
    left, arrived = move_across(request, groceries, market, "").edits
    left.said                                                   # "moved Eggs from Groceries to Market"

Items take their sub-items along. An item that is on the other list already is merged into its line there, because
nothing that a person wrote may be lost. The edit of the other list has no sentence of its own, because the
first one tells the whole move.

Pure: no I/O. `placing.py` decides which list and which section a request means.
"""

from __future__ import annotations

import shlex
from dataclasses import replace

from stack.cards.list_add import moved_said, same_open, under
from stack.cards.list_pick import section_of
from stack.list_items.blocks import block_of, move_item, relinked, replace_block, without_block
from stack.lists import FamilyList, Item, format_item, insert_lines, read_list

from .changes import Edit, Outcome, Reached, items_of, no_item
from .matching import ListFile, match
from .request import ChangeRequest, bad_request

__all__ = ["move_across", "move_within"]


def move_within(request: ChangeRequest, file: ListFile, asked: str) -> Outcome:
    """The open items to the section `asked` of the list they are on. A ticked item of the same name stays."""
    lst, text = file.list, file.text
    section = section_of(lst, asked)
    if not section:
        sections = f" Sections: {'; '.join(lst.sections)}" if lst.sections else ""
        # The agent's `change_list` tool cuts the "To sort items" hint (`with_fields` in
        # `stacklets/agent/familiar/household/list_fields.py`): change both together.
        raise bad_request("a move needs another list (--to <list>) or a section (--section <section>). "
                          f"To sort items into a section of {lst.title}: stack memory list add "
                          f"{lst.slug} {shlex.join(request.items)} --section \"<section>\".{sections}")
    reached, moved, already, missing = [], [], [], []
    for name in request.items:
        item = same_open(read_list(text, path=file.path), name)
        if item is None:
            missing.append(name)
        elif under(item, section):
            already.append(item.text)
            reached.append(Reached(name, item, item))
        else:
            text = move_item(text, item, section, path=file.path)
            moved.append(item.text)
            reached.append(Reached(name, item, replace(item, section=section)))
    if missing:
        still_open = "; ".join(item.text for item in lst.open_items) or "(none)"
        return Outcome(request, not_found=tuple(missing), said=f"no open item {', '.join(map(repr, missing))} on "
                       f"{lst.title}; name it in full. Open items: {still_open}")
    said = moved_said(lst.title, section, moved, already)
    return Outcome(request, (Edit(file, text, said, tuple(reached)),))


def move_across(request: ChangeRequest, source: ListFile, target: ListFile, asked: str) -> Outcome:
    """The items off `source` and onto `target`, under the section `asked` when there is one."""
    fits = {name: match(name, items_of([source]), "move") for name in request.items}
    if missing := tuple(name for name, found in fits.items() if not found):
        return Outcome(request, not_found=missing, said=no_item(missing, source))
    if unclear := {name: found for name, found in fits.items() if len(found) > 1}:
        return Outcome(request, ambiguous=unclear)
    moving = {found.item: name for name, [found] in fits.items()}
    left, text, gone, come = source.text, target.text, [], []
    for item, name in moving.items():
        block = [relinked(line, source.path, target.path) for line in block_of(source.text, item)]
        text, was, now = _arrived(text, item, block, target, asked)
        gone.append(Reached(name, item, None))
        come.append(Reached(name, was, now))
    # The last item goes first, because a removed line moves the lines below it.
    for item in sorted(moving, key=lambda each: each.line, reverse=True):
        left = without_block(left, item)
    said = f"moved {'; '.join(item.text for item in moving)} from {source.list.title} to {target.list.title}"
    return Outcome(request, (Edit(source, left, said, tuple(gone)), Edit(target, text, "", tuple(come))))


def _arrived(text: str, item: Item, block: list[str], target: ListFile,
             asked: str) -> tuple[str, Item | None, Item]:
    """The text of `target` with `item` on it, the item that was there before, and the item as it is now.

    `block` holds the item's lines as they read on `target`. Without `asked`, a new item keeps its section
    only where the list has it. Else it goes above the first heading.
    """
    lst = read_list(text, path=target.path)
    there = _same_on(lst, item, by_day=target.is_calendar)
    if there is None:
        known = not lst.sections or item.section.casefold() in {section.casefold() for section in lst.sections}
        now = replace(item, section=asked or (item.section if known else ""))
        return insert_lines(text, "\n".join(block), now, path=target.path), None, now
    now = _merged(there, item)
    own = block_of(text, there)
    line = own[0] if now == there else format_item(replace(now, indent=""), path=target.path)
    merged = [line, *own[1:], *(each for each in block[1:] if each not in own)]
    if merged != own:
        text = replace_block(text, there, merged)
    if asked and not under(there, asked):
        text, now = move_item(text, there, asked, path=target.path), replace(now, section=asked)
    return text, there, now


def _same_on(lst: FamilyList, item: Item, *, by_day: bool) -> Item | None:
    """The item on `lst` with the name of `item`: the open one, else the one ticked last.

    On a calendar, `by_day` compares the day too. The same name on two days is two dates.
    """
    same = [each for each in lst.items if each.text.casefold() == item.text.casefold()
            and (not by_day or each.due == item.due)]
    return max(same, key=lambda each: (not each.done, each.done_on), default=None)


def _merged(there: Item, item: Item) -> Item:
    """`there` with what `item` adds to it. It is open when one of the two is, because someone still needs it.

    It gets the people and the sources of both. When both have a day, the day of the open one counts.
    """
    done = there.done and item.done
    first, second = (item, there) if there.done and not item.done else (there, item)
    targets = {link.target for link in there.links}
    return replace(there, done=done, status=there.status if there.done == done else " ",
                   done_on=max(there.done_on, item.done_on) if done else "", due=first.due or second.due,
                   links=there.links + tuple(link for link in item.links if link.target not in targets))
