"""The engine's ports, filled with famstack's adapters.

The engine needs four ports and a model (`familiar.Ports`, ADR-025).
`ports_for` fills them for the Matrix bot:

| Port | Adapter |
|---|---|
| `CommandRunner` | `StackAPI`, the host API, with the agent's token and signed audience (`bot.agent_secrets`) |
| `ContextSource` | `MemoryContext`, the memory's cards and the vault |
| `Channel` | the bot's `MatrixChannel` |
| `Speaker` | `MacSpeaker`, only when the stack offers `stack ai say` |

    ports = ports_for(bot, model, paths, speaks=True)
    ports.commands         # the StackAPI the speaker shares

The speaker is the one switch for speech. Without it, the engine speaks
nothing and a reminder arrives as text.
"""

from __future__ import annotations

from stack.ai.language import written_in

from ..familiar import OpenAIModel, Ports
from .agent_secrets import AgentSecrets
from .layout import BotPaths
from .mac_speaker import MacSpeaker
from .memory_context import MemoryContext
from .stack_api import StackAPI

__all__ = ["ports_for"]


def ports_for(bot, model: OpenAIModel, paths: BotPaths, *, speaks: bool) -> Ports:
    """Build `familiar.Ports` over Matrix, famstack memory, the host API and the speaker.

    `paths.secrets` is the secret store that holds the agent's token. It is
    read for each command. Because of this, a token that `stack up agent`
    writes later counts. Makes no request.
    """
    keys = AgentSecrets(paths.secrets)
    api = StackAPI(token=keys.token, sign=keys.signed_audience)
    return Ports(model=model, commands=api, context=MemoryContext.from_env(paths.vault),
                 channel=bot.channel, speaker=MacSpeaker(api) if speaks else None,
                 detect_language=written_in)
