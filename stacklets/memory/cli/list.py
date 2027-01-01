"""stack memory list: show and change the family's lists.

Every list is a file, `<bucket>/lists/<slug>.md` (the format is
`stack.lists`). Groceries, things to order and the todos for a trip
are the same kind of list and have the same verbs.

The verbs are in `USAGE`, which a bare `stack memory list` prints.

The caller names the item, never the line. Only the matched item changes,
because a tick must not lose other state. A name that matches several
items is refused with the valid choices. The same is true for an unknown
section or person. The caller picks one instead of guessing. A tick or an
untick still changes the items named clearly, and names the choices for
the rest (`stack.cards.list_pick.mark`).

The curator's lists API changes the items: add, move, tick, untick and remove
(`_list/marks.py`). The other verbs still edit the list here. An add with
a day or a person is made here too, and every add to a calendar (`add`). A change of a
calendar that the API leaves to the command is made here too (`change`).

Reads come off the vault on disk. Writes commit to Forgejo through
`update_memory`, against the current file there. The author is the
person named by `--as`.

`--audience bart` (or `bart,homer`) names who will see the answer, on
every verb. Only a list in a folder they may all read is shown, changed
or named (`stack.cards.audience.readable`). A list in Marge's own folder
is not there in Bart's chat. A refusal does not name it either. Without
the option every list is there, as the admin sees it on the Mac.

`--private` puts a date on the `--as` person's own calendar (`private`).
That calendar is in their own folder, for dates they want for themselves.
`show calendar` for that person alone shows their own dates among the
family's.
"""

from __future__ import annotations

HELP = "Show and change the family's lists"

import argparse
import re
import sys
from datetime import date
from pathlib import Path
from typing import Callable

from ..lib import vault_path_for
from ._curator import pull_now
from ._graph import may_read, take_audience
from ._graph.shared_bucket import shared_bucket
from ._list import NotKept, OwnCalendar, Shown, combined, keeper_of, mark_items, place_items, shown_to, told
from ._curator.update import update_memory

from stack import clock
from stack.cards.list_add import Entry, plan_add, with_added
from stack.cards.list_edit import KIND, change_subject, count as _count
from stack.cards.list_names import list_name, name_by_title
from stack.cards.list_pick import NotOneItem, SeveralItems, find, mark
from stack.links import go_page
from stack.lists import (
    ARCHIVE_DIR,
    CALENDAR,
    KINDS,
    TODO,
    LISTS_DIR,
    calendar_description,
    calendar_slug,
    calendar_title,
    FamilyList,
    Item,
    ListError,
    left_out,
    list_path,
    new_list,
    person_link,
    read_list,
    set_details,
)
from stack.people import load_people, resolve
from stack.vault import slug as vault_slug

USAGE = """\
    stack memory list show                          every list, with its open items counted
    stack memory list show --topic camping          only the lists that belong to that topic
    stack memory list show groceries [--all]        the open items (--all: the ticked ones too)
    stack memory list show calendar --days 7        the family calendar's next 7 days, each
                                                    entry with its weekday (2: today, tomorrow)
    stack memory list create groceries --title Groceries \\
        --description "What we need from the supermarket" --topic groceries \\
        --section "Fruit & vegetables" --section "Dairy & eggs" --as marge
    stack memory list add groceries yogurt eggs --section "Dairy & eggs" --as marge
                                                    an item already on the list moves there;
                                                    one --section per add, one add per section
    stack memory list add yogurt eggs --topic groceries --as marge
                                                    each where it was last bought
    stack memory list add school "Sign the field trip form" --for homer --for marge \\
        --due 2026-10-20 --as marge
    stack memory list add calendar "10:30 Parents' evening" --due 2026-10-20 --as marge
                                                    `calendar` is the family calendar, whatever
                                                    its name; add starts it when there is none
    stack memory list add calendar "09:00 Dentist" --due 2026-12-02 --as homer --private
                                                    on Homer's own calendar in his own folder,
                                                    made with its first date; remove, tick and
                                                    untick take --private too. `show calendar`
                                                    for --audience homer shows his dates as well
    stack memory list tick|untick|remove groceries yogurt --as homer   remove: its whole name
    stack memory list tick "Field trip form" --as marge   on whichever list it is
    stack memory list tick groceries --all --as homer    every open item (untick: every
                                                    ticked one)
    stack memory list tick groceries yogurt --all --as homer
                                                    every item the name fits; without --all
                                                    a name that fits several is not ticked,
                                                    and the answer names them
    stack memory list move groceries eggs --to market [--section Eggs] --as marge
    stack memory list move eggs --to "Dairy & eggs" --as marge   on whichever list it is
    stack memory list move groceries eggs --section "Dairy & eggs" --as marge
                                                    to another section of the same list;
                                                    --to "Dairy & eggs" does the same, unless
                                                    a list has that name
    stack memory list create packing --title "Packing list" --kind checklist --as marge
                                                    ticked items stay until a reset
    stack memory list create appointments --title Appointments --kind calendar --as marge
                                                    in date order, each entry gone
                                                    the day after its date
    stack memory list reset packing --as marge       reopen every ticked item
    stack memory list set groceries --topic shopping --as marge
                                                    the list's title, description, topics,
                                                    kind or walking order (--section, in order;
                                                    refused if it leaves out a section with items)
    stack memory list delete hardware [--yes] --as marge
                                                    --yes: even with items still open
"""

VERBS = ("show", "create", "add", "tick", "untick", "remove", "move", "reset", "set", "delete")


# The name every caller can use for the family calendar, whatever its file
# is called in this household ("termine", "dates", or one the family started),
# so the agent never has to look it up or guess it.
CALENDAR_NAME = "calendar"

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Refusal(ValueError):
    """An answer that tells the caller what to do instead."""


# ── Arguments ────────────────────────────────────────────────────────────

def _parser() -> argparse.ArgumentParser:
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
    create.add_argument("--kind", choices=KINDS, default=KINDS[0])

    add = verbs.add_parser("add", add_help=False)
    # The list is optional: `add Joghurt` puts a known item where it was
    # last bought. A first word naming a list is the list.
    add.add_argument("items", nargs="+")
    add.add_argument("--topic", default="")
    # Collected, so a repeat is refused (`_one_place`) instead of argparse
    # keeping the last one: one add with every item and a --section per
    # aisle moved them all to the last aisle.
    add.add_argument("--section", action="append", default=[])
    add.add_argument("--for", dest="people", action="append", default=[])
    add.add_argument("--due", default="")

    move, *marks = _add_item_verbs(verbs)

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
    details.add_argument("--kind", choices=KINDS)

    reset = verbs.add_parser("reset", add_help=False)
    reset.add_argument("slug")

    delete = verbs.add_parser("delete", add_help=False)
    delete.add_argument("slug")
    delete.add_argument("--yes", action="store_true")

    for sub in (create, add, move, reset, details, delete, *marks):
        sub.add_argument("--as", dest="actor", default="")
    # `calendar` then names the actor's own calendar, not the family's.
    for sub in (add, *marks):
        sub.add_argument("--private", action="store_true")
    return parser


def _add_item_verbs(verbs) -> list[argparse.ArgumentParser]:
    """The parsers of `move`, `tick`, `untick` and `remove`, in this order, added to `verbs`.

    As for `add`, the list is optional. A first word naming a list is the
    list. Without one, the item is looked up on every list.
    """
    subs = [verbs.add_parser(verb, add_help=False) for verb in ("move", "tick", "untick", "remove")]
    move, tick, untick, remove = subs
    for one in subs:
        # `tick --all` names nothing. The lists API then finds the list, or names several to choose from.
        one.add_argument("items", nargs="*" if one in (tick, untick) else "+")
    # Without `--to` the items stay on their list, and `--section` says
    # where on it they go. A `--to` naming no list but a section of the
    # list is that section: it is the form a model writes.
    move.add_argument("--to", action="append", default=[])
    move.add_argument("--section", action="append", default=[])
    # A removed item is gone, so `remove` takes no `--all`: each item is named.
    for one in (tick, untick):
        one.add_argument("--all", action="store_true")
    remove.set_defaults(all=False)
    return subs


def run(args, stacklet, config):
    argv, audience = take_audience(args)
    if not argv or argv[0] not in VERBS:
        print(USAGE)
        return {"verbs": list(VERBS)} if not argv else \
            {"error": f"unknown verb {argv[0]!r}; use one of: {', '.join(VERBS)}"}
    try:
        ns = _parser().parse_args(argv)
    except SystemExit:
        return {"error": f"usage: see `stack memory list` for the {argv[0]} arguments"}
    try:
        _one_place(ns)
    except Refusal as e:
        return {"error": str(e)}

    vault = _vault(config)
    if vault is None:
        return {"error": "no vault found; is the memory stacklet installed?"}
    try:
        if ns.verb == "show":
            return _run_show(vault, config, ns, audience)
        if not ns.actor.strip():
            # Every change is a commit with a person's name on it; one
            # without a name cannot be told apart from anybody else's.
            raise Refusal(f"say who {ns.verb}s: add --as <person>, the family member it is for")
        if ns.verb in ("tick", "untick", "remove") and not ns.private:
            # The curator's lists API decides these. It pulls Forgejo's latest itself.
            answer = mark_items(config, {"action": ns.verb, "words": ns.items, "all": ns.all}, _actor(ns.actor),
                                audience, several=SeveralItems, change_dates=lambda dates: _change_dates(
                                    vault, config, ns, dates, _actor(ns.actor), audience))
            if answer is not None:
                return answer
        if _places_in_the_api(ns):
            fields = {"section": ns.section, **({"to_list": ns.to} if ns.verb == "move" else {"topic": ns.topic})}
            answer = place_items(config, {"action": ns.verb, "words": ns.items, **fields}, _actor(ns.actor),
                                 audience, several=SeveralItems)
            if answer is not None:
                return answer
        return _run_change(vault, config, ns, _actor(ns.actor), audience)
    except (Refusal, NotKept, NotOneItem) as e:
        return {"error": str(e)}


def _places_in_the_api(ns) -> bool:
    """Whether the curator's lists API makes this add or move. An add to the calendar, or with a day or
    a person, is made here (`add`)."""
    if ns.verb == "add":
        return not (ns.private or ns.due or ns.people or ns.items[0].strip().casefold() == CALENDAR_NAME)
    return ns.verb == "move"


def _run_show(vault: Path, config, ns, audience) -> dict:
    """`show`, on the memory as Forgejo has it now."""
    readable = _pulled_for(audience, config)
    own = shown_to(vault, audience, language=_language(config), shared_bucket=shared_bucket(config)) \
        if ns.slug == CALENDAR_NAME else None
    _name_the_calendar(ns, _all_lists_at(vault, readable), config)
    name_by_title(ns, _all_lists_at(vault, readable))
    return show(vault, ns.slug, show_all=ns.all, days=ns.days, topic=ns.topic,
                language=_language(config), readable=readable, own=own)


def _run_change(vault: Path, config, ns, actor: str, audience) -> dict:
    """A verb that edits a list here, as `actor`, on the memory as Forgejo has it now."""
    readable = _pulled_for(audience, config)
    if getattr(ns, "private", False):
        return private(vault, config, ns, actor, audience)
    if ns.verb == "create":
        return create(vault, config, ns, actor)
    _name_the_calendar(ns, _all_lists_at(vault, readable), config)
    name_by_title(ns, _all_lists_at(vault, readable))
    if ns.verb == "set":
        return change_details(vault, config, ns, actor, readable=readable)
    if ns.verb == "delete":
        return delete(vault, config, ns.slug, actor, even_open=ns.yes, readable=readable)
    if ns.verb == "add":
        return add(vault, config, ns, actor, readable=readable)
    return change(vault, config, ns, actor, readable=readable)


def _pulled_for(audience, config) -> Callable[[str], bool]:
    """Have the curator pull Forgejo's latest, and return which paths `audience` may read.

    A line on stderr says when it could not pull."""
    if behind := pull_now(config):
        print(behind, file=sys.stderr)
    return lambda path: may_read(path, audience, config)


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


# ── Reading ──────────────────────────────────────────────────────────────

def _every_list(path: str) -> bool:
    """The admin's view: every list is readable."""
    return True


def show(vault: Path, slug: str | None, *, show_all: bool, days: int | None = None,
         topic: str = "", language: str = "",
         readable: Callable[[str], bool] = _every_list,
         own: Shown | None = None) -> dict:
    """Print every list `readable` keeps, or one of their items under their sections.

    Without a `slug`, `topic` keeps only the lists whose `topics:` name it:
    the agent's brief asks which lists belong to a topic room this way.

    A calendar's entries carry their weekday and how far away they are.
    Both are worked out here, because a model that counts weekdays itself
    gets some wrong. `days` keeps the entries from today on that fall
    within that many days.

    `own` is the listener's own calendar (`_list.shown_to`). Its entries are
    shown by day among the family calendar's. A person who asks what is
    planned means both. Each is marked `private`. The mark tells the agent
    which dates are theirs alone.
    The family calendar's count stays its own.
    """
    if not slug:
        lists = [lst for lst in _all_lists(vault, readable) if not topic or topic in lst.topics]
        if not lists:
            print(f"No list belongs to the topic {topic!r}." if topic else
                  "No lists yet. Start one with `stack memory list create`.")
        for lst in lists:
            about = f"  ({lst.description})" if lst.description else ""
            kind = f" ({lst.kind})" if lst.kind != TODO else ""
            print(f"{lst.slug}: {lst.title}{kind}, {len(lst.open_items)} open{about}")
        return {"lists": [{"slug": x.slug, "title": x.title, "description": x.description,
                           "kind": x.kind, "topics": x.topics, "open": len(x.open_items)}
                          for x in lists]}

    path, lst = _find_list(vault, slug, readable)
    items = lst.items if show_all else lst.open_items
    mine = (own.list.items if show_all else own.list.open_items) \
        if own and own.list is not None and lst.kind == CALENDAR else []
    if mine:
        items = sorted([*items, *mine], key=lambda i: i.due or "9999-99-99")
    private_ids = {id(i) for i in mine}
    when = {}
    if lst.kind == CALENDAR:
        today = clock.today()
        when = {id(i): _when(i.due, today, language) for i in items if i.due}
        if days is not None:
            items = [i for i in items if id(i) in when and 0 <= when[id(i)]["in_days"] < days]
    done = len(lst.items) - len(lst.open_items)
    print(f"{lst.title} ({path}): {len(lst.open_items)} open, {done} done")
    if mine and own and own.list is not None:
        print(f"{own.list.title} ({own.path}): {len(own.list.open_items)} open, "
              "private: only you see them, marked (private)")
    if own and own.hint:
        print(own.hint)
    section = ""
    for item in items:
        if item.section != section:
            section = item.section
            print(f"## {section}")
        print(_describe(item, when.get(id(item))) + ("  (private)" if id(item) in private_ids else ""))
    answer = {"slug": lst.slug, "path": path, "title": lst.title, "open": len(lst.open_items),
              "items": [{**_as_dict(i), **when.get(id(i), {}),
                         **({"private": True} if id(i) in private_ids else {})} for i in items]}
    if own and (own.list is not None or own.hint):
        answer["own"] = {"path": own.path, "hint": own.hint,
                         "open": len(own.list.open_items) if own.list is not None else 0}
    return answer


# A calendar entry's day as the household says it: "Fr 25.12. (in 3 Tagen)".
_DAY_WORDS = {
    "de": {"weekdays": ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"), "date": "{d.day:02}.{d.month:02}.",
           "today": "heute", "tomorrow": "morgen", "yesterday": "gestern",
           "ahead": "in {n} Tagen", "ago": "vor {n} Tagen"},
    "en": {"weekdays": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), "date": "{d.day} {month}",
           "today": "today", "tomorrow": "tomorrow", "yesterday": "yesterday",
           "ahead": "in {n} days", "ago": "{n} days ago"},
}
_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _when(due: str, today: date, language: str) -> dict:
    """The weekday, the day as written, and the distance from `today` of `due`."""
    words = _DAY_WORDS.get((language or "").strip().lower()[:2], _DAY_WORDS["en"])
    day = date.fromisoformat(due)
    n = (day - today).days
    relative = {0: words["today"], 1: words["tomorrow"], -1: words["yesterday"]}.get(n) or \
        (words["ahead"] if n > 0 else words["ago"]).format(n=abs(n))
    written = words["date"].format(d=day, month=_MONTHS_EN[day.month - 1])
    weekday = words["weekdays"][day.weekday()]
    return {"weekday": weekday, "day": f"{weekday} {written} ({relative})", "in_days": n}


def _describe(item: Item, when: dict | None = None) -> str:
    """An item as a person reads it: the box, the text, who and when.

    A calendar entry leads with its day (`when`), the way a calendar reads.
    """
    extra = [link.label for link in item.links if link.person]
    if when:
        tail = f"  ({', '.join(extra)})" if extra else ""
        return f"- [{'x' if item.done else ' '}] {when['day']} {item.text}{tail}"
    if item.due:
        extra.append(f"due {item.due}")
    if item.done_on:
        extra.append(f"ticked {item.done_on}")
    tail = f"  ({', '.join(extra)})" if extra else ""
    return f"- [{'x' if item.done else ' '}] {item.text}{tail}"


def _as_dict(item: Item) -> dict:
    return {"text": item.text, "done": item.done, "section": item.section,
            "people": list(item.people), "sources": list(item.sources),
            "due": item.due, "done_on": item.done_on}


def _all_lists(vault: Path, readable: Callable[[str], bool] = _every_list) -> list[FamilyList]:
    return [lst for _, lst in _all_lists_at(vault, readable)]


def _all_lists_at(vault: Path, readable: Callable[[str], bool] = _every_list,
                  ) -> list[tuple[str, FamilyList]]:
    """Every list `readable` keeps, with its vault path; a file that is not a
    list is skipped."""
    found = []
    for file in sorted(vault.glob(f"*/{LISTS_DIR}/*.md")):
        path = _rel(vault, file)
        # SAFETY: a list the audience may not read is not read at all.
        if not readable(path):
            continue
        try:
            found.append((path, read_list(file.read_text(encoding="utf-8"), path=path)))
        except (ListError, OSError, UnicodeDecodeError):
            continue
    return found


def _archives(vault: Path, lists: dict[str, FamilyList]) -> list[tuple[str, FamilyList]]:
    """Every archived month of these lists, each paired with the path of its list."""
    pairs = []
    for path, lst in lists.items():
        bucket = path.split("/", 1)[0]
        folder = vault / bucket / LISTS_DIR / ARCHIVE_DIR / lst.slug
        for file in sorted(folder.glob("*.md")):
            try:
                pairs.append((path, read_list(file.read_text(encoding="utf-8"), path=_rel(vault, file))))
            except (ListError, OSError, UnicodeDecodeError):
                continue
    return pairs


def _slugs(vault: Path, readable: Callable[[str], bool] = _every_list) -> str:
    """Every list's slug, for a refusal that names the lists to choose from."""
    return ", ".join(x.slug for x in _all_lists(vault, readable)) or "(none yet)"


def _find_list(vault: Path, slug: str, readable: Callable[[str], bool] = _every_list,
               ) -> tuple[str, FamilyList]:
    """The vault path and contents of the list `slug` among those `readable`
    keeps, or a refusal naming them."""
    files = [f for f in sorted(vault.glob(f"*/{LISTS_DIR}/{slug}.md")) if readable(_rel(vault, f))]
    if not files:
        raise Refusal(f"no list {slug!r}. Lists: {_slugs(vault, readable)}")
    if len(files) > 1:
        raise Refusal(f"{slug!r} is a list in several buckets: "
                      + ", ".join(_rel(vault, f) for f in files))
    path = _rel(vault, files[0])
    try:
        return path, read_list(files[0].read_text(encoding="utf-8"), path=path)
    except ListError as e:
        raise Refusal(str(e)) from e


# ── Writing ──────────────────────────────────────────────────────────────

def change_details(vault: Path, config, ns, actor: str, *,
                   readable: Callable[[str], bool] = _every_list) -> dict:
    """Change a list's title, description, topics, kind or walking order."""
    path, lst = _find_list(vault, ns.slug, readable)
    given = {"title": ns.title, "description": ns.description,
             "topics": _named(ns.topic), "sections": _named(ns.section), "kind": ns.kind}
    changed = [name for name, value in given.items() if value is not None]
    if not changed:
        raise Refusal("name what to change: --title, --description, --topic, --section or --kind")

    def _apply(prior: str) -> str:
        if given["sections"] is not None and \
                (orphaned := left_out(read_list(prior, path=path), given["sections"])):
            held = "; ".join(f"{name} ({_count(n)})" for name, n in orphaned.items())
            raise Refusal(f"the new order leaves out sections that hold items: {held}. "
                          "Name them too. To rename a section, set the old and the new "
                          f"name, move the items with `add {lst.slug} <item> --section <new>`, "
                          "then set the order without the old one")
        return set_details(prior, **given)
    return _commit(config, path, _apply, actor,
                   f"changed the {', '.join(changed)} of {lst.title}")


def _named(values: list[str] | None) -> list[str] | None:
    """The non-empty values given, so `--topic ""` leaves a list in no topic."""
    return None if values is None else [v.strip() for v in values if v.strip()]


def create(vault: Path, config, ns, actor: str) -> dict:
    """Start a new, empty list in the shared bucket."""
    slug = list_name(ns.slug) or vault_slug(ns.title)
    if not _SLUG.match(slug):
        raise Refusal(f"{slug!r} is not a slug: lowercase letters, digits and dashes")
    # SAFETY: a list's name is unique over every folder, so a name in a
    # folder the caller may not read is refused too, with the same text: it
    # does not tell a person's own list from a shared one.
    if list(vault.glob(f"*/{LISTS_DIR}/{slug}.md")):
        raise Refusal(f"the list name {slug!r} is taken; choose another name")
    path = list_path(slug, bucket=shared_bucket(config))
    text = new_list(ns.title.strip(), path=path, description=ns.description.strip(),
                    topics=ns.topic, sections=ns.section, kind=ns.kind)

    def _create(prior: str) -> str:
        if (prior or "").strip():
            raise ValueError(f"the list {slug!r} already exists")
        return text
    return _commit(config, path, _create, actor, f"started the list {ns.title.strip()}")


def add(vault: Path, config, ns, actor: str, *,
        readable: Callable[[str], bool] = _every_list) -> dict:
    """Add items with a day or a person, or to a calendar. Without a named list, each goes where it was last bought.

    The lists API makes every other add. `calendar` names the family calendar, which is
    started with the first entry when there is none. One commit per list.
    """
    lists = _all_lists_at(vault, readable)
    slug, names = _list_and_items(lists, ns.items)
    start = ""
    if slug == CALENDAR_NAME and not any(lst.slug == slug for _, lst in lists):
        path, calendar, start = _calendar(lists, config)
        lists, slug = [*lists, (path, calendar)], calendar.slug
    by_path = {path: lst for path, lst in lists
               if (lst.slug == slug if slug else not ns.topic or ns.topic in lst.topics)}
    plan = plan_add(names, by_path, _archives(vault, by_path), named=next(reversed(by_path)) if slug else "",
                    section=ns.section, topic=ns.topic)

    due = ns.due
    if due and not _ISO_DAY.match(due):
        raise Refusal(f"--due {due!r} is not a date like 2026-10-14")
    undated = [by_path[path].title for path in plan if by_path[path].kind == CALENDAR and not due]
    if undated:
        raise Refusal(f"an entry on {undated[0]} needs its date: --due YYYY-MM-DD")
    people = _people(vault, config, ns.people)
    return combined([_add_to(config, path, entries, people, due, actor, start=start)
                     for path, entries in plan.items()])


def _name_the_calendar(ns, lists: list[tuple[str, FamilyList]], config) -> None:
    """Replace `calendar` wherever a list is named with the family calendar's slug.

    A list the family really called `calendar` is itself. Without any
    calendar the name is left as it is: `add` starts one, every other verb
    says there is no such list.
    """
    if any(lst.slug == CALENDAR_NAME for _, lst in lists):
        return
    found = next((lst.slug for path, lst in lists
                  if lst.kind == CALENDAR and path.startswith(f"{shared_bucket(config)}/")), "")
    if not found:
        return
    if getattr(ns, "slug", None) == CALENDAR_NAME:
        ns.slug = found
    items = getattr(ns, "items", None)
    if items and items[0].strip().casefold() == CALENDAR_NAME:
        ns.items = [found, *items[1:]]


def _calendar(lists: list[tuple[str, FamilyList]], config) -> tuple[str, FamilyList, str]:
    """The family calendar as (path, list, start): the text to start it with, or "".

    The first list of `kind: calendar` in the shared bucket, by name, the
    one the archivist puts a letter's dates on. Without one, the calendar
    the archivist would start, in the household language, with the text
    that starts it.
    """
    bucket = shared_bucket(config)
    for path, lst in lists:
        if lst.kind == CALENDAR and path.startswith(f"{bucket}/"):
            return path, lst, ""
    language = _language(config)
    path = list_path(calendar_slug(language), bucket=bucket)
    start = new_list(calendar_title(language), path=path,
                     description=calendar_description(language), kind=CALENDAR)
    return path, read_list(start, path=path), start


# ── A person's own calendar ──────────────────────────────────────────────

def private(vault: Path, config, ns, actor: str, audience: frozenset[str] | None) -> dict:
    """add, tick, untick or remove dates on `actor`'s own calendar (`_list/own_calendar.py`).

    `stack memory list add calendar "09:00 Dentist" --due 2026-12-02 --as homer --private`
    writes `homer/lists/dates-homer.md`, and makes it with its first date.
    Refuses another list than `calendar`. The module refuses an actor who
    keeps no calendar here. The family's calendar is never touched.
    """
    every = getattr(ns, "all", False)
    slug, names = _list_and_items([], ns.items, every=every)
    if slug != CALENDAR_NAME:
        raise Refusal("--private is for the calendar: stack memory list "
                      f"{ns.verb} calendar <date> --as <person> --private")
    person = keeper_of(vault, actor=actor, audience=audience, shared_bucket=shared_bucket(config))
    own = OwnCalendar.of(vault, person, language=_language(config))
    if ns.verb != "add":
        if own.start:
            raise Refusal(f"{person.first_name} has no dates of their own yet")
        return _change_list(config, own.path, own.list, ns.verb, names, actor, every=every)
    if not ns.due or not _ISO_DAY.match(ns.due):
        raise Refusal("a date needs its day: --due YYYY-MM-DD")
    return _add_to(config, own.path, [Entry(name, name) for name in names], [], ns.due, actor, start=own.start)


def _add_to(config, path: str, entries: list[Entry], people: list, due: str, actor: str, *,
            start: str = "") -> dict:
    """Add `entries` to the list at `path` in one commit. `start` is the text of a list that is not there yet."""
    bucket = path.split("/", 1)[0]
    links = tuple(person_link(p.id, p.first_name, bucket=bucket) for p in people)
    outcome: dict = {}

    def _apply(prior: str) -> str:
        added = with_added(prior or start, entries, path=path, links=links, due=due)
        outcome["said"] = added.said
        return added.text
    return _commit(config, path, _apply, actor, lambda: outcome.get("said", "added"))


def change(vault: Path, config, ns, actor: str, *,
           readable: Callable[[str], bool] = _every_list) -> dict:
    """A reset, or what the lists API left to the command: a change of the calendar that `ns` names."""
    if ns.verb == "reset":
        return _change_list(config, *_find_list(vault, ns.slug, readable), "untick", [], actor, every=True)
    slug, names = _list_and_items(_all_lists_at(vault, readable), ns.items, every=ns.all)
    return _change_list(config, *_find_list(vault, slug, readable), ns.verb, names, actor, every=ns.all)


def _change_dates(vault: Path, config, ns, dates: list[str], actor: str, audience) -> list[dict]:
    """Untick or remove `dates`, which the lists API found on a calendar: one answer for each calendar.

    SAFETY: they are looked up on calendars alone, because the rule here also finds parts of names.
    """
    readable = _pulled_for(audience, config)
    calendars = [(path, lst) for path, lst in _all_lists_at(vault, readable) if lst.kind == CALENDAR]
    plan: dict[str, tuple[FamilyList, list[str]]] = {}
    for name in dates:
        path, lst = _locate(calendars, name, ns.verb)
        plan.setdefault(path, (lst, []))[1].append(name)
    return [_change_list(config, path, lst, ns.verb, found, actor, every=ns.all)
            for path, (lst, found) in plan.items()]


def _change_list(config, path: str, lst: FamilyList, verb: str, names: list[str],
                 actor: str, *, every: bool = False) -> dict:
    """One verb on one list, in one commit.

    `unclear` in the answer holds a message for each name that fits several
    items. When no other name was clear, the messages are also its error.
    """
    today = clock.today().isoformat()
    outcome: dict = {}

    def _apply(prior: str) -> str:
        marked = mark(prior, verb, names, every=every, today=today, path=path)
        outcome["unclear"] = marked.unclear
        if not marked.said:
            raise NotOneItem("\n".join(marked.unclear))
        outcome["said"] = marked.said
        return marked.text

    result = _commit(config, path, _apply, actor, lambda: outcome.get("said", "changed the list"))
    unclear = outcome.get("unclear")
    # A commit that failed after a clear name is an error of its own, not a question.
    if not unclear or ("error" in result and "said" in outcome):
        return result
    if "error" not in result:
        print("\n".join(unclear))
    return {**result, "unclear": unclear}


def _locate(lists: list[tuple[str, FamilyList]], name: str, verb: str) -> tuple[str, FamilyList]:
    """The list holding the item `name` means, when the caller named none.

    An item open on one list and ticked on another is the one the verb
    would change; anything still on several lists is refused with each
    list and its matches, so the caller names the list.
    """
    found = [(path, lst) for path, lst in lists if find(lst, name)]
    if len(found) > 1:
        wanted_done = verb == "untick"
        changeable = [(path, lst) for path, lst in found
                      if any(i.done == wanted_done for i in find(lst, name))]
        found = changeable if len(changeable) == 1 else found
    if not found:
        raise Refusal(f"no item matching {name!r} on any list")
    if len(found) > 1:
        where = "; ".join(f"{lst.slug}: {', '.join(i.text for i in find(lst, name))}"
                          for _, lst in found)
        raise Refusal(f"{name!r} is on several lists ({where}). Name the list.")
    return found[0]


def _list_and_items(lists: list[tuple[str, FamilyList]], words: list[str], *,
                    every: bool = False) -> tuple[str, list[str]]:
    """The list a command names first, if any, and the items after it.

    Refuses a command without items, unless `every` (`--all`) says that a
    list alone means all of them.
    """
    names = [" ".join(w.split()) for w in words if w.strip()]
    first = names[0] if names else ""
    if first.casefold() == CALENDAR_NAME:
        slug = names.pop(0).casefold()
    elif any(lst.slug == first for _, lst in lists):
        slug = names.pop(0)
    else:
        slug = ""
    if not names and not (every and slug):
        raise Refusal("name at least one item")
    return slug, names


def delete(vault: Path, config, slug: str, actor: str, *, even_open: bool,
           readable: Callable[[str], bool] = _every_list) -> dict:
    """Delete a list, so a list nobody needs is gone instead of left empty.

    Open items are what someone still meant to do, so a list with any is
    deleted only with `--yes`; the refusal names them, for the caller to
    ask whoever wanted the list gone. The archive stays: it is the record
    of what was bought, and a list started again under the same name
    finds its known items there.
    """
    path, lst = _find_list(vault, slug, readable)

    def _delete(prior: str) -> None:
        current = read_list(prior, path=path)
        if current.open_items and not even_open:
            open_items = current.open_items
            count = "1 open item" if len(open_items) == 1 else f"{len(open_items)} open items"
            raise ValueError(f"{current.title} still has {count}: "
                             f"{'; '.join(i.text for i in open_items)}. "
                             "Delete it with them: add --yes")
        return None
    return _commit(config, path, _delete, actor, f"deleted the list {lst.title}")


def _people(vault: Path, config, names: list[str]) -> list:
    if not names:
        return []
    known = load_people(vault, shared_bucket(config)) or []
    found = []
    for name in names:
        person = resolve(name, known)
        if person is None:
            names_known = ", ".join(p.first_name for p in known) or "(none declared)"
            raise Refusal(f"nobody called {name!r} in the family. People: {names_known}")
        found.append(person)
    return found


def _commit(config, path: str, transform, actor: str,
            said: str | Callable[[], str]) -> dict:
    """Commit `transform` of `path` as `actor` and print what happened.

    `said` may be a function, for an edit that only knows what it did once
    the transform has met the current file.
    """
    def _said() -> str:
        return said() if callable(said) else said

    written: dict = {}

    def _recorded(prior: str) -> str | None:
        written["after"] = transform(prior)
        return written["after"]
    result = update_memory(config, path, _recorded, actor=actor, kind=KIND,
                           describe=lambda before, after: change_subject(actor, path, _said()))
    if "error" in result:
        return result
    if not result.get("committed"):
        print(_said() or "no change")
        return {"ok": True, "committed": False, "path": path, "summary": _said()}
    # A transform answering None deleted the list: there is no page to link.
    page = "" if written.get("after", "") is None else go_page(path)
    return told(config, path, _said(), actor, page=page, pending=bool(result.get("pending")))


# ── Small things ─────────────────────────────────────────────────────────

def _vault(config) -> Path | None:
    data_dir = (config or {}).get("data_dir")
    vault = vault_path_for(Path(data_dir)) if data_dir else None
    return vault if vault and vault.exists() else None


def _language(config) -> str:
    stack_cfg = (config or {}).get("stack") or {}
    return (stack_cfg.get("core") or {}).get("language") or ""


def _actor(value: str) -> str:
    """`@homer:example.org` or `homer` as the name a commit is authored by."""
    return (value or "").strip().split(":")[0].lstrip("@") or "someone"


def _rel(vault: Path, file: Path) -> str:
    return file.relative_to(vault).as_posix()
