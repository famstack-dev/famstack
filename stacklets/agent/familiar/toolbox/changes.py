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

The chat also shows a receipt under that answer, one line for each change
(`Changes.receipt`). It comes from the commands, because the model's text can
claim a change that no command made.

    reporter = Reporter(table)
    changes = reporter.turn("en", {"groceries": "Shopping"})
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
- The receipt of a success is its sentence. A command with no sentence of
  its own shows its words ("memory list reset camping"), because "Done."
  names nothing. A command without an entry in the table has no line,
  because it can be a read (`Command.known_change`).
- A failure is weighed at the end of the turn. The model can repair it
  when the same command on the same items works in a later step. An
  example is a wrong list name, then the right one. A repaired failure is not told, and
  stays on record marked repaired. An unrepaired failure is the answer,
  with the command's reason. The model's text is then neither spoken nor
  sent (`familiar.loop`).
- The reason of a call that did not run as a whole tells the model how to
  correct the call. The person reads only the sentence (`Change.for_model`).
- A read can do what a refused change was meant to do. Its entry names
  that change (`repairs`). `aloud` names `ai say`, which the agent
  refuses with a pointer to `aloud`. When `aloud` then works, the refusal
  is repaired. Without it the refusal is told, because nothing was heard.
- The stack can refuse a change because several items fit its name
  ("matches several items"). The `send` tool does so for several people, and
  the `change_list` tool for one item of a call and for several lists.
  Such a refusal is a question, never a retry.
- The turn then ends at once. The runtime asks which item is meant and names
  the stack's choices. The model does not pick one (`Changes.asking`). A
  read that fits several things stays as it is.
- Such a question also takes the place of an earlier call that did not run on
  the same items. The corrected call got as far as the question.
- A tick can work for the clear names and leave an unclear one open. It is
  then two changes: a success on the clear names, and the question.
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
- A call that did not run as a whole keeps the items it named (`Change.items`).
  Only changes that cover all of them repair it, in one call or in several.
  Without this, ticking Milk hid that the cinema never reached the calendar.
- A refusal can know the command that the call should have been
  (`Change.meant`): bought items are ticked, not removed. That command also
  repairs it with other names, because the model then takes the list's own
  name ("Toilettenpapier") for the person's word ("Klopapier"). It needs a
  new name for each item that is left. Otherwise an item was dropped.
- A failure is in the answer once. Tried again, it replaces the earlier
  one: the latest reason wins, and the record keeps how often it was tried
  (`"attempts": 4`). On the family server a reminder in a wrong format
  failed four times, each shown with its usage text.
- What the runtime tells is grouped (`grouped`). Some changes have the
  same command on the same list, with the same outcome and reason. They
  are one sentence or one paragraph naming every item. On the test machine a turn told
  14 sentences "X is on the Groceries list." and one failure 11 times.
  The record keeps every change on its own.
- An announcement (`aloud`) runs as a read and is no change on record. It
  is an action all the same (`acted`). An answer after it is no false claim.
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
from dataclasses import dataclass, field, replace

from ..kernel import LANGUAGES, Change
from .commands import Command, CommandTable

__all__ = ["REASON_CHARS", "Changes", "Reporter"]

# The stack's refusal of a name that fits several items, as `stack memory list tick`
# prints it. famstack pins the text in `tests/memory/unit/test_memory_list_cli.py`
# (`test_a_name_that_fits_several_items_names_them_all`): change both together.
# Each unclear name has its own line, also below the line of what a tick did.
# The name is a Python repr: in double quotes when it holds an apostrophe.
# The `send` tool writes the same form for people, with its choices unquoted
# (`familiar.household.sending`). The `change_list` tool writes it for items,
# and for lists with the choices unquoted (`familiar.household.lists`).
_SEVERAL = re.compile(r"""^[^'"\n]*(?P<quote>['"])(?P<name>.*)(?P=quote) matches several """
                      r"""(?P<kind>items|people|lists): (?P<choices>.*)\. Name the (?:item|person|list) more """
                      r"""exactly\..*""", re.MULTILINE)

# The question for each kind, in `phrases/<language>.toml`.
_QUESTIONS = {"items": "ambiguous", "people": "ambiguous_person", "lists": "ambiguous_list"}

# A failure's reason, as the chat shows it, at most this long.
REASON_CHARS = 300


class Reporter:
    """Tells what changes did, from the command table: one `Changes` per turn.

        reporter = Reporter(CommandTable.discover([], tool="stack"))
        changes = reporter.turn("en", {"groceries": "Shopping"})
    """

    def __init__(self, table: CommandTable):
        self.table = table

    def turn(self, language: str, names: dict[str, str]) -> Changes:
        """A turn's record of changes, told in `language` ("en"). `names` are the
        lists the turn may name, as slug -> title (`Turn.list_titles`)."""
        return Changes(self.table, language, names)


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
    # Whether a command acted that is no change on record: an announcement in the house.
    acted: bool = False
    # Per change of the current round: whether it repeated a failure, reason and all.
    _round: list[bool] = field(default_factory=list, init=False, repr=False)

    def ran(self, line: str, ok: bool, output: str, *, loose: bool = False,
            items: tuple[str, ...] = (), meant: str = "") -> Change | None:
        """Note a command that ran, and return the change it made or failed to make.

        A read gives None and is not recorded.

        A `loose` failure is a call that did not run as a whole. It names only
        the start of its command, and in `items` what it was for. It is told with
        the command's `failed` sentence or the general one. Its reason is
        written for the model. Later changes repair it (`Change.repairs`).
        `meant` is the command it should have been, when the refusal knows it.

        A command that worked but left a name unclear is noted twice: the
        returned success on the other items, and the question.
        """
        command = self.table.parse(line, self.names)
        if command.read and not loose:
            self.acted |= ok and command.acts
            if ok and command.repairs:
                self._repair([f for f in self.failed if f.identity[0] == command.repairs])
            return None
        if loose:
            # The command alone, because the words after it are what the model got wrong.
            sentence = self.table.parse(command.key).sentence(False, self.language)
            change = Change(line, False, sentence, _reason(output), identity=(command.identity[0], ()),
                            exact=False, text=items, items=items, for_model=True, meant=meant)
            return self._fail(change)
        unclear = list(_SEVERAL.finditer(output))
        # An unclear item counts too, because its question is told in place of the failure.
        acted_on = command.acted_on
        if ok and unclear:
            command = _without(command, {m["name"] for m in unclear})
        change = Change(line, ok, command.sentence(ok, self.language),
                        "" if ok else _reason(output), identity=command.identity,
                        exact=command.exact, text=tuple(command.rest.split()), items=acted_on if ok else (),
                        command=command)
        if not ok and unclear:
            asked = replace(change, items=acted_on)
            self._repair([f for f in self.failed if not f.exact and asked.repairs(f)])
            return self._fail(self._question(change, unclear))
        if not ok:
            return self._fail(change)
        self._round.append(False)
        self._repair([f for f in self.failed if change.repairs(f)])
        self.failed = [replace(f, items=change.uncovered(f)) for f in self.failed]
        self.worked.append(change)
        if unclear:
            left = replace(change, ok=False, reason=_reason("\n".join(m[0] for m in unclear)),
                           identity=(change.identity[0], tuple(m["name"] for m in unclear)), items=())
            self._fail(self._question(left, unclear))
        return change

    def _repair(self, fixed: list[Change]) -> None:
        """Move the failures in `fixed` to the repaired ones, which are not told."""
        self.repaired += fixed
        self.failed = [f for f in self.failed if f not in fixed]

    @property
    def none_tried(self) -> bool:
        """Whether no command of the turn changed or did anything, or tried to. A model's
        text that claims a change is then false (`familiar.loop.claims`)."""
        return not (self.acted or self.worked or self.failed or self.repaired)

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
        """Whether a change was refused because several items fit its name: the turn
        ends with the question."""
        return any(c.question for c in self.failed)

    def _question(self, change: Change, unclear: list[re.Match]) -> Change:
        """`change` as a question in the turn's language, one sentence for each unclear
        name, with the stack's choices in it."""
        return replace(change, sentence=" ".join(map(self._which, unclear)), command=None,
                       question=True)

    def _which(self, several: re.Match) -> str:
        """The question which of the stack's choices one name means."""
        listed = several["choices"]
        choices = listed[1:-1].split('"; "') if several["kind"] == "items" else listed.split("; ")
        joined = f"{', '.join(choices[:-1])} {LANGUAGES.format('or', self.language)} {choices[-1]}"
        return LANGUAGES.text(_QUESTIONS[several["kind"]], self.language).format(name=several["name"], choices=joined)

    def _fail(self, change: Change) -> Change:
        """A failure, in place of the earlier one it retries: the latest reason wins.
        The failure as kept, with its attempts."""
        earlier = next((f for f in self.failed
                        if (f.identity, f.items) == (change.identity, change.items)), None)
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

    def receipt(self) -> list[str]:
        """The changes that worked, as the chat lists them under the model's answer:
        one entry per command and list (`grouped`). A command that the table does
        not know as a change is left out.

            changes.receipt()    # ["Eggs and Milk are ticked off.", "memory list reset camping"]
        """
        known = [self._named(c) for c in self.worked if c.command.known_change]
        return [c.sentence for c in self.grouped(known) if c.sentence]

    def _named(self, change: Change) -> Change:
        """`change` with its command's words as its sentence when it has only the general
        one. Without its command, it is grouped by these words alone."""
        if change.command.own_sentence(True, self.language) is not None:
            return change
        return replace(change, sentence=" ".join(change.command.words), command=None)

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
    return ("same", change.sentence, "" if change.for_model else change.reason)


def _without(command: Command, names: set[str]) -> Command:
    """`command` without the items in `names`, which the stack left as they were."""
    return command.with_items(tuple(i for i in command.items if " ".join(i.split()) not in names))


def _reason(output: str) -> str:
    """The command's own words on why it failed, shortened for the chat."""
    lines = [ln.strip() for ln in output.splitlines()
             if ln.strip() and not ln.strip().startswith("(exit")]
    text = " ".join(lines).strip()
    return text[:REASON_CHARS] + ("…" if len(text) > REASON_CHARS else "")
