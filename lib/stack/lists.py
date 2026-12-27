"""The family's lists: one Markdown file each, one checkbox per item.

A list lives at `<bucket>/lists/<slug>.md`. The file name is the slug. The
frontmatter says what the list is. For a store it also gives the order of
its sections, which is the order the family walks through the store:

    ---
    type: list
    title: Einkaufsliste
    description: Was wir im Supermarkt brauchen
    topics:
      - einkaeufe-besorgungen
    sections:
      - Gemüse & Obst
      - Milchprodukte & Eier
    ---

    ## Gemüse & Obst
    - [ ] Äpfel

    ## Milchprodukte & Eier
    - [ ] Joghurt [Marge](../people/marge.md) 📅 2026-10-14

Every item is the same line, on a list and in a record's summary. It has a
checkbox, what the family wrote and the fields at the end. A link to someone
in `<bucket>/people/` assigns the item to them. Any other link into the
vault names the record the item came from. `📅` is the day it is due and `✅`
the day it was ticked.

Those two are the Obsidian Tasks plugin's fields, because its queries then
work on these files as they are. Links are relative Markdown links, the one
syntax Obsidian, Forgejo and the memory pages all follow (ADR-017 §3).

Only the trailing run of links and dates are fields. A link inside the
sentence ("Call [Homer](...) about the car") stays part of the text. An
unknown field (another Tasks emoji) ends the run. Nothing the family wrote
is therefore reinterpreted or dropped.

Edits are line edits. A family member may write anything else into a list
file in Obsidian or Forgejo, such as a note under a heading or a sub-item.
Inserting an item touches only the lines it adds.

Pure functions, no I/O: the memory stacklet reads and commits the
files. Lives in the framework because the readers span stacklets: the
archivist files action items, the memory commands change lists, the
memory pages show them.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field, replace

from .cards import CARD_ID, CARD_KINDS, new_card_id
from .cards.list_match import best_matches
from .frontmatter import FrontmatterError, dump, parse, with_field
from .people import person_path

LISTS_DIR = "lists"
ARCHIVE_DIR = "archive"

DUE = "📅"
DONE = "✅"

_ISO_DAY = r"\d{4}-\d{2}-\d{2}"

# A checkbox line, open or done, at any indentation: Obsidian keeps
# sub-items as indented lines. Group 3 is the status character, " " for
# open and "x" for done; Obsidian Tasks has more (`-` cancelled, `/` in
# progress), which are kept as they are.
_ITEM = re.compile(r"^(\s*)([-*+]) \[(.)\] (.*?)\s*$")

# The trailing fields, matched one at a time from the end of the line.
_TRAILING_LINK = re.compile(r"\s*\[([^\]]+)\]\(([^)\s]+)\)$")
_TRAILING_DUE = re.compile(rf"\s*{DUE}\s*({_ISO_DAY})$")
_TRAILING_DONE = re.compile(rf"\s*{DONE}\s*({_ISO_DAY})$")

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")

# `<bucket>/people/<id>.md`: a declared person (stack.people).
_PERSON_PATH = re.compile(r"^[^/]+/people/([^/]+)\.md$")


# What a list is for decides what happens to an item over time
# (`kind` in the frontmatter, the family memory's field for the variant
# of a type). A todo list hands a ticked item to its archive the night
# after; a checklist (packing, the weekly chores) keeps its ticks until
# it is reset; a calendar keeps its entries in date order, and an entry
# leaves the day after its date, ticked or not. A list's archive is the
# fourth kind, made by the nightly move and never by hand: every item in
# it is over, ticked or not, so a calendar's past appointments in it are
# not read as open.
TODO = "todo"
CHECKLIST = "checklist"
CALENDAR = "calendar"
ARCHIVE = "archive"
KINDS = (TODO, CHECKLIST, CALENDAR)


class ListError(ValueError):
    """A file that is not a list, or whose frontmatter does not parse."""


# ── Items ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Link:
    """A link in an item's fields: what it reads as, and the vault path it names.

    `target` is relative to the vault root (`family/people/homer.md`),
    so an item keeps its links when it moves to another file.
    """

    label: str
    target: str

    @property
    def person(self) -> str:
        """The id of the person the link names, or "" for a record."""
        m = _PERSON_PATH.match(self.target)
        return m[1] if m else ""


@dataclass(frozen=True)
class Item:
    """One checkbox line.

        >>> item = parse_item("- [ ] Joghurt [Marge](../people/marge.md) 📅 2026-10-14",
        ...                   path="family/lists/einkaufsliste.md")
        >>> item.text, item.people, item.due
        ('Joghurt', ('marge',), '2026-10-14')

    `section` is the heading the item sits under ("" above the first
    one) and `line` its line number in the body it was read from; both
    are set by `read_list`, not by `parse_item`.
    """

    text: str
    done: bool = False
    links: tuple[Link, ...] = ()
    due: str = ""
    done_on: str = ""
    section: str = ""
    status: str = " "
    indent: str = ""
    line: int = -1

    @property
    def people(self) -> tuple[str, ...]:
        """The ids of the people the item is assigned to, in the order written."""
        return tuple(link.person for link in self.links if link.person)

    @property
    def sources(self) -> tuple[str, ...]:
        """The vault paths of the records the item came from."""
        return tuple(link.target for link in self.links if not link.person)


def person_link(person_id: str, label: str, *, bucket: str) -> Link:
    """The link that assigns an item to a declared person."""
    return Link(label, person_path(person_id, bucket))


def action_item(ai, *, source: Link | None = None) -> Item | None:
    """An action item the classifier extracted, as a list item; None for an empty one.

    The classifier answers `{"action": ..., "due": ...}` or a plain
    string. A due date that is not a day ("next week") stays in the text,
    because `📅` takes only a day. `source` links the record it came from.
    """
    if isinstance(ai, str):
        action, due = ai.strip(), ""
    elif isinstance(ai, dict):
        action = str(ai.get("action") or "").strip()
        due = str(ai.get("due") or "").strip()
    else:
        return None
    if not action:
        return None
    if due.lower() in ("null", "none", "n/a"):
        due = ""
    if due and not re.fullmatch(_ISO_DAY, due):
        action, due = f"{action} ({due})", ""
    return Item(" ".join(action.split()), due=due, links=(source,) if source else ())


def parse_item(line: str, *, path: str) -> Item | None:
    """The item on a checkbox line, or None for any other line.

    `path` is the vault path of the file the line is in, so a relative
    link resolves to the vault path it names.
    """
    m = _ITEM.match(line)
    if not m:
        return None
    indent, status, rest = m[1], m[3], m[4]
    links: list[Link] = []
    due = done_on = ""
    while True:
        if (f := _TRAILING_DUE.search(rest)) and not due:
            due = f[1]
        elif (f := _TRAILING_DONE.search(rest)) and not done_on:
            done_on = f[1]
        elif (f := _TRAILING_LINK.search(rest)) and (target := _vault_target(f[2], path)):
            links.insert(0, Link(f[1], target))
        else:
            break
        rest = rest[:f.start()]
    return Item(text=rest.strip(), done=status in "xX", links=tuple(links),
                due=due, done_on=done_on, status=status, indent=indent)


def format_item(item: Item, *, path: str) -> str:
    """The checkbox line for an item in the file at vault path `path`."""
    status = item.status if item.status not in " xX" else ("x" if item.done else " ")
    parts = [f"{item.indent}- [{status}] {item.text}"]
    parts += [f"[{link.label}]({_relative(link.target, path)})" for link in item.links]
    if item.due:
        parts.append(f"{DUE} {item.due}")
    if item.done_on:
        parts.append(f"{DONE} {item.done_on}")
    return " ".join(parts)


def _vault_target(href: str, path: str) -> str:
    """The vault path a link names, or "" for a link out of the vault.

    A link to a web page (an online shop) stays part of the item's text.
    `/family/...`, a vault path from its root, is read the same as a
    relative one.
    """
    if "://" in href or href.startswith(("mailto:", "#")) or not href.endswith(".md"):
        return ""
    joined = href.lstrip("/") if href.startswith("/") \
        else posixpath.join(posixpath.dirname(path), href)
    target = posixpath.normpath(joined)
    return "" if target.startswith("..") else target


def _relative(target: str, path: str) -> str:
    return posixpath.relpath(target, posixpath.dirname(path) or ".")


# ── Lists ────────────────────────────────────────────────────────────────

@dataclass
class FamilyList:
    """What a list file says: its frontmatter and its items, in file order."""

    slug: str
    title: str
    description: str = ""
    topics: list[str] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    kind: str = TODO

    @property
    def open_items(self) -> list[Item]:
        """The items still to do; an archive has none, ticked or not."""
        if self.kind == ARCHIVE:
            return []
        return [i for i in self.items if not i.done]


_TOPIC_LIST_DESCRIPTION = {
    "de": "Was für {title} noch zu tun ist",
    "en": "What is still to do for {title}",
}


def topic_list_description(title: str, language: str) -> str:
    """The description of a list started for a topic, in the household language.

    A list the archivist or the move from `todos.md` starts has no
    description a person wrote, and a list picked by its name alone
    gets items that belong elsewhere.
    """
    code = (language or "").strip().lower()[:2]
    return _TOPIC_LIST_DESCRIPTION.get(code, _TOPIC_LIST_DESCRIPTION["en"]).format(title=title)


# The calendar the archivist starts when the family has none, in the
# household language.
_CALENDAR = {
    "de": ("termine", "Termine", "Termine der Familie, jeder mit Datum"),
    "en": ("dates", "Dates", "The family's dates, each with its day"),
}


def _calendar_names(language: str) -> tuple[str, str, str]:
    return _CALENDAR.get((language or "").strip().lower()[:2], _CALENDAR["en"])


def calendar_slug(language: str) -> str:
    return _calendar_names(language)[0]


def calendar_title(language: str) -> str:
    return _calendar_names(language)[1]


def calendar_description(language: str) -> str:
    return _calendar_names(language)[2]


def list_path(slug: str, *, bucket: str) -> str:
    """The vault path of the list `slug` in `bucket`."""
    return f"{bucket}/{LISTS_DIR}/{slug}.md"


def _unreadable(fm: dict) -> str:
    """What keeps a list file from being read; "" when nothing does.

    The list's schema (`schemas/cards/list.json` in the memory stacklet)
    is the whole rule, and the format check holds every card to it. A
    reader needs only a title, and lists where it iterates.
    """
    if not str(fm.get("title") or "").strip():
        return "missing required field for `list`: `title`"
    for key in ("topics", "sections"):
        if key in fm and not isinstance(fm[key], list):
            return f"field `{key}` must be a list, got {type(fm[key]).__name__}"
    return ""


def read_list(text: str, *, path: str) -> FamilyList:
    """The list in a file's text, or `ListError` when it is not one."""
    try:
        fm = parse(text)
    except FrontmatterError as e:
        raise ListError(f"{path}: frontmatter does not parse: {e}") from e
    if fm.get("type") != "list":
        raise ListError(f"{path}: not a list (type: {fm.get('type') or 'missing'})")
    if problem := _unreadable(fm):
        raise ListError(f"{path}: {problem}")
    kind = str(fm.get("kind") or TODO)
    if kind not in CARD_KINDS["list"]:
        raise ListError(f"{path}: kind is {kind!r}, not one of {', '.join(CARD_KINDS['list'])}")

    items: list[Item] = []
    section = ""
    for n, line in enumerate(_body(text).splitlines()):
        if h := _HEADING.match(line):
            section = h[2] if len(h[1]) > 1 else ""
        elif item := parse_item(line, path=path):
            items.append(replace(item, section=section, line=n))
    return FamilyList(
        slug=posixpath.splitext(posixpath.basename(path))[0],
        title=str(fm.get("title") or ""),
        description=str(fm.get("description") or ""),
        topics=list(fm.get("topics") or []),
        sections=list(fm.get("sections") or []),
        items=items,
        kind=kind,
    )


def new_list(title: str, *, path: str, description: str = "", topics: list[str] | None = None,
             sections: list[str] | None = None, kind: str = TODO) -> str:
    """The text of a new, empty list file at `path`; a todo list leaves `kind` out.

    Its card id is made here, once (`stack.cards.new_card_id`): the list's
    slug, or for an archive the list's slug and month.
    """
    fm = {"type": "list", CARD_ID: new_card_id("list", path), "title": title,
          "description": description,
          "topics": list(topics or []), "sections": list(sections or [])}
    if kind != TODO:
        fm["kind"] = kind
    return f"---\n{dump(fm)}\n---\n"


# ── Changing a list ──────────────────────────────────────────────────────

def set_details(text: str, *, title: str | None = None, description: str | None = None,
                topics: list[str] | None = None, sections: list[str] | None = None,
                kind: str | None = None) -> str:
    """The list text with its frontmatter changed; `None` leaves a field as it is.

    New `sections` are the new walking order: the body's section blocks
    are put in that order, a block the order does not name after them.
    Everything inside a block stays as it is.
    """
    fm = parse(text)
    for key, value in (("title", title), ("description", description),
                       ("topics", topics), ("sections", sections)):
        if value is not None:
            fm[key] = value
    if kind == TODO:
        fm.pop("kind", None)
    elif kind is not None:
        fm["kind"] = kind
    lines = _body(text).splitlines()
    if sections is not None:
        lines = _in_walking_order(lines, sections)
    return _join(f"---\n{dump(fm)}\n---\n", lines)


def left_out(lst: FamilyList, order: list[str]) -> dict[str, int]:
    """The sections holding items that a new walking order leaves out, with their counts.

    `set_details` keeps a block the order does not name, but the list
    then no longer knows its heading: nothing is added under it and the
    agent cannot name it. Ticked items count, because they are on the list
    until the archive takes them.
    """
    named = {s.casefold() for s in order}
    counts: dict[str, int] = {}
    for item in lst.items:
        if item.section and item.section.casefold() not in named:
            counts[item.section] = counts.get(item.section, 0) + 1
    return counts


def _in_walking_order(lines: list[str], order: list[str]) -> list[str]:
    """Body lines with their `##` blocks sorted by `order`, the preamble first."""
    starts = [n for n, ln in enumerate(lines) if (h := _HEADING.match(ln)) and len(h[1]) > 1]
    if not starts:
        return lines
    preamble = lines[:starts[0]]
    blocks = [lines[a:b] for a, b in zip(starts, [*starts[1:], len(lines)])]
    rank = {name.casefold(): n for n, name in enumerate(order)}

    def position(block: list[str]) -> int:
        return rank.get(_HEADING.match(block[0])[2].casefold(), len(rank))
    out = _trimmed(preamble)
    for block in sorted(blocks, key=position):
        out += ([""] if out else []) + _trimmed(block)
    return out


def _trimmed(lines: list[str]) -> list[str]:
    """`lines` without the blank lines at their end."""
    return lines[:_after_last_content(lines, 0, len(lines))]


# ── Adding an item ───────────────────────────────────────────────────────

def insert_item(text: str, item: Item, *, path: str) -> str:
    """The list text with `item` added at the end of its section.

    A section that has no heading yet gets one, placed in the order the
    list's `sections` give; a section the list does not name goes after
    all the others. An item without a section goes above the first
    heading, where nothing has to be named to find it; on a calendar,
    before the first entry dated later, so the next date is on top.
    Every other line stays as it is.
    """
    return _insert_line(text, format_item(item, path=path), item, path=path)


def move_item(text: str, item: Item, section: str, *, path: str) -> str:
    """The list text with `item` under the heading `section` of the same list.

    One change of the file: the item's line is taken out, with the lines
    indented under it and a heading it leaves empty, and put back at the
    end of `section`, which gets a heading if it has none. The lines move
    as they were written, so the item's tick, people, date and links, and
    its sub-items, cannot change on the way. Only the item's own indent
    goes: a sub-item moved under a heading is an item of its own there.
    `item` is as `read_list` read it from `text`, so its line number
    points at it.
    """
    lines = _body(text).splitlines()
    end = _block_end(lines, item.line)
    block = [ln.removeprefix(item.indent) for ln in lines[item.line:end]]

    def drop_sub_items(body: list[str]) -> None:
        del body[item.line + 1:end]
    rest = remove_item(_edit_body(text, drop_sub_items), item)
    return _insert_line(rest, "\n".join(block), replace(item, section=section), path=path)


def _block_end(lines: list[str], start: int) -> int:
    """The line after the item at `start` and the lines indented deeper under it."""
    def depth(line: str) -> int:
        return len(line) - len(line.lstrip())
    n = start + 1
    while n < len(lines) and lines[n].strip() and depth(lines[n]) > depth(lines[start]):
        n += 1
    return n


def _insert_line(text: str, line: str, item: Item, *, path: str) -> str:
    """`insert_item` for lines already written (`line`, one or several joined
    by newlines): `item` says where they go."""
    head, body = _split(text)
    lines = body.splitlines()
    fm = parse(text)
    sections = list(fm.get("sections") or [])

    if not item.section:
        first = next((n for n, ln in enumerate(lines) if _HEADING.match(ln)), len(lines))
        if fm.get("kind") == CALENDAR and item.due and \
                (later := _first_dated_after(lines, first, item.due, path)) is not None:
            return _join(head, lines[:later] + [line] + lines[later:])
        at = _after_last_content(lines, 0, first)
        return _join(head, lines[:at] + [line] + _gap_before(lines, at))

    start = _heading_line(lines, item.section)
    if start is not None:
        end = _section_end(lines, start)
        at = _after_last_content(lines, start + 1, end)
        return _join(head, lines[:at] + [line] + lines[at:])

    at = _new_heading_position(lines, item.section, sections)
    block = [f"## {item.section}", line]
    before = [""] if at > 0 and lines[at - 1].strip() else []
    after = [""] if at < len(lines) else []
    return _join(head, lines[:at] + before + block + after + lines[at:])


def _first_dated_after(lines: list[str], end: int, due: str, path: str) -> int | None:
    """The first line before `end` with an item dated after `due`, or undated."""
    for n in range(end):
        other = parse_item(lines[n], path=path)
        if other and (not other.due or other.due > due):
            return n
    return None


def _heading_line(lines: list[str], section: str) -> int | None:
    want = section.casefold()
    for n, ln in enumerate(lines):
        h = _HEADING.match(ln)
        if h and len(h[1]) > 1 and h[2].casefold() == want:
            return n
    return None


def _section_end(lines: list[str], start: int) -> int:
    """The line after the section that starts at heading `start`."""
    for n in range(start + 1, len(lines)):
        if _HEADING.match(lines[n]):
            return n
    return len(lines)


def _after_last_content(lines: list[str], start: int, end: int) -> int:
    """The position after the last non-blank line in `lines[start:end]`."""
    at = end
    while at > start and not lines[at - 1].strip():
        at -= 1
    return at


def _gap_before(lines: list[str], at: int) -> list[str]:
    """The lines from `at` on, with one blank line before a heading that follows."""
    rest = lines[at:]
    if rest and _HEADING.match(rest[0]):
        return [""] + rest
    return rest


def _new_heading_position(lines: list[str], section: str, order: list[str]) -> int:
    """Where a new heading for `section` goes: before the next section in `order`."""
    later = [s.casefold() for s in _after(order, section)]
    for n, ln in enumerate(lines):
        h = _HEADING.match(ln)
        if h and len(h[1]) > 1 and h[2].casefold() in later:
            return n
    return len(lines)


def _after(order: list[str], section: str) -> list[str]:
    """The sections that come after `section` in `order`; [] if it is not there."""
    folded = [s.casefold() for s in order]
    if section.casefold() not in folded:
        return []
    return order[folded.index(section.casefold()) + 1:]


# ── Changing an item ─────────────────────────────────────────────────────

def find(lst: FamilyList, name: str) -> list[Item]:
    """The items `name` means, at the first level that matches anything.

    The levels are in `list_match.best_matches`. Several matches at one
    level are the caller's to resolve, by asking for more of the item's
    words; a guess would tick the wrong thing.
    """
    return best_matches(lst.items, name, lambda item: item.text)


def set_done(text: str, item: Item, *, done: bool, today: str, path: str) -> str:
    """The list text with `item` ticked on `today`, or opened again."""
    changed = replace(item, done=done, status="x" if done else " ",
                      done_on=today if done else "")

    def edit(lines: list[str]) -> None:
        lines[item.line] = format_item(changed, path=path)
    return _edit_body(text, edit)


def rename_item(text: str, item: Item, new_text: str, *, path: str) -> str:
    """The list text with the words of `item` changed to `new_text`.

    The item keeps its section, its people, its due day and its tick.
    Only the words of its line change.
    """
    changed = replace(item, text=new_text)

    def edit(lines: list[str]) -> None:
        lines[item.line] = format_item(changed, path=path)
    return _edit_body(text, edit)


def remove_item(text: str, item: Item) -> str:
    """The list text without `item`'s line, and without a section heading it leaves empty.

    A `#` heading is not a section (`read_list`), so it stays: it is a
    title someone wrote, not a heading the list made.
    """
    def edit(lines: list[str]) -> None:
        del lines[item.line]
        start = next((n for n in range(item.line - 1, -1, -1) if _HEADING.match(lines[n])), None)
        if start is None or len(_HEADING.match(lines[start])[1]) == 1:
            return
        end = _section_end(lines, start)
        if not any(ln.strip() for ln in lines[start + 1:end]):
            del lines[start:end]
    return _edit_body(text, edit)


def relink(text: str, old: str, new: str, *, path: str) -> str:
    """The list text with every link to vault path `old` pointing at `new`.

    A record is renamed when a refile gives it a better title; the items
    it put on a list keep linking to it.
    """
    for item in read_list(text, path=path).items:
        if old in (link.target for link in item.links):
            moved = replace(item, links=tuple(replace(link, target=new) if link.target == old
                                              else link for link in item.links))

            def edit(lines: list[str], at: int = item.line, line: str = format_item(moved, path=path)) -> None:
                lines[at] = line
            text = _edit_body(text, edit)
    return text


# ── The archive ──────────────────────────────────────────────────────────
#
# A ticked item stays on its list for the rest of the day ("did we get
# eggs?") and moves to the list's archive the night after, one file per
# month: `<bucket>/lists/archive/<slug>/<YYYY-MM>.md`. The list then holds
# only what is still open. The archive keeps the line as it was, section
# included, and is where the household's known items come from. It is a
# list of `kind: archive`: everything in it is over.

def archive_path(slug: str, month: str, *, bucket: str) -> str:
    """The archive file for the items of list `slug` ticked in `month` (`YYYY-MM`)."""
    return f"{bucket}/{LISTS_DIR}/{ARCHIVE_DIR}/{slug}/{month}.md"


def stamp_ticks(text: str, *, path: str, today: str) -> str:
    """The list text with today's date on every ticked item that has none.

    An item ticked by hand in Obsidian or Forgejo carries no `✅` date;
    stamping it on the first night gives it the day after on the list,
    like any other tick.
    """
    for item in read_list(text, path=path).items:
        if item.done and not item.done_on:
            text = set_done(text, item, done=True, today=today, path=path)
    return text


def over(lst: FamilyList, today: str) -> list[Item]:
    """The items that leave the list tonight, for its archive.

    An item ticked before `today`, and on a calendar also an entry dated
    before `today`: the day after an appointment it is over, whether
    anyone ticked it or not. An item ticked today stays, and a checklist
    keeps every tick until it is reset.
    """
    if lst.kind == CHECKLIST:
        return []
    return [i for i in lst.items
            if (i.done and i.done_on and i.done_on < today)
            or (lst.kind == CALENDAR and i.due and i.due < today)]


def as_archive(text: str) -> str:
    """An archive file's text saying `kind: archive`, every other byte as it was.

    The nightly move writes it on every archive it adds to, and migration
    `memory/0006` on the archives written before archives had a kind.
    """
    if parse(text).get("kind") == ARCHIVE:
        return text
    return with_field(text, "kind", ARCHIVE)


def archive_month(item: Item) -> str:
    """The month (`YYYY-MM`) an item is archived under: when it was ticked, else its date."""
    return (item.done_on or item.due)[:7]


def archive_over(text: str, archives: dict[str, str], *, path: str, today: str,
                 bucket: str) -> tuple[str, dict[str, str], list[Item]]:
    """Move the items that are `over` from a list into its archive.

    `archives` maps an archive path to its current text ("" or missing
    for a month with no file yet). Returns the list text, the archive
    texts that changed, and the items moved.
    """
    lst = read_list(text, path=path)
    moving = over(lst, today)
    changed: dict[str, str] = {}
    for item in moving:
        month = archive_month(item)
        target = archive_path(lst.slug, month, bucket=bucket)
        current = changed.get(target) or archives.get(target) or \
            new_list(f"{lst.title}, {month}", path=target, sections=lst.sections, kind=ARCHIVE)
        changed[target] = insert_item(as_archive(current), item, path=target)
    # Last line first, so removing one item never moves the lines of the next.
    for item in sorted(moving, key=lambda i: i.line, reverse=True):
        text = remove_item(text, item)
    return text, changed, moving


# ── Known items ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Known:
    """Where an item was last seen: the list, its section and its spelling."""

    slug: str
    section: str
    text: str


def known_items(lists: list[tuple[str, FamilyList]]) -> dict[str, Known]:
    """Every item the household has had on these lists, by its text in any case.

    `lists` pairs a list's slug with a list or one of its archive files.
    An item open on a list now is where it lives; otherwise the most
    recent tick wins, so an item bought somewhere else lately follows.
    An archived entry nobody ticked counts from its date: it is over.
    """
    seen: dict[str, tuple[str, Known]] = {}
    for slug, lst in lists:
        open_now = {id(i) for i in lst.open_items}
        for item in lst.items:
            rank = "9999-99-99" if id(item) in open_now else (
                item.done_on or item.due or "0000-00-00")
            key = item.text.casefold()
            if key not in seen or rank > seen[key][0]:
                seen[key] = (rank, Known(slug, item.section, item.text))
    return {key: known for key, (_, known) in seen.items()}


# ── File text ────────────────────────────────────────────────────────────

def _split(text: str) -> tuple[str, str]:
    """(frontmatter block with its delimiters and blank line, body)."""
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end < 0:
        return "", text
    head = text[:end + len("\n---\n")]
    return head, text[len(head):].lstrip("\n")


def _body(text: str) -> str:
    return _split(text)[1]


def _edit_body(text: str, edit) -> str:
    """`text` with its body lines changed in place by `edit`."""
    head, body = _split(text)
    lines = body.splitlines()
    edit(lines)
    return _join(head, lines)


def _join(head: str, lines: list[str]) -> str:
    body = "\n".join(lines).strip("\n")
    if not body:
        return head
    return f"{head}\n{body}\n" if head else f"{body}\n"
