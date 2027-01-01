"""Reminders: a message to a person, in the chat they asked in, at a time, also spoken.

The family's scheduler (`stack core schedule`) keeps the time. When the
reminder is due, it sends the message as the agent and mentions the
person. The person's phone rings, because of the mention. Reminders use
every channel, because they are usually important. At the same time, the
house hears it (`ai say`). It speaks in the language of the turn that set it.

A reminder is not a calendar entry: the calendar holds appointments to
read, a reminder interrupts.

The model sets one with the `remind` tool (`remind_tool`), as fields:

    {"action": "add", "text": "Get the cake out", "in_minutes": 4}
    {"action": "add", "text": "Take out the trash", "at": "2026-11-01T17:00", "for": "homer"}
    {"action": "add", "text": "Pills", "at": "08:00", "repeat": "daily"}
    {"action": "list"}
    {"action": "remove", "name": "remind-homer-3f9a1c"}

The tool also lists a person's reminders, so that the model finds the name to
remove. The list leaves out the spoken entries, because a removal takes them
along. A model that sees them removes them with a second call. That call
fails, and the person reads that the reminder was not removed.

A list of the asker's own reminders ends with those they set for other
people, under a heading of their own. A person can thus cancel what they set
for someone else, and "all my reminders" leaves it alone.

German has one word for a reminder and a memory, "Erinnerung". The model
then searched the memory for a reminder, or called no tool at all. A rule in
the prompt did not hold when other parts of the prompt grew. The runtime
therefore reads the reminders before the model runs, for each message with a
word for a reminder or a timer (`reminders_asked`). The list goes into that
message's context (`familiar.loop.turns`).

The list only informs the model. Every tool still runs, because the word can
also mean a memory. The words are language data (`phrases/<lang>.toml`,
`reminder_asked` under `[words]`).

The tool takes fields, not a command line. The reason is that the model
fills in an ISO time without trouble. The model does not learn a grammar
from a usage line: Qwen wrote `remind "Müll" morgen 8:00` ("trash",
"tomorrow") four times, each refused.

The tool replaces the text command in what the model is offered: one way
to set a reminder, not two. The text command stays for a person's
`!remind` and for a line the model writes as its text.

The tool schedules from the fields themselves. Its call also has a line
(`remind_line`): the reminder named by its text, with its time as an
option. This line gives the call its status line, its sentence and its
record. Any other command gets these the same way:

    remind 'Get the cake out' --when 'in 4m'
    remind 'Take out the trash' --when 'at 2026-11-01 17:00' --for homer
    core schedule list
    remind remove remind-homer-3f9a1c

A call whose fields cannot be read fails with one line that names the
field and gives an example. It is a failed change, named by its text
(`familiar.toolbox.changes`). A later call for the same text repairs it.
The model cannot claim a reminder that was never set.

A worked example: Marge asks in the family room "Remind Homer tomorrow
at 5 pm to take out the trash". The model calls `remind` with the fields
`{"action": "add", "text": "Take out the trash", "at": "2026-11-01T17:00",
"for": "homer"}`. The tool adds two `core schedule add` entries, both due
`at 2026-11-01 17:00`. `remind-homer-3f9a1c` posts "Take out the trash" in
the family room as the agent, mentioning Homer. `remind-homer-3f9a1c-say`
runs `ai say --language en "Reminder for Homer: Take out the trash"`.

A reminder for the person who asked says "Reminder: ...". The spoken
sentences are language data (`phrases/<lang>.toml`, `reminder` and
`reminder_for`). Removing a reminder removes both entries.

A profile turns the speaking off with `speak_reminders = false`
(`Settings.speak_reminders`). The speaking is on by default.

The time is the scheduler's own (`lib/stack/schedule.py`). The core API
lets the agent add only entries named `remind-...`. These entries send as
the agent or run a command that the agent may run
(`stack.agent.refusals`, `schedule_refusal`).
"""

from __future__ import annotations

import re
import shlex
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from ..kernel import LANGUAGES
from ..toolbox import Local, Result, TypedTool

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from ..kernel import CommandRunner, Message, Turn

__all__ = ["HELP", "SCHEMA", "SPOKEN", "USAGE", "remind", "remind_line", "remind_tool", "reminders_asked",
           "removal_lines", "schedule_line", "schedule_lines", "spoken_text"]

# The text command's usage, as a person reads it in the help of "!" (`help_for`).
USAGE = ('remind in 10m|at YYYY-MM-DD HH:MM|daily HH:MM|weekly <day> HH:MM "<text>" '
         '[--for <person>] | remind remove <name>')
# What a reminder does, as the model reads it in the tool's description and a person in the help.
HELP = ("Message someone in this chat at a time, mentioning them, and say it in the house: "
        "reminders and timers. Appointments go on the calendar instead.")

# The `remind` tool as the model sees it.
SCHEMA = {
    "type": "function",
    "function": {
        "name": "remind",
        "description": HELP + " list shows the reminders a person has; remove needs the name that "
                              "list shows. add is for a request to be reminded: what they only "
                              "tell, such as a rehearsal on Friday at 5, is an appointment.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "list", "remove"]},
                "text": {"type": "string", "description": "what to remind of, in their words"},
                "at": {"type": "string",
                       "description": "local time, YYYY-MM-DDTHH:MM, e.g. 2026-11-03T08:00"},
                "in_minutes": {"type": "integer",
                               "description": "a timer: the minutes from now, instead of at"},
                "repeat": {"type": "string", "enum": ["daily", "weekly"],
                           "description": "every day at the time of at, or every week on its "
                                          "weekday"},
                "for": {"type": "string",
                        "description": "the person the reminder is for, when not the one asking"},
                "name": {"type": "string",
                         "description": "remove: the reminder's name, e.g. remind-homer-3f9a1c"},
            },
            "required": ["action"],
        },
    },
}
# The end of the name of a reminder's spoken entry: `remind-homer-3f9a1c-say`.
SPOKEN = "-say"

# A message about a reminder or a timer, in any language.
_REMINDER = re.compile(LANGUAGES.words("reminder_asked"), re.I)
# Over and under the reminders in such a message's context. With the list alone, the
# model set a reminder at a time that nobody named. It also removed two reminders when
# they asked for one. The lines below the list make it ask.
_ABOVE = ("Their message is about a reminder or a timer that the `remind` tool keeps, not about the "
          "family's memory. What `remind` lists now, to answer, move or remove:")
_BELOW = ("A new one without a time in their words: set nothing, ask when.\n"
          "One to remove or move that fits several here: change nothing, ask which. "
          "All of them: each one.")

# The scheduler's weekdays, Monday first (`lib/stack/schedule.py`).
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# How many words each kind of time takes in the text command, its keyword
# included. A local command gets its arguments as plain words. Because of
# that, the grammar reads the time. The rest is the text.
_WHEN_WORDS = {"in": 2, "daily": 2, "at": 3, "weekly": 3}

# A local time as the tool asks for it.
# A clock time, which a daily reminder may give alone.
_AT = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?")
_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def remind_tool(api: CommandRunner, *, speak: bool = True) -> TypedTool:
    """The `remind` tool: a call's fields add a reminder and, with `speak`, its
    spoken entry, list a person's reminders, or remove both entries of one.

    The call's result is the scheduler's output, or "Error: ..." when the
    fields cannot be read or the core API refuses the message.

        tools = Tools(..., typed=[remind_tool(api)])
        # the model calls remind with {"action": "add", "text": "Pizza", "in_minutes": 10}
        # the result: "Added remind-bart-a41c07: ..., next Sat 2026-10-31 18:40"
    """
    async def run(fields: dict, turn: Turn) -> Result:
        try:
            asked = _Asked.read(fields)
        except ValueError as e:
            failed = Result(f"Error: {e}", error=True)
            return Result(failed.text, True, ((_named(fields), failed),))
        if asked.listing:
            text = await _listed(api, asked.person, turn.person)
            read = Result(text, error=text.startswith("Error:"))
            return Result(text, read.error, ((asked.line, read),))
        if asked.remove:
            lines = removal_lines(asked.remove)
        else:
            message = _message(asked.when, asked.text, asked.person or turn.person, turn)
            lines = _with_spoken(message, turn, speak=speak)
        text = await _schedule(api, lines)
        ran = Result(text, error=text.startswith("Error:"))
        return Result(text, ran.error, ((asked.line, ran),))
    return TypedTool(SCHEMA, remind_line, run)


def reminders_asked(api: CommandRunner) -> Callable[[Message], Awaitable[tuple[list[str], list[str]]]]:
    """The context of a message about a reminder or a timer: what the sender has set.

    The returned call gives the context lines and then the list alone. The
    list counts as read by the turn (`Turn.printed`). Both are [] for
    any other message, and nothing is asked then.
    A scheduler that cannot be read gives its error in place of the list,
    because the model would otherwise say that there are no reminders. An error
    is no list.

        asked = reminders_asked(api)
        await asked(Message(..., sender="@homer:simpson", text="which reminders do I have?"))
        # (["Their message is about a reminder ...\\nReminders for homer. ...\\nremind-homer-3f9a1c ..."],
        #  ["Reminders for homer. ...\\nremind-homer-3f9a1c ..."])
        await asked(Message(..., text="what's on the groceries list?"))      # ([], [])
    """
    async def lines(message: Message) -> tuple[list[str], list[str]]:
        if not _REMINDER.search(message.text):
            return [], []
        try:
            listed = await _listed(api, "", message.person)
        except OSError as e:
            listed = f"Error: {e}"
        return [f"{_ABOVE}\n{listed}\n{_BELOW}"], [] if listed.startswith("Error:") else [listed]
    return lines


def remind_line(fields: dict) -> str | None:
    """The line a `remind` call stands for, or None when its fields cannot be read.

        >>> remind_line({"action": "add", "text": "Take out the trash", "at": "2026-11-03T08:00"})
        "remind 'Take out the trash' --when 'at 2026-11-03 08:00'"
        >>> remind_line({"action": "add", "text": "Pizza", "in_minutes": 10, "for": "Bart"})
        "remind Pizza --when 'in 10m' --for bart"
        >>> remind_line({"action": "add", "text": "Tea", "at": "2026-11-03T17:00",
        ...              "repeat": "weekly"})
        "remind Tea --when 'weekly tue 17:00'"
        >>> remind_line({"action": "remove", "name": "remind-homer-3f9a1c"})
        'remind remove remind-homer-3f9a1c'
        >>> remind_line({"action": "list", "for": "Homer"})
        'core schedule list --for homer'
        >>> remind_line({"action": "add", "text": "Trash", "at": "tomorrow 8"}) is None
        True
    """
    try:
        return _Asked.read(fields).line
    except ValueError:
        return None


def remind(api: CommandRunner, *, speak: bool = True) -> Local:
    """The text command `remind`, for a person's `!remind` and a line the model
    wrote as its text. The model is offered the tool instead.

    `remind <when> <text> [--for <person>]` adds the message. With `speak`,
    it also adds the spoken entry. `remind remove <name>` removes both. The
    handler returns the scheduler's output, or "Error: ... (exit N)" when
    the core API refuses the message. Words without a time raise the
    ValueError of `schedule_line`, and the `stack` tool reports it.

        tools = Tools(..., local={"remind": ("", "", remind(api))})
        # a person writes: !remind in 10m Get the pizza out
    """
    async def handler(args: str, turn: Turn) -> str:
        words = args.split()
        if words[:1] == ["remove"] and len(words) == 2:
            return await _schedule(api, removal_lines(words[1]))
        return await _schedule(api, schedule_lines(args, turn, speak=speak))
    return handler


def schedule_line(args: str, turn: Turn) -> list[str]:
    """The `core schedule add` argv for the text command `remind <args>`, set by `turn.person`.

    The reminder goes to `turn.person`, or to the person after `--for`.
    The entry's name is `remind-<person>-<6 hex digits>`, unique per call.
    Raises ValueError, with the usage, when the words do not start with a time.

        schedule_line("in 4m Get the cake out", Turn(person="marge", room="!kitchen:simpson"))
        # ["core", "schedule", "add", "remind-marge-3f9a1c", "in 4m",
        #  "--title", "Get the cake out", "--by", "marge", "--for", "marge",
        #  "--", "messages", "send", "!kitchen:simpson", "Get the cake out",
        #  "--as", "agent", "--mention", "marge"]
    """
    words = args.split()
    person = turn.person
    if "--for" in words:
        i = words.index("--for")
        person = words[i + 1].lower()
        del words[i:i + 2]
    size = _WHEN_WORDS.get(words[0] if words else "")
    if not size or len(words) <= size:
        raise ValueError(f"start with the time, then the text: {USAGE}")
    return _message(" ".join(words[:size]), " ".join(words[size:]), person, turn)


def spoken_text(text: str, person: str, turn: Turn) -> str:
    """What the house hears when the reminder is due, in the turn's language.

    >>> spoken_text("Take out the trash", "homer", Turn(person="marge", room="!r", language="en"))
    'Reminder for Homer: Take out the trash'
    >>> spoken_text("Get the cake out", "marge", Turn(person="marge", room="!r", language="en"))
    'Reminder: Get the cake out'
    """
    if person == turn.person:
        return LANGUAGES.text("reminder", turn.language).format(text=text)
    return LANGUAGES.text("reminder_for", turn.language).format(text=text,
                                                               person=person.capitalize())


def schedule_lines(args: str, turn: Turn, *, speak: bool = True) -> list[list[str]]:
    """The `core schedule add` argvs for `remind <args>`: the message, then its spoken entry.

    The spoken entry has the message's name with `SPOKEN` at its end and
    the same time. It runs `ai say` in the turn's language. Without
    `speak`, the message comes alone.

        schedule_lines("in 4m Get the cake out", Turn(person="marge", room="!kitchen:simpson",
                                                      language="en"))
        # [[..., "remind-marge-3f9a1c", "in 4m", ..., "messages", "send", ...],
        #  ["core", "schedule", "add", "remind-marge-3f9a1c-say", "in 4m",
        #   "--title", "Reminder: Get the cake out", "--by", "marge", "--for", "marge",
        #   "--", "ai", "say", "--language", "en", "Reminder: Get the cake out"]]
    """
    return _with_spoken(schedule_line(args, turn), turn, speak=speak)


def removal_lines(name: str) -> list[list[str]]:
    """The `core schedule remove` argvs for a reminder: its message and its spoken entry.

    >>> removal_lines("remind-homer-3f9a1c-say")
    [['core', 'schedule', 'remove', 'remind-homer-3f9a1c'], ['core', 'schedule', 'remove', 'remind-homer-3f9a1c-say']]
    """
    name = name.removesuffix(SPOKEN)
    return [["core", "schedule", "remove", name], ["core", "schedule", "remove", name + SPOKEN]]


# ── Scheduling ──────────────────────────────────────────────────────────────

def _message(when: str, text: str, person: str, turn: Turn) -> list[str]:
    """The `core schedule add` argv of a reminder's message, set by `turn.person`."""
    return ["core", "schedule", "add", f"remind-{person}-{uuid.uuid4().hex[:6]}", when,
            "--title", text, "--by", turn.person, "--for", person,
            "--", "messages", "send", turn.room, text, "--as", "agent", "--mention", person]


def _with_spoken(message: list[str], turn: Turn, *, speak: bool) -> list[list[str]]:
    """The message's argv, then, with `speak`, its spoken entry's."""
    if not speak:
        return [message]
    name, when, person = message[3], message[4], message[message.index("--for") + 1]
    said = spoken_text(message[message.index("--title") + 1], person, turn)
    language = ["--language", turn.language] if turn.language else []
    return [message, ["core", "schedule", "add", name + SPOKEN, when, "--title", said,
                      "--by", turn.person, "--for", person, "--", "ai", "say", *language, said]]


async def _schedule(api: CommandRunner, lines: list[list[str]]) -> str:
    """Run a reminder's message argv, then its spoken entry's, if any.

    The message's output, or "Error: ... (exit N)" when the core API
    refuses it. A spoken entry that cannot be added is noted after the
    output; one already gone at a removal is not."""
    message, *spoken = lines
    text, code = await api.run(message)
    text = text.strip() or "(no output)"
    if code != 0:
        return f"Error: {text} (exit {code})"
    if spoken and (said := await api.run(spoken[0]))[1] != 0 and message[2] == "add":
        text += f"\n(Not said in the house: {said[0].strip()})"
    return text


# ── Listing ─────────────────────────────────────────────────────────────────

# The command that lists what is scheduled, `--for` or `--by` a person.
_LIST = ("core", "schedule", "list")
# Over the reminders the model reads. The scheduler writes the words after `next`
# (`lib/stack/day_words`). A model that puts a bare 18:15 into words itself can
# leave out whether it is morning or evening. The heading also asks for the
# repeat, because the words after `next` name only the next time.
_HEADING = ("Reminders for {person}. In the answer, say each time with the words after `next`: "
            "the day, the time in digits and the part of the day. "
            "For a `daily` or `weekly` one, say that it repeats:")


async def _listed(api: CommandRunner, person: str, asker: str) -> str:
    """The reminders for `person`. For the asker, by name or as "", those the
    asker set for other people follow. "Error: ... (exit N)" when the
    scheduler does not answer."""
    person = person or asker
    text, code = await api.run([*_LIST, "--for", person])
    if code != 0:
        return f"Error: {text.strip()} (exit {code})"
    own = _reminders_in(text)
    listed = [_HEADING.format(person=person), *own] if own else [f"No reminders for {person}."]
    if person != asker:
        return "\n".join(listed)
    text, code = await api.run([*_LIST, "--by", asker])
    if code != 0:
        return f"Error: {text.strip()} (exit {code})"
    others = [line for line in _reminders_in(text) if line not in own]
    if others:
        listed += [f"Set by {asker} for other people, not {asker}'s own:", *others]
    return "\n".join(listed)


def _reminders_in(schedule: str) -> list[str]:
    """The lines of the reminders in the scheduler's list, without their spoken
    entries and without other scheduled commands."""
    return [line for line in schedule.splitlines()
            if line.startswith("remind-") and not line.split()[0].endswith(SPOKEN)]


# ── Reading a call's fields ─────────────────────────────────────────────────

@dataclass(frozen=True)
class _Asked:
    """What a `remind` call asks for, read from its fields."""

    text: str = ""
    # The scheduler's time: `in 4m`, `at 2026-11-03 08:00`, `daily 08:00`, `weekly tue 08:00`.
    when: str = ""
    # The person to remind, or "" for the one asking.
    person: str = ""
    # The name of the reminder to remove, or "" for an add.
    remove: str = ""
    # Whether the call asks for the person's reminders.
    listing: bool = False

    @classmethod
    def read(cls, fields: dict) -> _Asked:
        """Raises ValueError with one line that names the field to fix and gives an example."""
        action = _field(fields, "action").lower() or "add"
        if action == "remove":
            name = _field(fields, "name")
            if not name:
                raise ValueError('`name` is missing: the reminder\'s name, e.g. '
                                 '"name": "remind-homer-3f9a1c".')
            return cls(remove=name)
        if action not in ("add", "list"):
            raise ValueError(f'`action` must be "add", "list" or "remove", e.g. "action": "add", '
                             f"not {action!r}.")
        text = _field(fields, "text")
        if action == "add" and not text:
            raise ValueError('`text` is missing: what to remind of, e.g. "text": "Müll rausbringen".')
        person = _field(fields, "for").lower()
        if len(person.split()) > 1:
            raise ValueError(f'`for` takes one person, by their name in the family, e.g. '
                             f'"for": "homer", not {person!r}.')
        if action == "list":
            return cls(person=person, listing=True)
        return cls(text=text, when=_when(fields), person=person)

    @property
    def line(self) -> str:
        """The line the call stands for: the reminder named by its text, its time an option."""
        if self.listing:
            return shlex.join([*_LIST, *(["--for", self.person] if self.person else [])])
        if self.remove:
            return f"remind remove {shlex.quote(self.remove)}"
        words = ["remind", shlex.quote(" ".join(self.text.split())), "--when", shlex.quote(self.when)]
        return " ".join(words + (["--for", shlex.quote(self.person)] if self.person else []))


def _named(fields: dict) -> str:
    """The line for a call whose fields cannot be read, named by what can be read:
    its text, or the name to remove. A later call that works names the same, so
    it repairs this one (`familiar.toolbox.changes`). A list is named as the
    read it is, because a failed read is no failed change."""
    def readable(name: str) -> str:
        try:
            return " ".join(_field(fields, name).split())
        except ValueError:
            return ""
    if readable("action").lower() == "list":
        return shlex.join(_LIST)
    if readable("action").lower() == "remove":
        name = readable("name")
        return f"remind remove {shlex.quote(name)}" if name else "remind remove"
    text = readable("text")
    return f"remind {shlex.quote(text)}" if text else "remind"


def _when(fields: dict) -> str:
    """The scheduler's time for the time fields; raises ValueError naming the field."""
    at, minutes = _field(fields, "at"), _field(fields, "in_minutes")
    repeat = _field(fields, "repeat").lower()
    if minutes:
        if at or repeat:
            raise ValueError('give `at` or `in_minutes`, not both: e.g. "in_minutes": 10.')
        if not minutes.isdigit() or int(minutes) < 1:
            raise ValueError(f'`in_minutes` must be a whole number of minutes, e.g. '
                             f'"in_minutes": 10, not {minutes!r}.')
        return f"in {int(minutes)}m"
    if repeat not in ("", "daily", "weekly"):
        raise ValueError(f'`repeat` must be "daily" or "weekly", e.g. "repeat": "daily", '
                         f"not {repeat!r}.")
    if not at:
        raise ValueError('no time: give `at` as local time, e.g. "at": "2026-11-03T08:00", '
                         'or `in_minutes`, e.g. "in_minutes": 10.')
    if repeat == "daily" and (clock := _CLOCK.fullmatch(at)):
        return f"daily {int(clock[1]):02d}:{clock[2]}"
    try:
        when = datetime.fromisoformat(at) if _AT.fullmatch(at) else None
    except ValueError:
        when = None
    if when is None:
        raise ValueError(f'`at` must be local time as YYYY-MM-DDTHH:MM, e.g. '
                         f'"at": "2026-11-03T08:00", not {at!r}.')
    clock = when.strftime("%H:%M")
    if repeat == "daily":
        return f"daily {clock}"
    if repeat == "weekly":
        return f"weekly {_DAYS[when.weekday()]} {clock}"
    return f"at {when.strftime('%Y-%m-%d')} {clock}"


def _field(fields: dict, name: str) -> str:
    """A field's value as text, "" when it is missing or empty.

    Raises ValueError, naming the field, for a value that is no text or whole number."""
    value = fields.get(name)
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"`{name}` must be text or a whole number, not {value!r}.")  # noqa: TRY004, the tool reports a ValueError
    return str(value).strip()
