"""What a turn's commands changed: failures told by the runtime, never by the model.

The runtime knows whether a command worked (`Result.error`). The model's
free text only claims it. On the test machine the model said the candles were
on the shopping list now, after the list command had failed.
Thus the runtime tells every failure itself. It uses the sentences next to
each command's status line in the command table (`familiar.toolbox.commands`,
`status/*.toml`, a stacklet's `cli/status.toml`).

A change that worked is the model's to confirm, in its answer. The runtime
told it as well at first. Then the model said it again every time, although
its tool result asked it not to. Confirming after a tool result is what it was trained
to do.

    reporter = Reporter(table, names=lambda: {"groceries": "Shopping"})
    changes = reporter.turn("en")
    changes.ran("memory list add groceries Milk", True, "added Milk").sentence
    # "Milk is on the Shopping list.": recorded, said only when no model confirms it
    changes.ran("memory list add groceries Batteries", False, "✗ the store is down")
    # a failure is weighed at the end of the turn
    [change.sentence for change in changes.unrepaired()]
    # ["I could not put Batteries on the Shopping list."]

The rules (familiar's `AGENTS.md`, principle 1):

- Every command is a change unless the table knows it as a read. Because
  of this, an unknown command that fails gets the general sentence ("That
  did not work."). A read that fails is the model's to handle.
- A success is recorded with its sentence (`worked`). The model confirms
  it. The runtime tells it only when the model's text is not the answer.
  Three cases are an unrepaired failure, the call cap and a stuck round.
  The other two are an empty model answer and a failed turn.
- A failure is weighed at the end of the turn. The model can repair it
  when the same command on the same items works in a later step. An
  example is a wrong list name, then the right one. A repaired failure is not told, and
  stays on record marked repaired. An unrepaired failure is the answer,
  with the command's reason. The model's text is then neither spoken nor
  sent (`familiar.loop`).
- A read can do what a refused change was meant to do. Its entry names
  that change (`repairs`). `aloud` names `ai say`, which the agent
  refuses with a pointer to `aloud`. When `aloud` then works, the refusal
  is repaired. Without it the refusal is told, because nothing was heard.
- The stack can refuse a change because several items fit its name
  ("matches several items"). Such a refusal is a question, never a retry.
  The turn ends at once. The runtime asks which item is meant and names
  the stack's choices. The model does not pick one (`Changes.asking`). A
  read that fits several things stays as it is.
- A name found only inside one item is a question too: "eggs" when the list
  holds "pickled eggs". The runtime asks whether that item is meant.
- A change is known by its command and what it acts on (`Change.identity`).
  For a list command that is its items, else the words of its free text in
  any order.
  A reminder is known by all its words (`identity = "all"` in the table):
  `remind pills --when 'at 2026-11-03 08:00'` and the same at 20:00 are
  two reminders, and the one cannot repair the other.
- A line without its entry's `exact_with` option names its change only
  loosely (`Command.exact`): `remind "trash" tomorrow 8:00`, the text form, or
  a `remind` call whose fields could not be read. The next exact change of
  the same command repairs its failure when the line names that change's
  free text. When the line names no free text, any such change repairs it.
- A failure is in the answer once. Tried again, it replaces the earlier
  one: the latest reason wins, and the record keeps how often it was tried
  (`"attempts": 4`). On the family server a reminder in a wrong format
  failed four times, each shown with its usage text.
- What the runtime tells is grouped (`grouped`). Some changes have the
  same command on the same list, with the same outcome and reason. They
  are one sentence or one paragraph naming every item. On the test machine a turn told
  14 sentences "X is on the Groceries list." and one failure 11 times.
  The record keeps every change on its own.
- In a round of calls, every line can repeat a failure with the same
  reason. Such a round is `stuck`. The turn ends there. As at the call
  cap, the failure is the answer. A read or a call that could not run in the round
  keeps it going, because the turn's end would drop it.

    0.3 s  "Will do."                                     filler
    0.4 s  memory list add shopping Donuts        ✗       not told: repaired below
    1.5 s  memory list add groceries Donuts       ✓       recorded, not told
    2.5 s  "Donuts are on the shopping list now."         the model confirms it
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from ..kernel import LANGUAGES, Change
from .claims import claims_change
from .commands import CommandTable

__all__ = ["REASON_CHARS", "Changes", "Reporter"]

# The stack's refusal of a name that fits several items, as `stack memory list tick`
# prints it. famstack pins the text in `tests/memory/unit/test_memory_list_cli.py`
# (`test_a_name_that_fits_several_items_names_them_all`): change both together.
# A name with an apostrophe is in double quotes.
_SEVERAL = re.compile(r"""(?P<q>['"])(?P<name>.*)(?P=q) matches several items: (?P<choices>.*)\. """
                      r"Name the item more exactly\.")

# Its refusal of a name found only inside one item (`item_for` in `stack.cards.list_pick`).
# `tests/agent/unit/test_agent_ambiguous_item.py` reads the refusal the stack makes.
_ONLY_INSIDE = re.compile(r"""no item called (?P<q>['"])(?P<name>.*?)(?P=q) on .*?, only """
                          r"""(?P<p>['"])(?P<choice>.*?)(?P=p)\. Name the item in full\.""")

# A failure's reason, as the chat shows it, at most this long.
REASON_CHARS = 300


class Reporter:
    """Tells what changes did, from the command table: one `Changes` per turn.

    `names` gives the family's lists as slug -> title, read once per turn.

        reporter = Reporter(CommandTable.discover([], tool="stack"), names=lambda: {"groceries": "Shopping"})
        changes = reporter.turn("en")
    """

    def __init__(self, table: CommandTable, *, names: Callable[[], dict[str, str]] | None = None):
        self.table, self._names = table, names

    def turn(self, language: str) -> Changes:
        """A turn's record of changes, told in `language` ("en")."""
        return Changes(self.table, language, self._family_names())

    def _family_names(self) -> dict[str, str]:
        if not self._names:
            return {}
        try:
            return dict(self._names())
        except Exception:  # without the list's title the sentence says the name given
            return {}


@dataclass
class Changes:
    """One turn's changes: successes recorded as they happen, failures weighed at the end.

        changes = Changes(table, "en", {"groceries": "Shopping"})
        changes.ran("memory find donuts", True, "...")          # None: a read

    The turn loop marks each round of calls (`round`) and asks after it
    whether the round only repeated failures (`stuck`).
    """

    table: CommandTable
    language: str
    names: dict[str, str] = field(default_factory=dict)
    worked: list[Change] = field(default_factory=list)
    failed: list[Change] = field(default_factory=list)
    repaired: list[Change] = field(default_factory=list)  # failed, then worked: not told
    # Per change of the current round: whether it repeated a failure, reason and all.
    _round: list[bool] = field(default_factory=list, init=False, repr=False)

    def ran(self, line: str, ok: bool, output: str, *, loose: bool = False) -> Change | None:
        """Note a command that ran, and return the change it made or failed to make.

        A read gives None and is not recorded.

        A `loose` failure is a call that did not run as a whole, because some
        lines were no command. It names only its command. It is told with the
        general sentence. The next change of that command that works repairs it.
        """
        command = self.table.parse(line, self.names)
        if command.read and not loose:
            if ok and command.repairs:
                self._repair([f for f in self.failed if f.identity[0] == command.repairs])
            return None
        if loose:
            change = Change(line, False, self.table.parse("").sentence(False, self.language),
                            _reason(output), identity=(command.identity[0], ()), exact=False)
            return self._fail(change)
        change = Change(line, ok, command.sentence(ok, self.language),
                        "" if ok else _reason(output), identity=command.identity,
                        exact=command.exact, text=tuple(command.rest.split()), command=command)
        if not ok:
            return self._fail(self._question(change, output))
        self._round.append(False)
        # A success repairs the failures of the same command on the same items.
        self._repair([f for f in self.failed if change.repairs(f)])
        self.worked.append(change)
        return change

    def _repair(self, fixed: list[Change]) -> None:
        """Move the failures in `fixed` to the repaired ones, which are not told."""
        self.repaired += fixed
        self.failed = [f for f in self.failed if f not in fixed]

    def round(self) -> None:
        """Start a round of calls: one model reply's commands."""
        self._round = []

    def stuck(self, lines: int) -> bool:
        """Whether each of the `lines` the round ran failed as it had failed before in
        the turn, for the same reason. A read is not noted here. Thus a round with
        one is never stuck."""
        return lines > 0 and self._round.count(True) == lines

    @property
    def asking(self) -> bool:
        """Whether a change was refused because its name is not clear: it fits several
        items, or is only a part of one. The turn ends with the question."""
        return any(c.question for c in self.failed)

    def disprove(self, answer: str) -> bool:
        """Whether `answer` claims or promises a change, and no command of the turn
        tried one. A change that failed is left out, because the runtime tells it
        in place of the answer.

            changes.disprove("Milk is ticked.")     # True: nothing ran
        """
        return not self.worked and not self.failed and claims_change(answer)

    def _question(self, change: Change, output: str) -> Change:
        """`change` as the question it is when the stack cannot tell which item is meant,
        else as it is. The question is in the turn's language and names the stack's choices.
        For a command with several items, it first says that none of them is changed."""
        if several := _SEVERAL.search(output):
            choices = LANGUAGES.joined(tuple(several["choices"].split("; ")), "or", self.language)
            sentence = LANGUAGES.text("ambiguous", self.language).format(name=several["name"],
                                                                         choices=choices)
        elif inside := _ONLY_INSIDE.search(output):
            sentence = LANGUAGES.text("only_inside", self.language).format(name=inside["name"],
                                                                           choice=inside["choice"])
        else:
            return change
        # The stack refuses the whole line. The question alone would leave the other items' state open.
        if change.command and len(change.command.items) > 1:
            items = LANGUAGES.joined(change.command.items, "and", self.language)
            unchanged = LANGUAGES.text("nothing_yet", self.language).format(items=items)
            sentence = f"{unchanged} {sentence}"
        return replace(change, sentence=sentence, command=None, question=True)

    def _fail(self, change: Change) -> Change:
        """A failure, in place of the earlier one it retries: the latest reason wins.
        The failure as kept, with its attempts."""
        earlier = next((f for f in self.failed if f.identity == change.identity), None)
        self._round.append(bool(earlier) and earlier.reason == change.reason)
        if earlier:
            self.failed.remove(earlier)
            change = replace(change, attempts=earlier.attempts + 1)
        self.failed.append(change)
        return change

    def unrepaired(self) -> list[Change]:
        """The failures no later step repaired: at the end of the turn, they are the
        answer. Failures of one command on one list for the same reason are one,
        naming every item (`grouped`)."""
        return self.grouped(self.failed)

    def confirmations(self) -> list[str]:
        """The sentences that tell the changes that worked, when no model text
        confirms them: one per command and list (`grouped`)."""
        return [c.sentence for c in self.grouped(self.worked) if c.sentence]

    def grouped(self, changes: list[Change]) -> list[Change]:
        """`changes` as they are told, in the order they first came. Changes with
        the same command, list, outcome and reason become one change that
        names every item. Changes without items that tell the same
        sentence for the same reason are told once. A command whose entry has
        no sentence for several items (`done_many`: the calendar's "is on the
        calendar") is told line by line.

        On the test machine a turn told 14 sentences "X is on the Groceries list." and
        the same failure 11 times, each with its reason.
        """
        groups: dict[tuple, list[Change]] = {}
        for n, change in enumerate(changes):
            groups.setdefault(_group(change, n), []).append(change)
        return [self._one(group) for group in groups.values()]

    def _one(self, group: list[Change]) -> Change:
        """A group of changes as one change, whose sentence names every item."""
        if len(group) == 1 or not (group[0].command and group[0].command.items):
            return replace(group[0], line="\n".join(c.line for c in group)) if len(group) > 1 \
                else group[0]
        items = tuple(dict.fromkeys(i for c in group for i in c.command.items))
        first = group[0]
        sentence = first.command.with_items(items).sentence(first.ok, self.language)
        return replace(first, line="\n".join(c.line for c in group), sentence=sentence,
                       attempts=max(c.attempts for c in group))

    def record(self) -> list[dict]:
        """Every change of the turn for its record, the repaired failures marked."""
        return [*({**c.record(), "repaired": True} for c in self.repaired),
                *(c.record() for c in [*self.worked, *self.failed])]


def _group(change: Change, n: int) -> tuple:
    """What a change is told together with (`Changes.grouped`): its command and
    list for items it can name together, its sentence and reason otherwise."""
    command = change.command
    if command and command.items:
        return ("items", command.key, command.list, change.reason) if command.many else (n,)
    return ("same", change.sentence, change.reason)


def _reason(output: str) -> str:
    """The command's own words on why it failed, shortened for the chat."""
    lines = [ln.strip() for ln in output.splitlines()
             if ln.strip() and not ln.strip().startswith("(exit")]
    text = " ".join(lines).strip()
    return text[:REASON_CHARS] + ("…" if len(text) > REASON_CHARS else "")
