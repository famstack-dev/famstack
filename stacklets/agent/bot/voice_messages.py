"""Matrix voice messages: the `voice` command the model may call.

`VoiceMessages` answers the `voice "<text>"` local command.
It makes the text speakable. famstack's speech server synthesizes it
(`bot.speech_server`). Then it uploads the audio as a Matrix voice message
in the turn's room and thread.

    voice_messages = VoiceMessages(bot, has_aloud=True)
    usage, help_, handler = voice_messages.command
    await handler("Hello Homer", turn)   # "Sent as a voice message. It went to this chat only. ..."

The model calls it only when someone asks for a voice message, because an
answer in the chat is text. The command's help and its result say that the
house does not hear the message. Otherwise the model sends one in place of an
announcement and claims that the house heard it. Both name `stack aloud`, the
house speaker, only for a bot that has it. A failure is reported to the model as an
`Error:` line. Then the model can tell the person that nothing was sent.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from stack.ai.language import written_in
from stack.ai.speakable import speakable

from ..familiar import LANGUAGES, Turn

from .matrix_channel import record_sent
from .speech_server import SpeechServer, house_language
from .voice_message import voice_message_fields

__all__ = ["VoiceMessages"]

USAGE = 'voice "<text>"'
HELP = ("Send the text as a voice message to this chat only, when someone asks for a voice "
        "message, typed or spoken: an answer is text")
# What the help adds for a bot with `aloud`.
HELP_WITH_ALOUD = ". The house does not hear it: to say something in the house, use `stack aloud`"
# What the model reads back once the message is in the chat.
SENT = "Sent as a voice message. It went to this chat only. Nobody in the house heard it."
# What the result adds for a bot with `aloud`.
SENT_WITH_ALOUD = " If they asked to be heard in the house, use `stack aloud`: it speaks there."


class VoiceMessages:
    """Matrix voice messages synthesized on famstack's speech server.

    The model calls `command` when a person explicitly asks for a voice
    message in the chat. `has_aloud` tells whether the bot has `stack aloud`.

        voice_messages = VoiceMessages(bot, has_aloud=True)
        usage, help_, handler = voice_messages.command
        await handler("Hello Homer", turn)   # the result the model reads
    """

    def __init__(self, bot, *, has_aloud: bool):
        self.bot = bot
        self._help = HELP + (HELP_WITH_ALOUD if has_aloud else "")
        self._sent = SENT + (SENT_WITH_ALOUD if has_aloud else "")
        self.speech = SpeechServer.from_env()

    @property
    def command(self) -> tuple[str, str, Callable[[str, Turn], Awaitable[str]]]:
        """The `stack voice` entry for the agent's local commands: usage, help, handler."""
        return USAGE, self._help, self._send

    async def _send(self, text: str, turn: Turn) -> str:
        """Synthesize `text` and post it as a Matrix voice message in `turn`'s room."""
        spoken = speakable(text)
        if not spoken:
            return 'Error: nothing to say. Send `voice "<the words>"`.'
        try:
            event_id = await self._post(spoken, turn, written_in(spoken) or house_language())
        except Exception as e:  # reported to the model, which says it could not be spoken
            return f"Error: the speech server did not answer ({e})."
        return self._sent if event_id else "Error: the voice message was not sent."

    async def _post(self, text: str, turn: Turn, language: str) -> str | None:
        """Synthesize `text` in `language`, upload it to `turn`'s room, and record the event id.

        The label under the audio is in the language of the turn's answer."""
        audio = await self.speech.synthesize(text, language, self.bot._ensure_http())
        event_id = await self.bot.send_file(
            turn.room, data=audio, filename="voice-message.ogg", mimetype="audio/ogg",
            msgtype="m.audio", caption=LANGUAGES.text("voice_message", turn.language),
            thread_root_event_id=turn.thread,
            metadata=voice_message_fields(audio))
        record_sent(event_id)
        return event_id
