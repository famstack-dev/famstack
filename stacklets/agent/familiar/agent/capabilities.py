"""What the agent can do and say: its tools and its plugins, chosen by the settings and the speaker.

`build_agent` asks this module for two things (`familiar.agent.assembly`):

- `capabilities_for` makes the model's offer: the `stack` tool, the
  `remind` tool, the `change_list` tool, when the bot can find people the
  `send` tool, and the adapter's own typed tools. The `stack` tool holds the command lines, the bot's own
  commands and the skills. It also makes `aloud` when the settings name it
  and the bot has a speaker.
- `plugins_for` makes the plugins that `Settings.plugins` names, in that
  order. With a speaker, voice mode comes last.

Both depend on one fact: whether the bot has a `Speaker`. For that reason
they live together.

    offer = capabilities_for(settings, ports, local_commands={"voice": voice_command})
    offer.tools.schemas        # what the model is offered
    plugins_for(settings, ports, offer)
    # [Personality, Aloud, VoiceMode]

Voice rooms need no setting: a bot with a `Speaker` has voice mode, and
voice mode speaks the turns of voice rooms (`familiar.presence.voice_mode`). The
bot's settings choose only what the other rooms get, for example `aloud`.

With a speaker the agent speaks only through these plugins. `stack ai
say` is not offered to the model. Two commands that both speak left the
model choosing between them, and its choice was unreliable. A call to it
is answered per turn. In a voice room, every answer is spoken already.
Elsewhere, the answer is to use `stack aloud`.

| `Settings.plugins` | A voice room | Any other room |
|---|---|---|
| `("personality", "aloud")` | voice mode speaks every turn | an answer is spoken when asked |
| `()` | voice mode speaks every turn | nothing is spoken |
| `("voice",)` | as `()`, and one warning in the log | as `()` |
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..household import list_tool, remind, remind_tool, send_tool
from ..kernel import Plugin, Ports
from ..presence import IN_A_VOICE_ROOM, Aloud, Personality, StatusLines, VoiceMode
from ..toolbox import CommandTable, Local, Skills, Tools, TypedTool
from .settings import Settings

__all__ = ["Capabilities", "LocalCommands", "TypedTools", "capabilities_for", "plugins_for"]

# The log lines keep the composition root's name, which the operators know.
_log = logging.getLogger("agent.assembly")

# familiar's own folder: its status lines are in `status/`.
FAMILIAR = Path(__file__).resolve().parents[2]

# Commands the channel answers itself: name -> (usage, help, handler).
LocalCommands = Mapping[str, tuple[str, str, Local]]

# The adapter's own tools with fields, in the order the model is offered them.
TypedTools = Sequence[TypedTool]


@dataclass(frozen=True)
class Capabilities:
    """The model's offer, and what it was made from.

    `table` holds the status lines and change sentences of the commands.
    `aloud` is None when the settings do not name it or the bot has no
    speaker.

        offer = capabilities_for(settings, ports)
        offer.aloud is None        # True for a bot without a speaker
    """

    skills: Skills
    table: CommandTable
    tools: Tools
    aloud: Aloud | None


def capabilities_for(settings: Settings, ports: Ports,
                     local_commands: LocalCommands,
                     typed_tools: TypedTools = ()) -> Capabilities:
    """The skills, the command table, `aloud` and the tools for `settings` and `ports`.

    Reads the profile's skills, the command roots' `status.toml` files and
    the granted commands' table.
    Makes no request.

    `typed_tools` come after the fixed typed tools. A fixed one is left out
    when one of them has its name, or names it in `TypedTool.replaces`.

        capabilities_for(Settings(records=tmp, profile=Path("profiles/stacky"), name="Max"),
                         fake_ports, {}).tools
    """
    skills = _skills(settings, speaker=ports.speaker is not None)
    table = CommandTable.discover(list(settings.command_roots), FAMILIAR / "status",
                                  tool=settings.tool, granted=settings.granted_table)
    aloud = Aloud(say=ports.speaker.say, detect_language=ports.detect_language) \
        if ports.speaker and settings.has_aloud(ports) else None
    return Capabilities(skills, table, _tools(settings, ports, skills, table, aloud,
                                              local_commands, typed_tools), aloud)


def plugins_for(settings: Settings, ports: Ports, offer: Capabilities) -> list[Plugin]:
    """The plugins that `Settings.plugins` names, then voice mode with a speaker.

    The plugins keep the order of `Settings.plugins`. An unknown name and the old `voice` name are skipped with a warning.

        plugins_for(Settings(..., plugins=("personality", "aloud")), ports_with_speaker, offer)
        # [Personality, Aloud, VoiceMode]
    """
    chosen: list[Plugin] = []
    for name in settings.plugins:
        if name == "aloud":
            if offer.aloud:
                chosen.append(offer.aloud)
        elif name == "voice":
            _log.warning("plugin 'voice' ignored: voice mode is a room mode now, set in a "
                         "room's config to make it a voice room")
        elif name == "personality":
            persona = (settings.profile / "personality.md").read_text(encoding="utf-8")
            chosen.append(Personality(persona))
        else:
            _log.warning("unknown plugin %r; skipped", name)
    if ports.speaker:
        chosen.append(VoiceMode(say=ports.speaker.say, lines=StatusLines(offer.table),
                                line_of=offer.tools.line,
                                detect_language=ports.detect_language))
    return chosen


# ── The model's offer ─────────────────────────────────────────────────────

def _skills(settings: Settings, *, speaker: bool) -> Skills:
    """Discover skills from the bot profile and every configured command root.

    A skill that needs the speaker is left out without one: its commands
    are not offered then."""
    return Skills.discover([settings.profile / "skills",
                            *(path for root in settings.command_roots
                              for path in sorted(Path(root).glob("*/skills")))],
                           have=("speaker",) if speaker else ())


def _tools(settings: Settings, ports: Ports, skills: Skills, table: CommandTable,
           aloud: Aloud | None, local_commands: LocalCommands,
           typed_tools: TypedTools) -> Tools:
    """The command tool (the command lines, the bot's own commands, the
    skills), the `remind` tool, the `change_list` tool, the `send` tool and the adapter's `typed_tools`.

    A reminder is set with the `remind` tool's fields: the text command
    still runs (a person's `!remind`), but is not offered, because two ways to do one thing leave
    the model choosing between them (`familiar.household.reminders`). The
    `change_list` tool changes list items, and the model's item commands are
    refused with its name (`familiar.household.lists`). With a speaker the agent speaks only through its plugins: two commands
    that both speak left the model choosing between them, and it chose
    unreliably. A call to `ai say` is told, per turn, that every answer is
    spoken already (a voice room), or pointed to `aloud`.
    """
    speak = settings.speak_reminders and ports.speaker is not None
    local = {**local_commands, "remind": ("", "", remind(ports.commands, speak=speak))}
    commands = list(settings.commands)
    if ports.speaker:  # voice mode is there, for voice rooms
        commands = [(usage, help_) for usage, help_ in commands
                    if not usage.startswith(f"{settings.tool} ai say")]
        local["ai"] = ("", "", _ai_say(aloud, settings.tool))
    if aloud:
        local["aloud"] = aloud.command
    replaced = {name for tool in typed_tools for name in (tool.name, *tool.replaces)}
    fixed = [remind_tool(ports.commands, speak=speak), list_tool(ports.commands, ports.lists, settings.tool)]
    if ports.find_people:
        fixed.append(send_tool(ports.commands, ports.find_people))
    return Tools(ports.commands, commands=commands, local=local, skills=skills, table=table,
                 typed=[*(tool for tool in fixed if tool.name not in replaced), *typed_tools],
                 sees_pictures=ports.sees_pictures)


def _ai_say(aloud: Aloud | None, tool: str) -> Local:
    """What a call to `ai say` reads back, per turn: in a voice room that every
    answer is spoken already; elsewhere to use `aloud`, or, with no `aloud`,
    that the answer is read there, not heard."""
    async def answer(_args: str, turn) -> str:
        if turn.voice_room:
            return IN_A_VOICE_ROOM
        if aloud:
            return (f"Error: speaking goes through `{tool} aloud`: call it, then write what is to "
                    "be heard as your answer.")
        return "Error: here your answer is read, not heard. Write it as your answer."
    return answer
