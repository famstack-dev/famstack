"""Direct commands: a message starting with "!" runs a command, no model.

Chat bots have long taken commands this way (IRC's "!", maubot's and
Matrix bridges' "!command"). A command is exact and instant. It is what an
admin types when they know what they want.

The model reads the result
afterwards, on the person's side of the conversation. Claude Code records
a `!` command the same way. Its output is part of what the person said,
because the person ran it. Written as the model's own tool call and
answer, it was copied: the model began to answer questions with raw
command output.

What a command line may do is the runner's business, not this module's.
The family agent runs it through its `stack` tool. The admin's allow
list and the person's attribution (`--as`) hold exactly as for the model,
because the same tool runs the command. An admin bot (Stacker in the
server room) can hand in a runner for its own commands.

    direct = DirectCommands(runner=tools_runner(tools), help_text=help_table)
    result = await direct.answer("!memory list show groceries", turn, conversation)

A worked example. Homer types "!memory list show groceries":

1. `command_in` finds the command line `memory list show groceries`.
2. The runner runs it through the `stack` tool, as Homer.
3. The conversation gets one more message on Homer's side:
   `<output of !memory list show groceries>` with the list's lines.
4. Homer sees the output as a code block. No model is asked.

A message that starts with "!!" is not a command: "!!Careful, Grandpa is coming"
is an ordinary message.

One command is the runtime's own and runs no `stack` line: "!forget" (or
"!clear") starts the room's conversation afresh, and the agent says so in
the person's language. The model reads nothing said there before. The old
conversation is kept aside, not deleted (`Conversation.set_aside`). It is
the way out when a room's history has gone wrong. In one room, a reply
that was a command line written as text was copied in every later turn.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from typing_extensions import override

from ..kernel import LANGUAGES, Turn, TurnResult
from ..toolbox import Tools

if TYPE_CHECKING:
    from ..sessions import Conversation

__all__ = ["FORGET", "PREFIX", "DirectCommands", "DirectCommandsAnswerer", "Runner", "help_for",
           "tools_runner"]

# What a direct command starts with.
PREFIX = "!"

# The commands that start the room's conversation afresh (`Conversation.set_aside`).
# The runtime answers them itself and never runs them as a `stack` line.
FORGET = ("forget", "clear")

# Runs one command line for a turn and returns what to show: the output,
# or the error as the runner words it.
Runner = Callable[[str, Turn], Awaitable[str]]


def tools_runner(tools: Tools) -> Runner:
    """A runner that calls the agent's command tool (`Tools.tool`) with the command line.

    The tool decides what the line may do: it keeps the admin's allow list
    and runs the line as the person.

        run = tools_runner(tools)
        await run("memory list show groceries", turn)
        # "Groceries (...): 2 open, 0 done\\n- [ ] Milk\\n- [ ] Eggs"
    """
    async def run(line: str, turn: Turn) -> str:
        return await tools.run(tools.tool, {"command": line}, turn)
    return run


def help_for(tools: Tools, also: Sequence[tuple[str, str]] = ()) -> str:
    """The answer to a bare "!": the commands a person can type after "!".

    First come the commands the `stack` tool offers. Then come those in `also`
    (usage, help), which a person types but the model is not offered (`remind`:
    the model has a tool for it).

        help_for(tools, also=[(reminders.USAGE, reminders.HELP)])
        # "Commands, typed after !:\\n```\\nmemory list show|add ...\\nmemory find <words>\\n```"
    """
    description = tools.schemas[0]["function"]["description"]
    lines = [ln.strip().removeprefix(f"{tools.tool} ") for ln in description.splitlines()[1:]
             if ln.startswith("  ")]
    lines += [f"{usage}  {help_}" for usage, help_ in also]
    lines.append(f"{FORGET[0]}   start this room's conversation afresh")
    return "Commands, typed after !:\n```\n" + "\n".join(lines) + "\n```"


class DirectCommands:
    """Answers "!<command>" messages by running the command.

    `help_text` answers a bare "!" or "!help": the commands there are.

        direct = DirectCommands(tools_runner(tools), help_text="!memory list show <list>")
        await direct.answer("!help", turn, conversation)
        # TurnResult(answer="!memory list show <list>")
        await direct.answer("What's on the shopping list?", turn, conversation)
        # None: not a direct command
    """

    def __init__(self, runner: Runner, *, help_text: str = ""):
        self.runner, self.help_text = runner, help_text

    @staticmethod
    def command_in(text: str) -> str | None:
        """The command line of a direct command, or None for anything else.

        >>> DirectCommands.command_in("!memory list show groceries")
        'memory list show groceries'
        >>> DirectCommands.command_in("!!Careful, Grandpa is coming") is None
        True
        """
        text = text.strip()
        if not text.startswith(PREFIX) or text.startswith(PREFIX * 2):
            return None
        return text[len(PREFIX):].strip()

    async def answer(self, text: str, turn: Turn, conversation) -> TurnResult | None:
        """Run the command in `text` and record the turn, or None if it is not one.

        The output goes into `conversation` as the person's message, because
        the model reads it in a later turn. A bare "!" or "!help" records
        nothing. "!forget" or "!clear" sets the conversation aside (`FORGET`).
        """
        line = self.command_in(text)
        if line is None:
            return None
        if line in ("", "help"):
            return TurnResult(answer=self.help_text or "Commands start with !, e.g. `!memory list show`.")
        if line.lower() in FORGET:
            conversation.set_aside()
            return TurnResult(answer=LANGUAGES.text("forgot", turn.language))
        result = (await self.runner(line, turn)).strip() or "(no output)"
        # The person's message, "!<command>", is already in the conversation.
        conversation.append({"role": "user", "content": f"<output of !{line}>\n{result}\n</output>"},
                            injected=f"{conversation.namespace}.direct")
        reply = f"```\n{result}\n```"
        return TurnResult(answer=reply)


class DirectCommandsAnswerer:
    """"!<command>" runs the command as typed, with no model (`familiar.answering.direct_commands`).

        DirectCommandsAnswerer(DirectCommands(tools_runner(tools)))
        # "!memory list show groceries" -> TurnResult(answer="```\\nGroceries: milk, eggs\\n```")
    """

    name = "direct"

    def __init__(self, direct: DirectCommands):
        self.direct = direct

    @override
    async def answer(self, turn: Turn, conversation: Conversation) -> TurnResult | None:
        if turn.photos:
            return None
        return await self.direct.answer(turn.message, turn, conversation)
