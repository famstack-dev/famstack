"""The bot runtime: what every bot the bot runner loads is built on.

A bot is a `MicroBot` subclass in `stacklets/<id>/bot/<name>.py` (the bot
contract in docs/agent/dev.md). The runtime logs it in and keeps its session
and keys across restarts. It accepts invitations and runs the sync loop. It
turns a voice message into text before a handler sees it, and tells each
handler which room a message came from:

    from stack.bot import MicroBot, RoomContext

    class ArchivistBot(MicroBot):
        name = "archivist"

        def register_callbacks(self, client):
            ...

`voice` is the decoding of voice messages (`stack.bot.voice`), for a bot
that reads a transcript back. `EYES`, `CHECK` and `CROSS` are the
reactions bots answer with: seen, done, failed. A bot that posts text from
outside cuts it with `cut_to_size`, and `post_source_message` raises
`MessageTooLarge` when the homeserver still refuses it.

The runtime only loads inside the bot runner's container, which installs
its packages (`nio`, `aiohttp`, `loguru`). The host CLI never imports it.
"""

from stack.matrix.event_size import MessageTooLarge, cut_to_size, message_size

from . import voice
from .microbot import CHECK, CROSS, EYES, MicroBot
from .room_context import RoomContext, context_for, normalize_alias

__all__ = ["CHECK", "CROSS", "EYES", "MessageTooLarge", "MicroBot", "RoomContext",
           "context_for", "cut_to_size", "message_size", "normalize_alias", "voice"]
