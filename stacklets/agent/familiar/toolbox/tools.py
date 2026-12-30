"""The agent's tools: `stack`, a few lines of the family's CLI, and typed tools.

pi gives its model four tools and lets bash reach everything else. The
family agent gets one tool for the stack's commands. It offers them the way
the admin's `[agent] allow` already offers stacklet commands. That is a
list of `stack` command lines with their HELP text. The details of a
command come from its own `--help` or its error answer.

A JSON schema per capability would cost tokens at the very start of every
prompt, where Qwen's template puts the tools. It would also grow with every stacklet.

- A call carries one command as an array of words, `args`. The runtime
  quotes each word. Thus an item of several words stays one item:
  `["memory", "list", "tick", "groceries", "Joghurt natur"]` runs
  `memory list tick groceries 'Joghurt natur'`.
- Words, not a whole line, because a line asks the model for shell quoting.
  Qwen with thinking on split "Joghurt natur" into two items in 4 of 30
  calls. With an array it was 1 of 30, for 48 more prompt tokens.
- Qwen3.5-9B writes that array as a text in most calls:
  `{"args": "[\\"memory\\", \\"list\\"]"}`. Such a text is read as the array.
- A line break inside a word becomes a space, because a call's command is
  one line. Quotes around a whole word go, because the runtime quotes it.
- Several commands are several calls in one reply. Changes among them run
  one after another (`familiar.loop`).
- A whole line in `command` still runs, because a model writes that form now
  and then. A room's history holds it too. Such a call may carry several
  commands, one per line. They run in order and each output comes back
  under its `$ <command>` line.

  A call runs only when every line is a command. On the test machine a sort came as one command line, then 21
  lines of items alone. The first ran and the others were refused. The
  list was half sorted. Now none runs, and the model reads how to start
  each line (`_not_commands`).
- `skill <name>` is answered by the runtime: the skill's instructions (Agent
  Skills format).
- A page of the family memory is opened with `memory card <path or id>`.
  Nothing else can be read, because the store only knows the family
  memory's cards.
- A typed tool (`TypedTool`) takes fields the model fills in, where a
  command's grammar fails it. Reminders are one (`familiar.household.reminders`):
  Qwen wrote `remind "Müll" morgen 8:00` ("trash", "tomorrow") four times
  against a grammar it was not trained on. It fills in a time as an ISO
  field without trouble. The tool runs its fields itself. Its call has a
  `stack`-style line for its status line, its sentence and its
  record.
- A typed tool can take commands over from the command tool
  (`TypedTool.replaces`). A model's call of such a command runs nothing and
  names the tool (`Tools.replaced`). List items work this way
  (`familiar.household.lists`), because the model splits an item's name
  into words. A person's "!" line still runs.
- A typed tool can come first for the messages about what it keeps
  (`TypedTool.first`). The model's reads of another store do not run in such a
  turn until a call of the tool worked (`Tools.kept_back`). Reminders work this
  way, because the model searched the family memory for them.
- A reply whose text is only command lines is the call the model meant
  (`Tools.written`): Qwen writes `stack memory list add ...` as its text
  now and then, instead of sending it.

Writes are the person's commit (ADR-015). The runner runs each line as the
person the turn is for (`CommandRunner`), and adds the option that names
them (`--as`, `--by`). The runtime refuses a command that names someone
itself. Nothing else can name anyone, because there is no shell. The
command table says which commands take which option, and which only read
(`familiar.toolbox.commands`). It declares this next to each command's
status line.

The runtime also says who is listening. Each command carries the names
of the people in the room, signed (`StackAPI`). A memory read then shows
only what these people may see.

A call fails when any of its lines fails. A line fails when the command
exited non-zero or the runtime refused it. It also fails when the bot's own
command answered with an error. The model reads the failure as text either way. The record
marks it.

Every result is cut to a budget, because the window is 32k tokens and
re-reading a long result costs seconds per thousand tokens. A cut result
says how to get less.

    tools = Tools(StackAPI(token=token), commands=[("stack memory list show|add ...", "the lists")],
                  skills=Skills.discover([profile / "skills"]), table=table)
    turn = Turn(person="marge", room="!kitchen:simpson", language="de")
    result = await tools.call("stack", {"args": ["memory", "list", "add", "groceries", "Donuts"]}, turn)
    # runs `memory list add groceries Donuts` as marge; result.error False
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .arguments import args_line, texts_of
from .commands import Command, CommandTable, command_argv

if TYPE_CHECKING:
    from ..kernel import CommandRunner, Turn

__all__ = ["RESULT_CHARS", "UNCONVERTED", "First", "Local",
           "Result", "Tools", "TypedTool", "run_command"]

# ~2k tokens. Coding agents allow 30-50 KB. At ~400 tokens a second of
# prefill, that is half a minute of waiting for one result.
RESULT_CHARS = 7000

# A command the bot answers itself: (the text after its name, the turn) -> what to report.
# What it reports starts with "Error:" when it failed.
Local = Callable[[str, "Turn"], Awaitable[str]]


@dataclass(frozen=True)
class Result:
    """What a tool call returned, and whether it failed.

        Result("added Donuts to Groceries (by marge)")
        Result("no list 'shopping'\\n(exit 1)", error=True)
    """

    text: str
    error: bool = False
    # Each line the call ran, with its own result: what `familiar.toolbox.changes` tells.
    parts: tuple[tuple[str, Result], ...] = ()
    # The command did nothing on purpose (a local command declining): nothing to tell.
    noop: bool = False
    # The call did not run as a whole. Its part names the command only loosely.
    # Later commands of its kind repair it (`Change.repairs`).
    loose: bool = False
    # The items such a call named.
    items: tuple[str, ...] = ()
    # The command that such a call should have been ("memory list tick"), "" when it is not known.
    meant: str = ""


@dataclass(frozen=True)
class First:
    """When a typed tool comes before the reads of another store (`TypedTool.first`).

        First(about=lambda message: "reminder" in message, before=("memory find",),
              hint="Call `remind` with action list.")
    """

    # Whether a person's message is about what the tool keeps.
    about: Callable[[str], bool]
    # The first words of the reads that wait for the tool, as in `TypedTool.replaces`.
    before: tuple[str, ...]
    # What the model reads in place of such a read: which call to make.
    hint: str


@dataclass(frozen=True)
class TypedTool:
    """A tool the model fills in as fields, next to `stack`.

    `schema` is the tool as the model sees it, a function schema whose
    name is the tool's.

    `line` names a call as a command line. The status
    line, the sentence and the record use that line. It is None when the
    fields cannot be read. `run` runs a call, and its result has a part
    for each line. Because of this, a change is told as for `stack`. A
    call whose fields could not be read is told too, under a line that
    names it.

    `replaces` holds the commands the tool takes over, as their first
    words ("memory list tick"). The model can then no longer run them
    through the command tool (`Tools.replaced`). It can also name a fixed
    typed tool ("change_list"), which is then not offered
    (`familiar.agent.capabilities`). The commands of that tool are named
    here too, or they run through the command tool again.

    `prompt` holds the tool's lines for the system prompt, the same for
    every turn (`Tools.prompt`).

    `first` names the messages for which the tool comes before the reads of
    another store. None: it never does.

        TypedTool(reminders.SCHEMA, reminders.remind_line, run)
        # {"action": "add", "text": "Take out the trash", "at": "2026-11-03T08:00"}
        # line: remind 'Take out the trash' --when 'at 2026-11-03 08:00'
    """

    schema: dict
    line: Callable[[dict], str | None]
    run: Callable[[dict, Turn], Awaitable[Result]]
    replaces: tuple[str, ...] = ()
    prompt: str = ""
    first: First | None = None

    @property
    def name(self) -> str:
        """The tool's name, as the model calls it."""
        return self.schema["function"]["name"]


# ── The tools ─────────────────────────────────────────────────────────────

class Tools:
    """The command tool and the typed tools: their schemas, pinned, and what
    running a call does.

    The command tool's name is the table's (`CommandTable.tool`): `stack`
    in famstack.

        tools = Tools(StackAPI(token=token), commands=[("stack memory find <words>", "Find cards ...")],
                      skills=skills, table=CommandTable.discover(roots, tool="stack"))
        text = await tools.run("stack", {"command": "memory list show market"}, turn)
    """

    def __init__(self, api: CommandRunner, *, commands: list[tuple[str, str]], skills,
                 table: CommandTable, local: dict[str, tuple[str, str, Local]] | None = None,
                 typed: Sequence[TypedTool] = ()):
        self.api = api
        self.skills = skills
        # What each command means: reads, changes, who asked, who listens.
        self.table = table
        # The name of the one tool that runs command lines.
        self.tool = table.tool
        # The bot's own commands: name -> (usage, help, handler), listed with the rest.
        self.local = dict(local or {})
        # One without a usage answers its name but is not offered.
        listed = commands + [(f"{self.tool} {usage}", help_) for usage, help_, _ in self.local.values()
                             if usage]
        # The tools that take fields, by name. Each stands for a command line.
        self.typed = {tool.name: tool for tool in typed}
        self.schemas: tuple[dict, ...] = (_schema(listed, skills.names(), self.tool),
                                          *(tool.schema for tool in typed))
        # What a named argument can stand for (`_command`), read off the same usage lines.
        usages = [usage for usage, _ in listed]
        self._command_words = _command_words(usages) | set(self.local) | {"skill"}
        self._placeholders = _placeholders(usages)
        # The command words each offered usage line starts with, for a line written as text.
        self._offered = [head for head in map(_command_head, usages) if head]

    @property
    def prompt(self) -> str:
        """The typed tools' own prompt lines, "" when none has any."""
        return "".join(f"\n{tool.prompt.strip()}\n" for tool in self.typed.values() if tool.prompt)

    async def run(self, name: str, arguments: dict | None, turn: Turn) -> str:
        """The text of the call's result: what the model reads."""
        return (await self.call(name, arguments, turn)).text

    async def call(self, name: str, arguments: dict | None, turn: Turn) -> Result:
        """The call's result, and whether it failed."""
        if not self._commands(name) and name not in self.typed:
            return _failed(f"Error: there is no tool {name!r}. Use {self.tool}, the command's words in args.")
        if arguments is None:
            return _failed("Error: the arguments were not valid JSON. Send them again as an object.")
        if name in self.typed:
            return await self._typed(self.typed[name], arguments, turn)
        command = self.line(name, arguments)
        if command is None:
            return _failed(UNCONVERTED)
        lines = [ln.strip() for ln in command.splitlines() if ln.strip()]
        if not lines:
            return _failed('Error: an empty command. Send its words, such as '
                           '{"args": ["memory", "list", "show"]}.')
        if len(lines) > 1 and (refused := self._not_commands(lines)):
            # Told unless repaired, and a repeat ends the turn, as for a failed line.
            failed = Result(refused, error=True, loose=True)
            return Result(refused, True, ((self._example(lines), failed),))
        outputs = [await self._line(line, turn) for line in lines]
        error = any(out.error for out in outputs)
        parts = tuple(zip(lines, outputs))
        if len(lines) == 1:
            return Result(_cut(outputs[0].text), error, parts)
        return Result(_cut("\n\n".join(f"$ {line}\n{out.text}" for line, out in zip(lines, outputs))),
                      error, parts)

    async def _typed(self, tool: TypedTool, fields: dict, turn: Turn) -> Result:
        try:
            ran = await tool.run(fields, turn)
        except Exception as e:  # a failing call is an answer for the model, not a crash
            failed = _failed(f"Error: {e}")
            return Result(failed.text, True, ((tool.line(fields) or tool.name, failed),))
        return Result(_cut(ran.text), ran.error, ran.parts, ran.noop)

    def replaced(self, name: str, arguments: dict | None, turn: Turn) -> Result | None:
        """The refusal of a model's call of a command that a typed tool took
        over (`TypedTool.replaces`), None for any other call.

        One such line refuses the whole call. The turn loop asks this for the
        model's calls only (`familiar.loop.calls`), because a person's "!"
        line comes to `call` in the same shape and must run.

        The refusal is a failed change, because the model can claim it all
        the same. Its part names the command without its last word, and the
        items of every such line. Changes of that group which cover the items
        repair it (`Change.repairs`). A refused read has no part, because
        there is no change that the model could claim.

            tools.replaced("stack", {"args": ["memory", "list", "tick", "groceries", "Milk"]}, turn)
            # Result("Error: nothing ran. `memory list tick` goes through the `change_list` tool: ...",
            #        error=True, parts=(("memory list", Result(..., items=("Milk",))),))
        """
        if name in self.typed:
            return None
        lines = (self.line(name, arguments or {}) or "").splitlines()
        taken = [(*over, line) for line in lines if (over := self._taken_over(line))]
        if not taken:
            return None
        changes = [row for row in taken if not self.table.parse(row[0]).read]
        command, tool, _ = (changes or taken)[0]
        items = tuple(item for command, _, line in changes
                      for item in self._items_after(command, line, turn.list_titles))
        refused = Result(f"Error: nothing ran. `{command}` goes through the `{tool}` tool: "
                         f"call `{tool}` and fill in its fields.", error=True, loose=True, items=items)
        return Result(refused.text, True,
                      ((command.rpartition(" ")[0], refused),) if changes else ())

    def kept_back(self, name: str, arguments: dict | None, turn: Turn,
                  worked: Collection[str]) -> Result | None:
        """The refusal of a model's read that has to wait for a typed tool
        (`TypedTool.first`), None for any other call.

        `worked` holds the names of the typed tools that worked in this turn. The
        read waits only until the tool is among them, because a message can also
        be about the other store: "Erinnerung" is a reminder and a memory. A
        call with a change in it never waits. The refusal has no part, because
        there is no change that the model could claim.

            tools.kept_back("stack", {"args": ["memory", "find", "bin"]}, turn, set())
            # turn.message "which reminders do I have?":
            # Result("Error: nothing ran. ... Call `remind` with action list.", error=True)
        """
        if name in self.typed or self.changes(name, arguments):
            return None
        lines = [self._plain_words(line)
                 for line in (self.line(name, arguments or {}) or "").splitlines()]
        return next((_failed(f"Error: nothing ran. {tool.first.hint}") for tool in self.typed.values()
                     if tool.first and tool.name not in worked and tool.first.about(turn.message)
                     and any(_starts(words, command) for words in lines
                             for command in tool.first.before)), None)

    def _taken_over(self, line: str) -> tuple[str, str] | None:
        """The command a line runs and the typed tool that took it over, None for no such line."""
        words = self._plain_words(line)
        return next(((command, tool.name) for tool in self.typed.values() for command in tool.replaces
                     if _starts(words, command)), None)

    def _items_after(self, command: str, line: str, titles: dict[str, str]) -> tuple[str, ...]:
        """The items a line names after `command`, none for a known list as a whole.

        Options can stand between the command's words and before its items. The
        table does not read such a line, so the options go behind the items. One
        word that is no known list counts as an item, because the CLI can read it
        as one: `memory list tick Milk --all`."""
        words = self.table.words_of(line)
        verb = command.split()[-1]
        after = words[words.index(verb) + 1:]
        read = self.table.parse(self.table.options_last(command, after), titles)
        return () if not read.items and read.list in titles.values() else read.acted_on

    def _plain_words(self, line: str) -> list[str]:
        """A line's words without its options, the actor's name and the tool's name.

        An option can stand between the words of a command and still run:
        `memory list --json tick`, or `memory list --as homer tick`."""
        words, actors = self.table.words_of(line), self.table.actor_options()
        return [word for before, word in zip(["", *words], words)
                if not word.startswith("-") and word != self.tool and before not in actors]

    def written(self, text: str) -> str | None:
        """The command lines a reply wrote as its text, when its text is nothing
        else. None when it is an answer.

        Each non-empty line must be a `stack` line with a command that is
        offered, or that the table or the bot knows. The line can be bare, in a code fence, in
        backticks or after `$ `. One line of prose makes the whole text an
        answer, and so does one unknown command or one `<placeholder>`. A
        person was meant to read such a text, as a usage example
        (`memory list add <list> <item>`) is.

            tools.written('```bash\\n$ stack memory list add groceries "Donuts"\\n```')
            # 'stack memory list add groceries "Donuts"'
            tools.written("I'll do that: stack memory list add groceries Donuts")   # None
        """
        lines = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line or _FENCE.fullmatch(line):
                continue
            line = line.strip("`").strip().removeprefix("$ ").strip()
            if not line.startswith(f"{self.tool} ") or _EXAMPLE.search(line) or not self._knows(line):
                return None
            lines.append(line)
        return "\n".join(lines) or None

    def _not_commands(self, lines: list[str]) -> str:
        """The error for a call of several lines when some are no command; "" when
        every line is one. Its example is the command those lines continue, as
        a pattern (`_example`, `_pattern`)."""
        bad = [line for line in lines if not self._is_command(line)]
        if not bad:
            return ""
        named = ", ".join(f"`{line}`" for line in bad[:3]) + \
            (f" and {len(bad) - 3} more" if len(bad) > 3 else "")
        example = _pattern(self.table.parse(self._example(lines)))
        return (f"Error: nothing ran. {len(bad)} {'line is' if len(bad) == 1 else 'lines are'} "
                f"no command: {named}. Start every line with the command, e.g. `{example}`.")

    def _is_command(self, line: str) -> bool:
        """Whether a line of a call is a command, and splits as it will run:
        an unclosed quote would fail it after the lines before it ran."""
        try:
            shlex.split(line)
        except ValueError:
            return False
        return self._knows(line)

    def _example(self, lines: list[str]) -> str:
        """The command the lines that are no command continue: the last one
        before the first of them; the first command of the call when it starts
        with one of them."""
        known = [ln for ln in lines if self._is_command(ln)]
        first_bad = next((n for n, ln in enumerate(lines) if not self._is_command(ln)), len(lines))
        before = [ln for ln in lines[:first_bad] if self._is_command(ln)]
        return (before or known or lines)[-1 if before else 0]

    def _knows(self, line: str) -> bool:
        """Whether a line names a command offered in a usage line, or one of the
        table, the bot or a skill. A stacklet's command needs no status entry."""
        words = self.table.words_of(line)
        offered = any(len(words) >= len(head) and all(w in alts for w, alts in zip(words, head))
                      for head in self._offered)
        return bool(words) and (offered or words[0] in self.local or words[0] == "skill"
                                or bool(self.table.parse(line).readings))

    def shows_whole(self, name: str, arguments: dict | None) -> bool:
        """Whether a call reads something a text room shows whole (a list:
        `Command.whole`)."""
        command = self.line(name, arguments or {}) or ""
        return any(self.table.parse(line).whole for line in command.splitlines() if line.strip())

    def changes(self, name: str, arguments: dict | None) -> bool:
        """Whether a call may change or send something: any line of it that is
        not a read. Such calls run one after another (`familiar.loop`)."""
        command = self.line(name, arguments or {}) or ""
        return any(not self.table.parse(line).read for line in command.splitlines() if line.strip())

    def line(self, name: str, arguments: dict) -> str | None:
        """The command line that a call runs, one line for each command.

        A calendar entry the model split into words is one item again
        (`CommandTable.whole_entry`).

        None when its arguments make no line, or when the call is for no
        `stack` tool. A status line or the voice reads it. A typed tool's
        call is the line that names it."""
        if name in self.typed:
            return self.typed[name].line(arguments)
        if not self._commands(name):
            return None
        command = self._command(arguments, name)
        if command is None:
            return None
        if name != self.tool:  # the command line written as the tool's name ("stack kettle status")
            command = self.table.command_line(name, command)
        return "\n".join(map(self.table.whole_entry, command.splitlines()))

    def _commands(self, name: str) -> bool:
        """Whether a call's name is the command tool's, alone or with words of a command."""
        return name == self.tool or name.startswith(f"{self.tool} ")

    def _command(self, arguments: dict, name: str) -> str | None:
        """The command line a call carries, or None when its arguments make none.

        The schema asks for the whole line as `command`. Qwen often writes
        it as named arguments instead, the usage line's placeholders made
        fields: `{"words": "moe", "type": "email", "since": "2026-10-23"}`
        under the tool name `stack memory find`, or the command as the
        argument's name, `{"voice": "<text>"}`. Each key becomes the words
        it stands for:

        - `args`: its words, one per entry, each quoted as the shell would,
          so `["memory", "list", "tick", "groceries", "Joghurt natur"]` is
          `memory list tick groceries 'Joghurt natur'`; a line break inside
          a word becomes a space; a text that holds such a list as JSON is
          the list, any other text is the line;
        - `command`: its value, the line as written (a list: its lines);
        - a command word (`memory`, `voice`) when neither the tool's name
          nor `command` gives the line, or the last word of the tool's name
          (`{"brightness": 40}` under `stack hue brightness`): the word,
          then its value;
        - a placeholder of a usage line (`words`, `id`, `text`, `name`, or
          their plural): its value, one argument for a quoted one such as
          `"<text>"`, else one per word;
        - anything else is an option: `--type email`, `true` a bare flag.

        The command comes first, then the placeholders, then the options,
        each in the order written. An empty value is left out. A value that
        is not text, a number or a list of them, or options for a call of
        several lines, make no line: None, because a line made of them would
        lose their options without a word (`memory find --type email --since`
        would run as `memory find`, the newest cards of every type) or send
        the field's name as a search word (`memory find words moe`).
        """
        last = name.split()[-1] if name != self.tool else ""
        # When the name or `command` gives the line, no other key is a command.
        named = not last and "command" not in arguments and "args" not in arguments
        lead: list[str] = []
        given: list[str] = []
        options: list[str] = []
        for key, value in arguments.items():
            word = key.strip().strip("<>\"'").lstrip("-").lower()
            texts = texts_of(value)
            if texts is None:
                return None
            if word == "args" and not key.startswith("-"):
                lead.append(args_line(value, texts, self.tool))
            elif word == "command" and not key.startswith("-"):
                lead.append("\n".join(texts))
            elif word == last or (named and word in self._command_words):
                rest = " ".join(texts)
                lead.append(f"{word} {shlex.quote(rest)}" if rest and word in self.local
                            else f"{word} {rest}".strip())
            elif (quoted := self._placeholder(word)) is not None and not key.startswith("-"):
                given += [shlex.quote(t) for t in texts] if quoted \
                    else [shlex.quote(w) for t in texts for w in t.split()]
            elif value is True:
                options.append(f"--{word}")
            else:
                options += [f"--{word} {shlex.quote(t)}" for t in texts]
        if (given or options) and any("\n" in part.strip() for part in lead):
            return None
        return " ".join([*lead, *given, *options])

    def _placeholder(self, word: str) -> bool | None:
        """Whether a usage line quotes the placeholder `word` names; None: no placeholder."""
        for name in (word, word.removesuffix("s"), word + "s"):
            if name in self._placeholders:
                return self._placeholders[name]
        return None

    async def _line(self, line: str, turn: Turn) -> Result:
        try:
            words = shlex.split(line)
            if words[:1] == [self.tool]:
                words = words[1:]
            if words[:1] == ["skill"]:
                return _answered(self.skills.activate(" ".join(words[1:])))
            if words and words[0] in self.local:
                return _answered(await self.local[words[0]][2](" ".join(words[1:]), turn))
            argv = command_argv(self.table.parse(shlex.join(words)), person=turn.person,
                                actors=self.table.actor_options())
        except Exception as e:  # a failing line is an answer for the model, not a crash
            return _failed(f"Error: {e}")
        return await run_command(self.api, argv, turn)


async def run_command(api: CommandRunner, argv: list[str], turn: Turn) -> Result:
    """Run one command as the turn's person, for the people in the room.

    A command that fails is a failed `Result`, never an exception. The same
    is true when the runner cannot reach its command line.

        await run_command(api, ["memory", "list", "tick", "groceries", "Milk"], turn)
        # Result("ticked off Milk on Groceries (by marge)")
    """
    try:
        text, code = await api.run(argv, person=turn.person, audience=turn.audience)
    except Exception as e:  # a failing command is an answer for the model, not a crash
        return _failed(f"Error: {e}")
    text = text.strip() or "(no output)"
    return Result(text) if code == 0 else _failed(f"{text}\n(exit {code})")


# What a call whose arguments make no command line gets back: nothing ran.
UNCONVERTED = ('Error: nothing ran. Put the command\'s words in "args", one entry per word, for example '
               '{"args": ["memory", "find", "zelt", "--type", "note"]}.')

# A code fence's line, with or without its language: ```, ```bash.
_FENCE = re.compile(r"```[\w-]*")

# A usage line's placeholder in a line written as text: an example, not a command.
_EXAMPLE = re.compile(r"<[\w -]+>")

# A usage line's word, and its placeholders: `<id>`, `"<text>"`.
_USAGE_WORD = re.compile(r"[a-z][a-z0-9-]*")
_PLACEHOLDER = re.compile(r'^"?<([\w -]+)>"?$')


def _cut(text: str, limit: int = RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    rest = len(text) - limit
    return (f"{text[:limit]}\n… {rest} more characters cut. Ask for less: "
            "a narrower search, one list, or a smaller page.")


def _schema(commands: list[tuple[str, str]], skill_names: list[str], tool: str) -> dict:
    width = max((len(c) for c, _ in commands), default=0)
    table = "\n".join(f"  {c:<{width}}  {h}".rstrip() for c, h in commands)
    skills = (f"\n  skill <name>  The instructions of a skill: {', '.join(sorted(skill_names))}"
              if skill_names else "")
    return {
        "type": "function",
        "function": {
            "name": tool,
            "description": (
                f"Run a command of the family's `{tool}` CLI, its words in args; for several "
                "commands, make several calls:\n"
                + table + skills +
                "\nAdd --help to a command for its options. Who made a change is added for "
                "you; never pass --as or --by."
            ),
            "parameters": {
                "type": "object",
                "properties": {"args": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": ("the command's words, one entry per word; a text of several words "
                                    "is one entry, e.g. [\"memory\", \"capture\", "
                                    "\"The tent is in the basement\"]")}},
                "required": ["args"],
            },
        },
    }


def _starts(words: list[str], command: str) -> bool:
    """Whether a line's words start with those of `command`, such as "memory find"."""
    start = command.split()
    return words[:len(start)] == start


def _failed(text: str) -> Result:
    return Result(text, error=True)


# ── Reading the usage lines ─────────────────────────────────────────────────

def _command_words(usages: list[str]) -> set[str]:
    """The words that name commands: those before a usage line's first
    placeholder or option (`memory`, `list`, `show`, `add`, ...)."""
    words = set()
    for usage in usages:
        for token in usage.split()[1:]:
            if token[:1] in '<["-':
                break
            words |= {w for w in token.split("|") if _USAGE_WORD.fullmatch(w)}
    return words


def _pattern(command: Command) -> str:
    """A command line as a pattern for the model: its command and list as written,
    its items and option values as placeholders.

        _pattern(table.parse('memory list add groceries "toilet paper" --section Bad'))
        # 'memory list add groceries <items> --section <section>'
    """
    key = command.key or " ".join(command.words[:2])
    words = [key]
    if command.list:
        words.append(command.words[len(key.split())])
    if command.items:
        words.append("<items>")
    for n, word in enumerate(command.words):
        option = word.split("=")[0]
        if not option.startswith("--") or option in words:
            continue
        valued = "=" in word or (n + 1 < len(command.words)
                                 and not command.words[n + 1].startswith("-"))
        words.append(f"{option} <{option.lstrip('-')}>" if valued else option)
    return " ".join(words)


def _command_head(usage: str) -> list[set[str]]:
    """The command words a usage line starts with, each word's alternatives a set:
    `stack memory list show|add ...` gives `[{"memory"}, {"list"}, {"show", "add"}]`."""
    head = []
    for token in usage.split()[1:]:
        words = {w for w in token.split("|") if _USAGE_WORD.fullmatch(w)}
        if token[:1] in '<["-' or not words:
            break
        head.append(words)
    return head


def _placeholders(usages: list[str]) -> dict[str, bool]:
    """The usage lines' positional placeholders, each with whether it is
    quoted: `<words>` False, `"<text>"` True. One that follows an option is
    the option's value (`--type <type>`), so the option's name counts."""
    found: dict[str, bool] = {}
    for usage in usages:
        before = ""
        for token in usage.replace("[", " ").replace("]", " ").split():
            match = _PLACEHOLDER.match(token)
            if match and not before.startswith("-"):
                name = match.group(1).lower()
                found[name] = found.get(name, False) or token.startswith('"')
            before = token
    return found


def _answered(text: str) -> Result:
    """A result the runtime wrote itself (a skill, a local command). One that
    starts "Not needed" did nothing: there is no change to tell."""
    return Result(text, error=text.startswith("Error:"), noop=text.startswith("Not needed"))
