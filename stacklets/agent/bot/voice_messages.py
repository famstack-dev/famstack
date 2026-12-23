"""Matrix voice messages: the `voice` command the model may call.

`VoiceMessages` answers the `voice "<text>"` local command (`VOICE_COMMAND`).
It makes the text speakable. famstack's speech server synthesizes it
(`bot.speech_server`). Then it uploads the audio as a Matrix voice message
in the turn's room and thread.

    voice_messages = VoiceMessages(bot)
    await voice_messages.command("Hello Homer", turn)   # "Sent as a voice message."

The model calls it only when someone asks for a voice message, because an
answer in the chat is text. A failure is reported to the model as an
`Error:` line. Then the model can tell the person that nothing was sent.
"""

from __future__ import annotations

from stack.ai.language import written_in
from stack.ai.speakable import speakable

from ..familiar import Turn

from .matrix_channel import record_sent
from .speech_server import SpeechServer, house_language
from .voice_message import voice_message_fields

__all__ = ["VOICE_COMMAND", "VoiceMessages"]

# The `voice` command the model may call: (usage, help).
VOICE_COMMAND = ('voice "<text>"', ("Send the text as a voice message in this chat, only when "
                                    "someone asks for one, typed or spoken: an answer is text"))


class VoiceMessages:
    """Matrix voice messages synthesized on famstack's speech server.

    The model calls `command` when a person explicitly asks for a voice
    message in the chat.

        voice_messages = VoiceMessages(bot)
        await voice_messages.command("Hello Homer", turn)   # "Sent as a voice message."
    """

    def __init__(self, bot):
        self.bot = bot
        self.speech = SpeechServer.from_env()

    async def command(self, text: str, turn: Turn) -> str:
        """Synthesize `text` and post it as a Matrix voice message in `turn`'s room."""
        spoken = speakable(text)
        if not spoken:
            return 'Error: nothing to say. Send `voice "<the words>"`.'
        try:
            event_id = await self._post(spoken, turn.room, turn.thread,
                                        written_in(spoken) or house_language())
        except Exception as e:  # reported to the model, which says it could not be spoken
            return f"Error: the speech server did not answer ({e})."
        return "Sent as a voice message." if event_id else "Error: the voice message was not sent."

    async def _post(self, text: str, room: str, thread: str | None, language: str) -> str | None:
        """Synthesize `text` in `language`, upload it to Matrix, and record the event id."""
        audio = await self.speech.synthesize(text, language, self.bot._ensure_http())
        event_id = await self.bot.send_file(
            room, data=audio, filename="voice-message.ogg", mimetype="audio/ogg",
            msgtype="m.audio", caption="Voice message", thread_root_event_id=thread,
            metadata=voice_message_fields(audio))
        record_sent(event_id)
        return event_id
