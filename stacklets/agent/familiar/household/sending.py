"""Sending: a note or a link, now, into another person's private chat with the bot.

The model names the person and the text with the `send` tool (`send_tool`):

    {"to": "Marge", "text": "The dentist's letter: https://home.example/go/card/document-7f3a"}

The tool writes the rest. It finds the person (`Ports.find_people`), adds who
asked in the turn's language and runs one command:

    messages send --to marge --as agent "From Homer: The dentist's letter: https://..."

The model never writes the sender or a room. The receiver therefore always
sees who asked, and a message reaches one person of the family or nobody.

| The name fits | What happens |
|---|---|
| one person | the message is sent |
| two or more | the turn ends with the question who is meant (`Changes.asking`) |
| nobody | refused, because the bot writes only to the family |
| a person without a chat | refused |

The model can resolve a shared name itself: asked to write to "Mama", it passes
"Marge", although Jacqueline is "Mama" too. The tool therefore also reads the
asker's own words (`Ports.find_people.named_people`). A name in them that fits
several people is the same question, whatever `to` says and also in lowercase
(`_in_doubt`).

A message carries only links that a command of the turn printed. A link with a
mistyped host is sent as it was printed. Any other link sends nothing, because
the model can make up an address (`familiar.toolbox.printed_links`).

A turn sends at most `LIMIT` messages, because a model that loops must not
flood a phone. The same text to the same person goes out once in a turn.

A call has a line for its status line, its sentence and its record. It names
the person as the family does: `messages send Marge --text 'Dinner is ready'`.
"""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

from ..kernel import LANGUAGES
from ..toolbox import Result, TypedTool, links_in, with_printed_links

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from ..kernel import CommandRunner, FindPeople, Turn

__all__ = ["LIMIT", "SCHEMA", "send_line", "send_tool"]

# The most messages one turn sends.
LIMIT = 3

# The `send` tool as the model sees it. The text is fixed, because it is part
# of the prompt that the engine keeps in its cache.
SCHEMA = {
    "type": "function",
    "function": {
        "name": "send",
        "description": ("Send a note or a link now to another person of the family, in their own "
                        "chat with me. Only when asked to send or tell someone something. For "
                        "several people, make several calls. Who asked is added for you. Then "
                        "show in the answer what was sent."),
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string",
                       "description": "one person, by the name the message uses, e.g. Marge"},
                "text": {"type": "string",
                         "description": "what to tell them, with the link when there is one"},
            },
            "required": ["to", "text"],
        },
    },
}

# How the command says that the person has no private chat with the bot
# (`stacklets/messages/cli/send.py`). The turn tells it in its own language.
_NO_CHAT = "has no private chat"


def send_tool(api: CommandRunner, family: FindPeople) -> TypedTool:
    """The `send` tool: a call's fields become one message to one person.

    The result has the text as it was sent, because the answer shows it. A
    call that sends nothing is a failed change with its reason.

        tools = Tools(..., typed=[send_tool(api, ports.find_people)])
        # the model calls send with {"to": "Marge", "text": "Dinner is ready"}
        # the result: 'Sent to Marge: "From Homer: Dinner is ready". ...'
    """
    sent, refused = _SentInTurn(), _SentInTurn()

    async def run(fields: dict, turn: Turn) -> Result:
        to, text = _field(fields, "to"), _field(fields, "text")
        if not to or not text:
            return _refused(send_line(fields), "Error: give `to`, one person, and `text`, what to tell them.")
        people = await family.find_people(to)
        if len(people) < 2 and (doubt := _in_doubt(await family.named_people(turn.message), people)):
            return _refused(send_line(fields), _several(*doubt))
        if len(people) != 1 or not people[0][1]:
            return _refused(send_line(fields), _nobody_to_send_to(to, people, turn))
        (name, account), = people
        first_name = name.split()[0]
        text, unprinted = with_printed_links(text, turn.printed)
        if unprinted:
            refused.of(turn).add((account, ""))
            return _made_up(first_name, unprinted, turn)
        line = send_line({"to": first_name, "text": text})
        done = sent.of(turn)
        if (account, text) in done:
            return Result(f"Not sent again: {first_name} got this text in this turn.")
        if len(done) >= LIMIT:
            return _refused(line, LANGUAGES.text("send_limit", turn.language))
        message = LANGUAGES.text("sent_from", turn.language).format(
            person=turn.person.capitalize(), text=text)
        output, code = await api.run(["messages", "send", "--to", account, "--as", "agent", message])
        if code != 0:
            no_chat = _NO_CHAT in output
            return _refused(line, _no_chat(first_name, turn) if no_chat else output.strip())
        done.add((account, text))
        told = f'Sent to {first_name}: "{message}". Show this text in your answer.'
        return Result(told, parts=((line, Result(told)), *_still_refused(first_name, account, text, refused, turn)))
    return TypedTool(SCHEMA, send_line, run)


def send_line(fields: dict) -> str:
    """The line a `send` call stands for, with what its fields give.

    >>> send_line({"to": "Marge", "text": "Dinner is ready"})
    "messages send Marge --text 'Dinner is ready'"
    >>> send_line({"text": "Dinner is ready"})
    "messages send --text 'Dinner is ready'"
    """
    to, text = _field(fields, "to"), _field(fields, "text")
    return " ".join(["messages send", *([shlex.quote(to)] if to else []),
                     *(["--text", shlex.quote(text)] if text else [])])


# ── What one turn sent ────────────────────────────────────────────────────

class _SentInTurn:
    """What each conversation's current turn did, as `(account, text)` pairs: the
    messages it sent, or with an empty text the people it refused a link for.

    A conversation answers one turn at a time, so its next turn replaces the
    entry of the last one.
    """

    def __init__(self):
        self._turns: dict[tuple[str, str | None], tuple[float, set[tuple[str, str]]]] = {}

    def of(self, turn: Turn) -> set[tuple[str, str]]:
        """What `turn` sent so far, to add to."""
        conversation = (turn.room, turn.thread)
        started, done = self._turns.get(conversation, (None, set()))
        if started != turn.started:
            done = set()
            self._turns[conversation] = (turn.started, done)
        return done


# ── Why nothing is sent ───────────────────────────────────────────────────

def _in_doubt(named: Mapping[str, Sequence[tuple[str, str]]],
              receiver: Sequence[tuple[str, str]]) -> tuple[str, list[str]] | None:
    """The first name of the message that leaves open who is meant, and whom it fits.

    `named` holds the names in the message with the people each fits. None when
    the message settles it: it names the receiver by a name that is theirs alone
    ("tell Bart that Mama is late"), or one of the people the shared name fits
    ("Mama, I mean Marge").
    """
    clear = {people[0] for people in named.values() if len(people) == 1}
    if clear.intersection(receiver):
        return None
    for name, people in named.items():
        if len(people) > 1 and not clear.intersection(people):
            return name, _short_names([full for full, _ in people])
    return None


def _short_names(names: list[str]) -> list[str]:
    """The first names, or the full names when two people share a first name."""
    first = [name.split()[0] for name in names]
    return first if len(set(first)) == len(first) else names


def _nobody_to_send_to(to: str, people, turn: Turn) -> str:
    """Why `to` names no one person who can get a message."""
    if len(people) > 1:
        return _several(to, [name for name, _ in people])
    if people:
        return _no_chat(people[0][0].split()[0], turn)
    return LANGUAGES.text("only_family", turn.language)


def _several(name: str, choices: list[str]) -> str:
    """The refusal of a name that fits several people. `familiar.toolbox.changes`
    reads this form and asks the person."""
    return f"'{name}' matches several people: {'; '.join(choices)}. Name the person more exactly."


def _no_chat(name: str, turn: Turn) -> str:
    return LANGUAGES.text("no_chat", turn.language).format(person=name)


def _made_up(name: str, links: list[str], turn: Turn) -> Result:
    """The refusal of a text with links that no command printed. The model reads what
    to do, and the person reads why. The line has no text, so the corrected message to
    the same person repairs it (`exact_with` in the command table)."""
    told = Result(LANGUAGES.text("unprinted_link", turn.language), error=True)
    return Result(f"Error: nothing was sent. No command of this turn printed {', '.join(links)}. "
                  "Run the command that prints the link, then copy the link exactly from its output.",
                  True, ((send_line({"to": name}), told),))


def _still_refused(name: str, account: str, text: str, refused: _SentInTurn, turn: Turn) -> tuple:
    """The refused link to `account` once more, when this sent text carries no link.

    A sent message repairs a refused one to the same person (`exact_with` in the
    command table). Only a message with a printed link is the corrected one. Any
    other message leaves the person who asked told that the link was not sent."""
    if (account, "") not in refused.of(turn) or links_in(text):
        return ()
    return _made_up(name, [], turn).parts


def _refused(line: str, reason: str) -> Result:
    failed = Result(reason, error=True)
    return Result(reason, True, ((line, failed),))


def _field(fields: dict, name: str) -> str:
    """A field's value on one line, "" when it is missing. One line, because
    the command runner's connection ends a command at a line break."""
    return " ".join(str(fields.get(name) or "").split())
