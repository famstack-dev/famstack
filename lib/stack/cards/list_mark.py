"""Which items of a list a name means, and what the item verbs do to them.

    marked = mark(text, "tick", ["Milk", "Pizza"], every=False, today="2026-12-28", path=path)
    marked.said       # "ticked off Milk on Groceries"
    marked.unclear    # ["'Pizza' matches several items: ..."]

`stack memory list` uses it for its item verbs. A tick or an untick changes
the clear names and returns the unclear ones, because one unclear name must
not hold back the rest. The message of an unclear name also gives the command
for "all of them". Without it, a caller can only ask the same question again.

An agent can send the words of one item as separate names. `joined_names`
puts them together before anything is looked up.

A remove with an unclear name changes nothing, because a removed item is gone.
A move takes its item to another list with `arriving`, which picks the section there.

Pure: no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ..lists import CALENDAR, FamilyList, Item, find, read_list, remove_item, set_done
from .list_match import words

# The day `show` prints in front of a calendar entry: a weekday, the date,
# and how far away it is in brackets.
_PRINTED_DAY = re.compile(r"^\S+ \S+(?: \S+)? \([^)]*\)\s+")

_SAID = {"tick": "ticked off {} on", "untick": "reopened {} on", "remove": "removed {} from"}


class Refusal(ValueError):
    """An answer that tells the caller what to do instead."""


class SeveralItems(Refusal):
    """A name that fits several items that differ."""


@dataclass(frozen=True)
class Marked:
    """A list after `mark`: its new `text`, the answer in `said`, and a message for each unclear name.

    `said` is "" when every name was unclear. The text is then unchanged.
    """

    text: str
    said: str
    unclear: list[str]


# ── Changing items ───────────────────────────────────────────────────────

def mark(text: str, verb: str, names: list[str], *, every: bool, today: str, path: str) -> Marked:
    """`text` with the named items ticked, reopened or removed (`verb`: tick, untick, remove).

    With `every`, a name means all the items it fits. Raises `Refusal` for a
    name that fits no item, and for an unclear name in a remove.
    """
    title = read_list(text, path=path).title
    done: list[str] = []
    unchanged: list[str] = []
    unclear: list[str] = []
    for name in names:
        lst = read_list(text, path=path)
        try:
            items = _fitting(lst, name, verb) if every else [one_item(lst, name, verb=verb)]
        except SeveralItems as e:
            if verb == "remove":
                raise
            if str(e) not in unclear:
                unclear.append(str(e))
            continue
        if verb == "remove":
            text = remove_item(text, items[0])
        elif items[0].done == (verb == "tick"):
            unchanged += [f"{i.text!r} is already {'ticked' if i.done else 'open'}" for i in items]
            continue
        else:
            text = _set_all(text, items, done=verb == "tick", today=today, path=path)
        done += [i.text for i in items]
    said = [f"{_SAID[verb].format('; '.join(done))} {title}"] if done else []
    return Marked(text, "; ".join(said + unchanged), unclear)


def mark_whole_list(text: str, verb: str, *, today: str, path: str) -> Marked:
    """`text` with every open item ticked (`tick`) or every ticked item reopened (`untick`)."""
    lst = read_list(text, path=path)
    items = [i for i in lst.items if _in_reach(i, verb)]
    if not items:
        nothing = "nothing is open on {}" if verb == "tick" else \
            "nothing is ticked on {}; the list is already open"
        return Marked(text, nothing.format(lst.title), [])
    text = _set_all(text, items, done=verb == "tick", today=today, path=path)
    return Marked(text, f"{_SAID[verb].format('; '.join(i.text for i in items))} {lst.title}", [])


def _set_all(text: str, items: list[Item], *, done: bool, today: str, path: str) -> str:
    """`text` with `items`, which were read from it, ticked or reopened.

    Their line numbers stay right, because an edit changes a line in place.
    """
    for item in items:
        text = set_done(text, item, done=done, today=today, path=path)
    return text


def arriving(item: Item, target: FamilyList, asked: str) -> Item:
    """`item` with the section it gets on `target`: the one asked for, else its own.

    Its own section is kept only where `target` has it, or names none.
    Otherwise the item goes above the first heading, because `target`
    refuses a section it does not have.
    """
    if asked:
        return replace(item, section=asked)
    if not target.sections or item.section.casefold() in {s.casefold() for s in target.sections}:
        return item
    return replace(item, section="")


# ── Naming items ─────────────────────────────────────────────────────────

def joined_names(names: list[str], lists: list[FamilyList], verb: str) -> list[str]:
    """`names` with each run that spells one whole item of `lists` put together, longest run first.

    With "Pizza Teig" on a list, ["Pizza", "Teig", "Milk"] is ["Pizza Teig", "Milk"].
    Words are compared as `find` compares them. A run that is only a part of
    an item stays separate names, because they can mean several items.

    An item that `verb` cannot change counts too, such as a ticked one for a
    tick. A repeated tick would otherwise read "Pizza" alone and tick another
    pizza. The items it can change come first when they spell the same words.
    """
    items = [i for lst in lists for i in lst.items]
    in_reach = [words(i.text) for i in items if _in_reach(i, verb)]
    others = [words(i.text) for i in items if not _in_reach(i, verb)]

    def one_name(run: list[str]) -> bool:
        spelled = words(" ".join(run))
        return spelled in in_reach or (spelled in others and not _spell_items(run, in_reach))

    joined: list[str] = []
    start = 0
    while start < len(names):
        end = next((end for end in range(len(names), start + 1, -1) if one_name(names[start:end])),
                   start + 1)
        joined.append(" ".join(names[start:end]))
        start = end
    return joined


def _spell_items(names: list[str], items: list[list[str]]) -> bool:
    """Whether `names`, cut into runs, are whole `items` with no name left over."""
    return not names or any(words(" ".join(names[:end])) in items and _spell_items(names[end:], items)
                            for end in range(1, len(names) + 1))


def one_item(lst: FamilyList, name: str, *, verb: str = "") -> Item:
    """The single item `name` means, or a refusal that names the candidates.

    The same item can be on a list twice, ticked once and open again
    ("we need yoghurt again"). Its name cannot tell the two apart. An
    untick then means the ticked one, and any other verb the open one.
    """
    matches = _matches(lst, name)
    wanted = _fitting(lst, name, verb)
    if len({i.text.casefold() for i in matches}) == 1:
        return wanted[0]
    if verb in ("tick", "untick"):
        matches = wanted
    if len(matches) > 1:
        raise SeveralItems(_which(name, matches, verb))
    return matches[0]


def _fitting(lst: FamilyList, name: str, verb: str) -> list[Item]:
    """Every item `name` fits that `verb` can change, or all it fits when there is none.

    Never empty: raises `Refusal` when the name fits no item.
    """
    matches = _matches(lst, name)
    if not matches:
        open_items = "; ".join(i.text for i in lst.open_items) or "(none)"
        raise Refusal(f"no item matching {name!r} on {lst.title}. Open items: {open_items}")
    return [i for i in matches if _in_reach(i, verb)] or matches


def _in_reach(item: Item, verb: str) -> bool:
    """An untick can only mean a ticked item. Any other verb means an open one."""
    return item.done == (verb == "untick")


def _matches(lst: FamilyList, name: str) -> list[Item]:
    """The items `name` fits. A calendar entry may be named as `show` prints it, the day in front.

    For example "Mon 19 Oct (in 2 days) 17:00 Turnen" or "Mo 19.10. (in 2 Tagen) 17:00 Turnen".
    """
    matches = find(lst, name)
    if matches or lst.kind != CALENDAR:
        return matches
    bare = _PRINTED_DAY.sub("", name, count=1)
    return find(lst, bare) if bare != name else []


def _which(name: str, matches: list[Item], verb: str) -> str:
    """The question which of `matches` is meant, with every way to answer it.

    The same item open twice is one choice, so each text is there once.
    """
    choices = {i.text.casefold(): i.text for i in reversed(matches)}
    texts = [choices[key] for key in dict.fromkeys(i.text.casefold() for i in matches)]
    if verb not in ("tick", "untick"):
        return f"{name!r} matches several items: {'; '.join(texts)}. Name the item more exactly."
    quoted = "; ".join(f'"{text}"' for text in texts)
    return (f"{name!r} matches several items: {quoted}. Name the item more exactly. "
            f"If every one is meant, add --all to {verb} every one.")
