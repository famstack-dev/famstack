"""The arguments of `stack memory list`: read, and refused when they are unclear.

    ns = parse(["add", "groceries", "Milk", "--as", "marge"], KINDS, has_json_marks)
    ns.verb, ns.items                  # "add", ["groceries", "Milk"]
    parse(["add", "[groceries,", "Milk]"], KINDS, has_json_marks)    # Refusal: stray JSON marks in ...

These checks need only the words of the command. They run before the
memory is read, thus a refused command changes nothing. The command passes
in what the memory knows: the kinds of list, and the rule for a name.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence

__all__ = ["Refusal", "parse"]


class Refusal(ValueError):
    """An answer that tells the caller what to do instead."""


def parse(argv: list[str], kinds: Sequence[str],
          is_broken: Callable[[str], bool]) -> argparse.Namespace:
    """The command's arguments, `argv` starting with a known verb.

    `kinds` are the kinds a list can have, the default first. `is_broken`
    says whether a word can be no name of a list or an item.

    Raises `Refusal` for arguments the verb does not take. More than one
    place and an add with stray JSON marks are refused too.
    """
    try:
        ns = _parser(kinds).parse_args(argv)
    except SystemExit:
        raise Refusal(f"usage: see `stack memory list` for the {argv[0]} arguments") from None
    _one_place(ns)
    _plain_words(ns, is_broken)
    return ns


def _parser(kinds: Sequence[str]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stack memory list", add_help=False)
    verbs = parser.add_subparsers(dest="verb")

    show = verbs.add_parser("show", add_help=False)
    show.add_argument("slug", nargs="?")
    show.add_argument("--all", action="store_true")
    show.add_argument("--days", type=int, default=None)
    show.add_argument("--topic", default="")

    create = verbs.add_parser("create", add_help=False)
    # The slug is optional: a family names a list, and `Baumarkt` makes
    # `baumarkt` the way a topic's name makes its folder.
    create.add_argument("slug", nargs="?", default="")
    create.add_argument("--title", required=True)
    create.add_argument("--description", default="")
    create.add_argument("--topic", action="append", default=[])
    create.add_argument("--section", action="append", default=[])
    create.add_argument("--kind", choices=kinds, default=kinds[0])

    add = verbs.add_parser("add", add_help=False)
    # The list is optional: `add Joghurt` puts a known item where it was
    # last bought. A first word naming a list is the list.
    add.add_argument("items", nargs="+")
    add.add_argument("--topic", default="")
    # Collected, because argparse alone keeps the last of several. One add
    # with every item and a --section per aisle moved them all to the last
    # aisle. `_one_place` refuses it.
    add.add_argument("--section", action="append", default=[])
    add.add_argument("--for", dest="people", action="append", default=[])
    add.add_argument("--due", default="")

    # As for `add`, the list is optional. A first word naming a list is
    # the list. Without one, the item is looked up on every list.
    for verb in ("tick", "untick", "remove", "move"):
        one = verbs.add_parser(verb, add_help=False)
        one.add_argument("items", nargs="+")

    # Without `--to` the items stay on their list, and `--section` says
    # where on it they go. A `--to` naming no list but a section of the
    # list is that section: it is the form a model writes.
    move = verbs.choices["move"]
    move.add_argument("--to", action="append", default=[])
    move.add_argument("--section", action="append", default=[])

    # `set` changes what is given and keeps the rest. `--topic` and
    # `--section` replace the whole list of them: sections are a walking
    # order, which only means something complete. An order that leaves out
    # a section still holding items is refused, because those items would
    # sit under a heading the list no longer knows.
    details = verbs.add_parser("set", add_help=False)
    details.add_argument("slug")
    details.add_argument("--title")
    details.add_argument("--description")
    details.add_argument("--topic", action="append")
    details.add_argument("--section", action="append")
    details.add_argument("--kind", choices=kinds)

    reset = verbs.add_parser("reset", add_help=False)
    reset.add_argument("slug")

    delete = verbs.add_parser("delete", add_help=False)
    delete.add_argument("slug")
    delete.add_argument("--yes", action="store_true")

    for sub in (create, add, move, reset, details, delete,
                *[verbs.choices[v] for v in ("tick", "untick", "remove")]):
        sub.add_argument("--as", dest="actor", default="")
    # `calendar` then names the actor's own calendar, not the family's.
    for sub in (add, *[verbs.choices[v] for v in ("tick", "untick", "remove")]):
        sub.add_argument("--private", action="store_true")
    return parser


def _one_place(ns) -> None:
    """Refuse an add or move told more than one place; keep the one place as text.

    An add or a move puts its items in one section, or one list: given
    several, any choice among them would move items where nobody asked.
    The same place written twice, in any case, is still one place.
    """
    if ns.verb not in ("add", "move"):
        return
    for flag, kind, example in (("section", "sections", "--section <section>"),
                                ("to", "places", "--to <other list or section>")):
        values = getattr(ns, flag, None)
        if values is None:
            continue
        places = {" ".join(v.split()).casefold() for v in values}
        if len(places) > 1:
            raise Refusal(f"--{flag} names {len(places)} {kind}, and one {ns.verb} puts its items "
                          f"in one {kind[:-1]}. Run one {ns.verb} per {kind[:-1]}: "
                          f"stack memory list {ns.verb} <list> <items> {example}")
        setattr(ns, flag, values[0] if values else "")


def _plain_words(ns, is_broken: Callable[[str], bool]) -> None:
    """Refuse an add whose list name or items carry stray JSON marks.

    This runs before a list is looked up. The lookup by title ignores such
    marks, and `[groceries,` would name the list `groceries`.
    """
    if ns.verb != "add":
        return
    if broken := [w.strip() for w in ns.items if is_broken(w)]:
        raise Refusal(f"stray JSON marks in: {'  '.join(broken)}. Nothing was added. Send the list "
                      "name and each item as its own word, without brackets, quotes or commas "
                      "around it: stack memory list add <list> <item> <item>")
