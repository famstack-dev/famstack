"""The engine's ports, filled with famstack's adapters.

The engine needs six ports and a model (`familiar.Ports`, ADR-025).
`ports_for` fills them for the Matrix bot:

| Port | Adapter |
|---|---|
| `CommandRunner` | `StackAPI`, the host API, with the agent's token and signed audience |
| `Lists` | `ListsClient`, the memory's lists API, with the agent's token |
| `ContextSource` | `MemoryContext`, the memory's cards API |
| `Channel` | the bot's `MatrixChannel` |
| `FindPeople` | `MemoryContext`, the memory's person cards |
| `Speaker` | `MacSpeaker`, only when the stack offers `stack ai say` |
| `now` | the household's clock (`stack.clock`) |

    ports = ports_for(bot, model, paths, speaks=True)
    ports.commands         # the StackAPI the speaker shares

The speaker is the one switch for speech. Without it, the engine speaks
nothing and a reminder arrives as text.
"""

from __future__ import annotations

from stack import clock
from stack.ai.language import written_in

from ..familiar import CommandTable, OpenAIModel, Ports
from .bot_settings import TOOL
from .layout import BotPaths
from .memory_clients.lists_client import ListsClient
from .mac_speaker import MacSpeaker
from .memory_context import MemoryContext
from .stack_api import StackAPI, container_token, signed_with_container_key

__all__ = ["ports_for"]


def ports_for(bot, model: OpenAIModel, paths: BotPaths, *, speaks: bool) -> Ports:
    """Build `familiar.Ports` over Matrix, famstack memory, the host API and the speaker.

    The agent's tokens and audience key come from the environment, which
    `stack up agent` renders. The environment holds the current secret,
    because a new secret recreates the container. The command table says
    which option names the person who asked (`actor`). Makes no request.
    """
    table = CommandTable.discover([paths.stacklets], paths.familiar_root / "status", tool=TOOL,
                                  granted=paths.granted_table)
    api = StackAPI(token=container_token, sign=signed_with_container_key, table=table)
    context = MemoryContext.from_env()
    return Ports(model=model, commands=api, lists=ListsClient.from_env(), context=context, find_people=context,
                 channel=bot.channel, speaker=MacSpeaker(api) if speaks else None,
                 detect_language=written_in, now=lambda: clock.now().timestamp(),
                 # Asked per picture, because the bot has its vision reader only after its ports.
                 sees_pictures=lambda: bot._vision.has_vision(model_override=model.model))

