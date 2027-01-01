"""The composition root: `build_agent` makes the parts and gives them to the Agent.

All of familiar's wiring starts in this one function. A channel (the
Matrix bot) reads its own settings and implements the ports. `build_agent`
makes every part from them and returns an `Agent` ready to `start`. A test
builds an Agent the same way, with fake ports and a scripted model.

    settings = Settings(records=Path("/data/familiar/stacky"), profile=Path("profiles/stacky"),
                        name="Stacky", tool="stack", namespace="famstack", language="en",
                        plugins=("personality", "aloud"),
                        commands=(("stack memory list show|add ...", "Show and change the lists"),))
    agent = build_agent(settings, Ports(model=model, commands=StackAPI(token=token), lists=lists,
                                        context=cards, channel=matrix, speaker=speaker),
                        plugins=[status_notice], local_commands={"voice": voice_command})
    await agent.start()

What it makes, from the settings and the ports, and where:

| Part | Made from | Made in |
|---|---|---|
| activation | the triggers (direct chat, a voice room, the bot's name, "!", its threads, replies) with the `Channel`, `Ports.now` and the conversations | here |
| conversations | `Settings.records / "conversations"` | here |
| tools | the command lines, the bot's own commands and the skills. The typed tools `remind`, `change_list` and `send` (with `Ports.find_people`). Those of `typed_tools=` | `familiar.agent.capabilities` |
| plugins | `Settings.plugins` (personality, aloud with the `Speaker`) and voice mode with the `Speaker`, then the bot's own (`plugins=`) | `familiar.agent.capabilities` |
| prompt cache | the `Model` and the budgets, the rules (the profile's, its skills, the command docs, the typed tools' lines, the plugins' sections) and the `ContextSource` | `familiar.agent.shared_prompt` |
| turns | the `ContextSource` (a message's context, the list titles), `Settings.timezone`, `Ports.detect_language` | `familiar.agent.turn_answering` |
| answerers | courtesy (for voice rooms), direct commands, the model turn | `familiar.agent.turn_answering` |
| promotion | the conversations, the plugins, the `Channel`, the turns' language | `familiar.agent.agent` |
| records | `Settings.records`: the turn records, the prefill log | here |

A composition root keeps the wiring in one place. There a reader sees
which parts exist and how they connect. Each part is made by the module
the table names, and nothing else knows how it is made.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..kernel import Plugin, Plugins, Ports
from ..sessions import Conversations, Records
from .activation import Activation, Command
from .agent import Agent
from .capabilities import LocalCommands, TypedTools, capabilities_for, plugins_for
from .settings import Settings
from .shared_prompt import prompt_cache_for
from .turn_answering import answerers_for, turns_for

__all__ = ["build_agent"]


def build_agent(settings: Settings, ports: Ports, *, plugins: Sequence[Plugin] = (),
                local_commands: LocalCommands | None = None,
                typed_tools: TypedTools = ()) -> Agent:
    """An Agent with every part made from `settings` and `ports`, not started yet.

    `plugins` are the bot's own plugins, heard after the ones `settings`
    names (the Matrix bot's status-line notice). `local_commands` are
    commands the channel answers itself, offered to the model next to the
    command line's (the Matrix bot's `voice "<text>"`): name -> (usage,
    help, handler). `typed_tools` are the adapter's own tools with fields. They
    add to the fixed ones or replace them (`capabilities_for`).

    Makes no request and writes nothing but the records folder. `start`
    calibrates and warms.

        agent = build_agent(Settings(records=tmp, profile=Path("profiles/stacky"), name="Max"),
                            fake_ports)
        await agent.answer(Message(room="!dm:simpson", sender="@marge:simpson", text="hi",
                                   audience=("marge",)))
    """
    records = Records(settings.records, settings.namespace)
    conversations = Conversations(settings.records / "conversations", settings.namespace)
    turns = turns_for(settings, ports)
    offer = capabilities_for(settings, ports, local_commands or {}, typed_tools)
    plugin_set = Plugins([*plugins_for(settings, ports, offer), *plugins])
    cache = prompt_cache_for(settings, ports, offer, plugin_set, conversations)
    return Agent(activation=_activation(settings, ports, conversations),
                 conversations=conversations, cache=cache, turns=turns,
                 answerers=answerers_for(settings, ports, offer, plugin_set, turns),
                 channel=ports.channel, records=records, plugins=plugin_set)


def _activation(settings: Settings, ports: Ports, conversations: Conversations) -> Activation:
    """Build message activation triggers, dropping "!" when direct commands are off."""
    activation = Activation.default(ports.channel, conversations, now=ports.now)
    if not settings.direct_commands:  # a "!" message is then no command
        activation.triggers = [t for t in activation.triggers if not isinstance(t, Command)]
    return activation
