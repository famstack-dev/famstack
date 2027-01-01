"""The command table: what familiar knows about each `stack` command, read once per line.

Stacky has one tool, `stack`, and runs the family's CLI with it
(`familiar.toolbox.tools`). Several parts of the runtime need to know what a
command line means. The status line says what it does ("Adding it to the
Shopping list"). The loop runs changes one after another and reads
together. The runtime adds who asked (`--as marge`). It also tells the
person what a change did ("Milk is on the Shopping list.").

This module parses a line
once, against one table, because they must all agree.

    table = CommandTable.discover([stacklets_dir], familiar_dir / "status", tool="stack")
    command = table.parse("memory list add groceries Milk", names={"groceries": "Shopping"})
    command.read                 # False: it changes something
    command.list, command.items  # ("Shopping", ("Milk",))
    command.actor                # "--as": the runner adds "--as marge"
    command.status_line("en")    # "Adding it to the Shopping list"
    command.sentence(True, "en") # "Milk is on the Shopping list."

Why one table, declared in data
-------------------------------

When several modules each knew some of famstack's command grammar, two
parsers disagreed: `memory list add Shopping
Milk` got the status line of a read ("Going through the lists…") and the
outcome of a change ("Milk is on the Shopping list."). Now the
grammar is data, next to each command's status line. familiar's own data is
in `status/<stacklet>.toml`. A stacklet ships its data in
`cli/status.toml`. The runtime knows no command by name:

    ["list add"]                        # after `stack memory`
    takes = "list items"                # a list's name, then its items
    list_left_out_with = "--topic"      # with this option no list is named
    en = "Adding it to the {list} list"                     # the status line
    done = {en = "{items} is on the {list} list."}           # what it did
    failed = {en = "I could not put {items} on the {list} list."}

| Field | Meaning |
|---|---|
| `kind` | what the command does, see below. Absent: `action` |
| `runtime = true` | a command of the runtime itself that is run as a read, whatever its kind (`aloud`) |
| `repairs` | on a read: the change whose failure it repairs when it works (`familiar.toolbox.changes`) |
| `takes` | what follows: `rest`, `list`, `list items`, `items`. Absent: options only |
| `timed = true` | an entry of the calendar kind, which can start with its time: its words are one item (`whole_entry`) |
| `flags` | the options that take no value, of this command and the longer ones: the word after one belongs to an item |
| `list_left_out_with` | the option that means the line names no list |
| `actor` | the option the runtime adds with the person who asked (`--as`, `--by`) |
| `refuse` | `{option, reason}`: an option the agent may not pass |
| `en`, `de`, ... | the status line, with `{rest}` and `{list}` |
| `done`, `done_many`, `failed` | what the runtime tells after a change, and its line in the receipt (`familiar.toolbox.changes`) |
| `done_all`, `failed_all` | the same for a line with `--all` that names no item, such as `memory list tick groceries --all` |
| `identity = "all"` | a change is known by all its words, not only its free text. Options count too |
| `whole = true` | a list read: a text room shows the list whole, as written |
| `picture = true` | a read whose first line can be a picture for the model (`familiar.toolbox.pictures`) |
| `exact_with` | the option without which a line names its change only loosely (`familiar.toolbox.changes`) |

The bot may have no access to a stacklet's folder. Then the host copies the
data into one JSON file, which `CommandTable.discover` takes as `granted`.

The kind of a command
---------------------

| `kind` | The command |
|---|---|
| `memory` | reads the family's own things: cards, documents, lists, reminders |
| `facts` | reads things that do not change, on the house's machine |
| `live` | reads data that changes, such as a web search or the state of a lamp |
| `action` | changes something |

A command **reads** when its kind is `memory`, `facts` or `live`, or when it
has `runtime`. For a read nothing is told, and it may run alongside others.
An unknown kind counts as `action`. The former key `read` has no effect. The
log names an entry with either of them once.

A kind grants nothing. The host API decides what the agent may run.

How a line is matched
---------------------

A line's words, after `stack`, are matched against the table's keys, the
longest first: `memory list add groceries Donuts` has the prefixes
`memory list add` and `memory list`. The **entry** of the command is the
longest prefix whose `takes` admits what follows it.

`memory list` takes nothing. Because of this, it is the entry of
`memory list` alone. An unknown verb such as `memory list sort groceries`
has no entry. Each field is read where it means something:

- `kind`, `takes` and the sentences from the entry. A line with no entry
  (an unknown command) is run and told as a change, with the general
  sentences of the `"*"` entry: "Done.". It is no `known_change`,
  because it can be a read. The receipt leaves it out, and it can run again.
- `actor` and `refuse` from the longest prefix that declares
  them. Thus `["list"] actor = "--as"` covers every list verb.
- The status line from the longest prefix whose line can be filled. For
  example, an add to a list the line does not name reads "Going through
  the lists…".

A line with `--help` or `-h` only asks how a command works: a read.

The list a command names is the family's title for it when `names` (slug
-> title) knows the word as a slug or a title. Thus "groceries" and
"Shopping" both give "Shopping". Otherwise the list is the word
as written, when items follow it. A single word is an item: `memory list add Donuts`
names no list, and goes where donuts were last bought.

With `--all` a single word is the list: `memory list tick camping --all` is
for every item on it. The CLI reads a word that names no list as an item. The
`change_list` tool looks the list up before such a line runs. A refused `stack`
line keeps the word as an item (`familiar.toolbox.tools`).
"""

from __future__ import annotations

import json
import logging
import re
import shlex
import tomllib
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path

from ..kernel import LANGUAGES

__all__ = ["ANY", "OWN_STATUS", "Command", "CommandTable", "command_argv"]

# The entry of no command: the general status line and sentences.
ANY = "*"
# familiar's own command data. `agent.toml` holds the bot's own commands.
# `<stacklet>.toml` holds a stacklet's commands, keyed after the stacklet's name.
OWN_STATUS = Path(__file__).resolve().parents[2] / "status"
# The file of the bot's own commands, whose keys carry no stacklet name.
_OWN_COMMANDS = "agent.toml"
# The option that makes a line without items mean every item of its list.
_EVERY_ITEM = "--all"
# A word that is only a time: "9:30".
_CLOCK = re.compile(r"\d{1,2}:\d{2}")
# The kinds of a command that only reads, and the kind of one that changes something.
_READING_KINDS = ("memory", "facts", "live")
_ACTION = "action"

_log = logging.getLogger("agent.commands")


class CommandTable:
    """Every command familiar knows, by its words: `"memory list add"` -> its entry.

    `tool` is the name of the one tool that runs the command lines. The
    adapter gives it (`Settings.tool`). A line may start with it, and the
    table reads the line without it.

        table = CommandTable({"memory find": {"kind": "memory", "takes": "rest",
                                              "en": "Looking for “{rest}”…"}}, tool="stack")
        table.parse("stack memory find Bart Zeichnung").status_line("en")
        # "Looking for “Bart Zeichnung”…"
    """

    def __init__(self, entries: dict[str, dict], *, tool: str):
        self.entries = {key: entry for key, entry in entries.items() if isinstance(entry, dict)}
        self.tool = tool

    @classmethod
    def discover(cls, roots: list[Path], own: Path = OWN_STATUS, *, tool: str,
                 granted: Path | None = None) -> CommandTable:
        """The entries of three sources, a later one over an earlier one.

        First come familiar's own in `own`. Then comes each stacklet's
        `cli/status.toml` under `roots`. The file `granted` comes last.
        `granted` is the JSON file the host writes: the entries of the
        granted stacklets, each under its whole command ("web ask").

        A stacklet's entry goes field by field over familiar's. Thus a
        stacklet that ships its own status line keeps familiar's sentences
        and grammar."""
        entries = _read(own / _OWN_COMMANDS)
        kept = [(p.stem, p) for p in sorted(own.glob("*.toml")) if p.name != _OWN_COMMANDS]
        shipped = [(p.parent.parent.name, p)
                   for root in roots for p in sorted(root.glob("*/cli/status.toml"))]
        tables = [{f"{stacklet} {key}": entry for key, entry in _read(path).items()}
                  for stacklet, path in [*kept, *shipped]]
        if granted:
            tables.append(_read_granted(granted))
        for table in tables:
            for key, entry in table.items():
                entries[key] = {**entries.get(key, {}), **entry}
        for key, entry in entries.items():
            _report_kind(key, entry)
        return cls(entries, tool=tool)

    def parse(self, line: str, names: dict[str, str] | None = None) -> Command:
        """The line, read once: its entry, the list it names, its items, whether it reads.

        `names` turns a list's slug or title into the family's title.

            table.parse("memory list add groceries Milk Eggs", {"groceries": "Shopping"})
            # Command(key="memory list add", list="Shopping", items=("Milk", "Eggs"), ...)
        """
        words = self.words_of(line)
        prefixes = [(" ".join(words[:n]), self.entries[" ".join(words[:n])])
                    for n in range(len(words), 0, -1) if " ".join(words[:n]) in self.entries]
        readings = tuple(_reading(key, entry, words, names or {}) for key, entry in prefixes)
        entry = next((r for r in readings if r.fits), None)
        return Command(line=line, words=tuple(words), reading=entry, readings=readings,
                       general=self.entries.get(ANY, {}))

    def actor_options(self) -> set[str]:
        """Every option the table declares for who asked: {"--as", "--by"}."""
        return {str(entry["actor"]) for entry in self.entries.values() if entry.get("actor")}

    def command_line(self, name: str, command: str) -> str:
        """The tool's name and its command as one line, the words both carry once.

        Qwen names the tool `stack memory list create` and begins the command
        with `create` again, or with `memory list`: `create create groceries`
        is no command the CLI knows.

        >>> CommandTable({}, tool="stack").command_line("stack memory list create",
        ...                                             "create groceries --title Shopping")
        'stack memory list create groceries --title Shopping'
        """
        head = name.split()[1:]
        words = command.split()
        if words[:1] == [self.tool]:
            words = words[1:]
        overlap = next((k for k in range(min(len(head), len(words)), 0, -1)
                        if head[-k:] == words[:k]), 0)
        return " ".join([self.tool, *head, *words[overlap:]])

    def whole_entry(self, line: str) -> str:
        """The line with an entry's words as one item, for a command whose
        entry is `timed`. Any other line comes back as it is.

        Qwen splits a calendar entry into words in some calls, and each word
        would become an entry. A time shows where the entry starts. A line
        with two times stays as it is, because it can hold two entries or a range.
        Without a time, each run of words up to an option is one entry
        (`_whole_runs`). Two entries of one word each then become one. That is
        rare, because the calendar takes one date per call.

            table.whole_entry("memory list add calendar 9:30 Parents evening --due 2026-12-28")
            # "memory list add calendar '9:30 Parents evening' --due 2026-12-28"
            table.whole_entry("memory list add calendar School trip --due 2026-12-28")
            # "memory list add calendar 'School trip' --due 2026-12-28"
        """
        command = self.parse(line)
        if not command.timed or not _splits(line):
            return line
        words = list(command.words)
        first = len(command.key.split())
        times = [n for n in range(first, len(words)) if _CLOCK.fullmatch(words[n])]
        if not times:
            whole = [*words[:first], *_whole_runs(words[first:], command.flags)]
            return line if whole == words else shlex.join(whole)
        # Only options may come before the time: another word there is an item of its own.
        if len(times) != 1 or (times[0] > first and not words[first].startswith("--")):
            return line
        start = times[0]
        end = next((n for n in range(start, len(words)) if words[n].startswith("--")), len(words))
        return shlex.join([*words[:start], " ".join(words[start:end]), *words[end:]])

    def options_last(self, command: str, words: list[str]) -> str:
        """The line of `command` with `words` after it, its options behind the items.

        The table reads no item after an option, but the CLI does.

            table.options_last("memory list tick", ["--private", "calendar", "Kino"])
            # "memory list tick calendar Kino --private"
        """
        flags = self.parse(command).flags
        given: list[str] = []
        options: list[str] = []
        value_next = False
        for word in words:
            option = word.startswith("-")
            (options if option or value_next else given).append(word)
            value_next = option and "=" not in word and word not in flags
        return shlex.join([*command.split(), *given, *options])

    def words_of(self, line: str) -> list[str]:
        """A command line's words, without the tool's name in front.

            >>> CommandTable({}, tool="stack").words_of('stack memory list add groceries "oat milk"')
            ['memory', 'list', 'add', 'groceries', 'oat milk']
        """
        try:
            words = shlex.split(line)
        except ValueError:
            words = line.split()
        return words[1:] if words[:1] == [self.tool] else words


@dataclass(frozen=True)
class Command:
    """One command line as the table reads it, made by `CommandTable.parse`.

        command = table.parse("memory find Bart --since 2026-10-01")
        command.read, command.key, command.rest    # (True, "memory find", "Bart")
    """

    line: str
    words: tuple[str, ...]
    # The entry's reading (`_Reading`), None when no entry fits: an unknown command.
    reading: _Reading | None = field(repr=False)
    # Every prefix's reading, the longest first.
    readings: tuple[_Reading, ...] = field(repr=False, default=())
    general: dict = field(repr=False, default_factory=dict)

    @property
    def key(self) -> str:
        """The entry's key ("memory list add"), or "" for an unknown command."""
        return self.reading.key if self.reading else ""

    @property
    def read(self) -> bool:
        """Whether the line only reads: its entry reads (`kind`), or it asks about usage."""
        if "--help" in self.words or "-h" in self.words or not self.words:
            return True
        return self.reading is not None and _reads(self.reading.entry)

    @property
    def known_change(self) -> bool:
        """Whether the line changes something for sure: its own entry says so.

        A line without an entry is no read either, because nothing says
        that it only reads.

            table.parse("memory list tick groceries Milk").known_change   # True
            table.parse("tv status").known_change                         # False: no entry
        """
        return self.reading is not None and not self.read

    @property
    def acts(self) -> bool:
        """Whether the line does something although it is run as a read (`aloud`)."""
        return self.read and bool(self._entry("runtime")) and self._entry("kind") == _ACTION

    @property
    def repairs(self) -> str:
        """The key of the change whose failure this read repairs ("ai say"), or ""."""
        return str(self._entry("repairs") or "")

    @property
    def list(self) -> str:
        """The family's title of the list the line names, or "" for none."""
        return self.reading.list if self.reading else ""

    @property
    def items(self) -> tuple[str, ...]:
        """The items a list command acts on: ("Milk", "Eggs")."""
        return self.reading.items if self.reading else ()

    @property
    def acted_on(self) -> tuple[str, ...]:
        """What a change of a list acts on: its items, else the words after the list,
        else the list as a whole.

        A move reads as free text, and its first word is the list.

            table.parse("memory list move groceries Milk --to market").acted_on    # ("Milk",)
            table.parse("memory list tick camping --all").acted_on                 # ("camping",)
        """
        after_list = tuple(_until_options(list(self.words[len(self.key.split()):]))[1:])
        return self.items or after_list or ((self.list,) if self.list else ())

    @property
    def many(self) -> bool:
        """Whether the entry has a sentence for several items (`done_many`).

        With one, several lines can be told in one sentence."""
        return bool(self._entry("done_many"))

    def with_items(self, items: tuple[str, ...]) -> Command:
        """The same command on other items, for one sentence about several
        lines (`familiar.toolbox.changes`).

            table.parse("memory list add groceries Milk", names).with_items(("Milk", "Eggs"))
            # its sentence: "Milk and Eggs are on the Shopping list."
        """
        return replace(self, reading=replace(self.reading, items=items)) if self.reading else self

    @property
    def rest(self) -> str:
        """The words after the command, up to the first option."""
        return self.reading.rest if self.reading else " ".join(_until_options(list(self.words)))

    @property
    def actor(self) -> str:
        """The option for who asked ("--as", "--by"), for a change, or "" for none."""
        return "" if self.read else str(self._declared("actor") or "")

    def refusal(self) -> str:
        """Why the agent may not run this line, or "" when it may.

            table.parse("memory list delete hardware --yes").refusal()
            # "a list with open items is deleted only by its family, ..."
        """
        refuse = self._declared("refuse")
        if not isinstance(refuse, dict):
            return ""
        option = str(refuse.get("option", ""))
        # argparse takes a prefix of an option: "--y" is "--yes".
        given = any(len(w) >= 3 and option.startswith(w) for w in self.words if w.startswith("--"))
        return str(refuse.get("reason", "")) if given else ""

    def status_line(self, language: str) -> str:
        """What the room reads while the line runs, in `language`, else English.

            table.parse("memory list add Shopping Donuts").status_line("en")
            # "Adding it to the Shopping list"
        """
        for reading in self.readings:
            text = _in(reading.entry, language)
            if isinstance(text, str) and text and reading.fills(text):
                return reading.format(text, language)
        text = _in(self.general, language)
        return text if isinstance(text, str) else ""

    def sentence(self, ok: bool, language: str) -> str:
        """What the runtime tells the person once this change ran, or "" for nothing.

        It is the entry's `done` (`done_many` for several items) or `failed`.
        A line with `--all` and no item can have its own, `done_all` and `failed_all`.
        Without `--all` they never fit, because they tell of a whole list.
        The general sentence comes when the entry has none, or when the line
        lacks a value the sentence needs (a list it does not name). An entry's empty
        sentence tells nothing (`ai say`: the house heard it). The sentence
        starts with a capital letter, also when the model wrote the item
        in lower case.

            table.parse("memory list add groceries Donuts", names).sentence(False, "en")
            # "I could not put Donuts on the Groceries list."
            table.parse("memory list add groceries milk", names).sentence(True, "en")
            # "Milk is on the Groceries list."
        """
        own = self.own_sentence(ok, language)
        if own is not None:
            return own
        general = _in(self.general.get("done" if ok else "failed"), language)
        return _capitalized(general) if isinstance(general, str) else ""

    def own_sentence(self, ok: bool, language: str) -> str | None:
        """The sentence the command's own entry gives (`sentence`), or None when only
        the general one fits. The general one names nothing: "Done.".

            table.parse("memory list reset camping").own_sentence(True, "en")      # None
        """
        kinds = ("failed",) if not ok else ("done_many", "done") if len(self.items) > 1 \
            else ("done",)
        if not self.items and _EVERY_ITEM in self.words:
            kinds += ("done_all",) if ok else ("failed_all",)
        reading = self.reading
        for kind in kinds:
            text = _in(reading.entry.get(kind), language) if reading else None
            if text == "":
                return ""
            if isinstance(text, str) and reading.fills(text):
                return _capitalized(reading.format(text, language))
        return None

    @property
    def identity(self) -> tuple:
        """What the change acts on, to match a retry or a repair.

        It is the command with its items, or with the words of its free text
        (all its words with `identity = "all"`). The words are sorted, because
        a retry often moves them around.

            table.parse('remind "trash" tomorrow 8:00').identity   # ("remind", ("8:00", "tomorrow", "trash"))
        """
        key = self.key or " ".join(self.words[:3])
        if self._entry("identity") == "all":
            return key, tuple(sorted(self.words[len(key.split()):]))
        return key, self.items or tuple(sorted(self.rest.split()))

    @property
    def whole(self) -> bool:
        """Whether a text room shows this read's result whole, as written: the
        entry declares `whole = true` (a list)."""
        return bool(self._entry("whole"))

    @property
    def timed(self) -> bool:
        """Whether the words of an item are one entry, which can start with its time:
        the entry declares `timed = true` (a calendar)."""
        return bool(self._entry("timed"))

    @property
    def flags(self) -> tuple[str, ...]:
        """The options that take no value: the declared `flags` (`--private`)."""
        return tuple(self._declared("flags") or ())

    @property
    def picture(self) -> bool:
        """Whether this read can show the model a picture: the entry declares `picture = true`."""
        return bool(self._entry("picture"))

    @property
    def exact(self) -> bool:
        """Whether the line names its change exactly: it has its entry's
        `exact_with` option, or the entry declares none."""
        option = self._entry("exact_with")
        return not option or option in self.words

    def _entry(self, name: str):
        """A field of the line's own entry; None without one."""
        return self.reading.entry.get(name) if self.reading else None

    def _declared(self, name: str):
        """A field from the longest prefix that declares it."""
        return next((r.entry[name] for r in self.readings if name in r.entry), None)


def command_argv(command: Command, *, person: str, actors: set[str]) -> list[str]:
    """The argv to send for a command that `person` asked for.

    `actors` are the table's options for who asked (`CommandTable.actor_options`).
    Raises ValueError when the line names someone other than `person`
    with one of them. A line that names `person` there loses the option. It also raises
    ValueError for an option that the command table refuses.

    Who did it and who is listening are the runtime's to say, never the
    model's. The runner adds who asked (`CommandRunner.run`). The people in
    the room go on the line signed by the runner, never as `--audience`.

        command_argv(table.parse("memory list add groceries Donuts --by marge"), person="marge",
                     actors={"--as", "--by"})
        # ["memory", "list", "add", "groceries", "Donuts"]
    """
    words = _without_own_actor(list(command.words), person, actors)
    if not words:
        raise ValueError("an empty command. Send one line such as `memory list show`.")
    if any(w.split("=", 1)[0] in actors for w in words):
        raise ValueError(f"leave out {' and '.join(sorted(actors))}: the change is recorded "
                         "as the person you are answering.")
    if "--audience" in words:
        raise ValueError("leave out --audience: who is listening is the room's, not yours to say.")
    if refusal := command.refusal():
        raise ValueError(refusal)
    return words


# ── The kind of an entry ──────────────────────────────────────────────────

def _reads(entry: dict) -> bool:
    """Whether a command with this entry only reads: by its kind, or as the runtime's own."""
    return entry.get("kind", _ACTION) in _READING_KINDS or bool(entry.get("runtime"))


def _report_kind(key: str, entry: dict) -> None:
    """Log an entry whose `kind` is unknown, or that still has the former key `read`.

    The agent starts all the same, because one extension's typo must not stop it."""
    kind = entry.get("kind", _ACTION)
    if kind not in (*_READING_KINDS, _ACTION):
        _warn_once(f"command table: {key!r} has the unknown kind {kind!r} and counts as {_ACTION!r}")
    elif "read" in entry:
        _warn_once(f"command table: {key!r} has the key 'read', which has no effect: "
                   f"it counts as {kind!r}, its 'kind'")


@cache
def _warn_once(message: str) -> None:
    """Log `message` once per process, because each part that needs the table reads it anew."""
    _log.warning("%s", message)


# ── Reading a line against one entry ──────────────────────────────────────

@dataclass(frozen=True)
class _Reading:
    """A line read against one of its prefixes' entries: the values it gives."""

    key: str
    entry: dict
    fits: bool  # the entry takes what follows its key
    list: str = ""
    items: tuple[str, ...] = ()
    rest: str = ""

    def fills(self, text: str) -> bool:
        """Whether this reading has a value for every placeholder in `text`."""
        values = {"{list}": self.list, "{items}": self.items, "{rest}": self.rest}
        return all(value for name, value in values.items() if name in text)

    def format(self, text: str, language: str) -> str:
        items = _joined(self.items, language)
        try:
            return text.format(list=self.list, items=items, rest=self.rest)
        except (KeyError, IndexError, ValueError):
            return ""


def _reading(key: str, entry: dict, words: list[str], names: dict[str, str]) -> _Reading:
    """`words` read against the entry at `key`: what follows it, by what it takes."""
    after = words[len(key.split()):]
    args = _until_options(after)
    takes = str(entry.get("takes", ""))
    rest = " ".join(args)
    if not takes:  # options only, but its status line may still read what follows
        return _Reading(key, entry, fits=not args, rest=names.get(rest, rest))
    if takes == "items":
        return _Reading(key, entry, True, items=tuple(args), rest=rest)
    if takes == "rest":
        return _Reading(key, entry, True, rest=names.get(rest, rest))
    left_out = entry.get("list_left_out_with")
    named = _list_of(args[0], names) if args else ""
    if takes == "list":
        return _Reading(key, entry, True, list=named or rest, rest=names.get(rest, rest))
    list_alone = named or _EVERY_ITEM in after
    if not args or (left_out and left_out in after) or (len(args) == 1 and not list_alone):
        return _Reading(key, entry, True, items=tuple(args), rest=rest)
    return _Reading(key, entry, True, list=named or args[0], items=tuple(args[1:]), rest=rest)


def _splits(line: str) -> bool:
    """Whether the shell can split the line: an unclosed quote is an error the model must read."""
    try:
        shlex.split(line)
    except ValueError:
        return False
    return True


def _whole_runs(words: list[str], flags: tuple[str, ...]) -> list[str]:
    """`words` with each run of items up to an option as one item.

    An item that holds a space shows that the model quoted its entries, so
    the words come back as they are. The word after an option is its value,
    unless the option is one of `flags`, which take none.

        _whole_runs(["--private", "School", "trip", "--due", "2026-12-28"], ("--private",))
        # ["--private", "School trip", "--due", "2026-12-28"]
    """
    whole: list[str] = []
    in_run = value_next = False
    for word in words:
        option = word.startswith("--")
        item = not option and not value_next
        if item and " " in word:
            return words
        if item and in_run:
            whole[-1] += f" {word}"
        else:
            whole.append(word)
        in_run, value_next = item, option and "=" not in word and word not in flags
    return whole


def _list_of(word: str, names: dict[str, str]) -> str:
    """The family's title for a list named by its slug or its title; "" when unknown."""
    if word in names:
        return names[word]
    return next((title for title in names.values() if title.lower() == word.lower()), "")


def _until_options(words: list[str]) -> list[str]:
    """The words before the first option: an option's value is no part of the line."""
    for i, word in enumerate(words):
        if word.startswith("-"):
            return words[:i]
    return words


def _joined(items: tuple[str, ...], language: str) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {LANGUAGES.format('and', language)} {items[-1]}"


def _in(table, language: str):
    """A per-language value: the language's, else English; None when there is none."""
    if not isinstance(table, dict):
        return None
    return table.get(language, table.get("en"))


def _read(path: Path) -> dict[str, dict]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):  # a broken file costs its commands only
        return {}


def _read_granted(path: Path) -> dict[str, dict]:
    """The host's file of the granted stacklets' entries. Without one, no entries:
    an older host writes none, and a write that failed removes it."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        _warn_once(f"command table: {path} cannot be read ({e}). Its commands are unknown "
                   "until the host writes it again.")
        return {}


def _capitalized(sentence: str) -> str:
    """The sentence with a capital first letter, the rest as it was.

    >>> _capitalized("milk is on the Groceries list.")
    'Milk is on the Groceries list.'
    """
    return sentence[:1].upper() + sentence[1:]


def _without_own_actor(words: list[str], person: str, actors: set[str]) -> list[str]:
    """The words without an actor option that names `person`.

    The model often adds the person it answers (`--by marge` in Marge's
    turn). That says what the runtime adds anyway, so the pair is dropped
    and the line runs, instead of a refusal that costs a model call. An
    actor option that names someone else, or no one, stays, and
    `command_argv` refuses it.

        _without_own_actor(["memory", "capture", "Zelt", "--by", "Marge"], "marge", {"--by"})
        # ["memory", "capture", "Zelt"]
    """
    kept: list[str] = []
    i = 0
    while i < len(words):
        option, _, value = words[i].partition("=")
        if option in actors:
            given = value if value else (words[i + 1] if i + 1 < len(words) else "")
            if given.lower() == person.lower():
                i += 1 if value else 2
                continue
        kept.append(words[i])
        i += 1
    return kept
