"""Matrix events for the agent: a message, a photo, a reaction or a redaction.

`MatrixEvents` registers the agent's Matrix callbacks and translates each
event for the engine:

| Event | What the engine gets |
|---|---|
| a text message, also a voice message's transcript | a `familiar.Message` with what was said, without the bot's name |
| a photo | a `Message` with the photo's Matrix URL, fetched only if answered |
| an edit, a reply, a reaction, a redaction | a `Feedback` record (`bot.read_feedback`) |

    events = MatrixEvents(bot)
    events.register()     # in `AgentBot.register_callbacks`

A voice message reaches the agent as its transcript. What was heard is
quoted above the answer (`bot.matrix_channel`). A message in a voice room
counts as one only when it comes from an account on the stack's own
homeserver.
"""

from __future__ import annotations

from nio import ReactionEvent, RedactionEvent, RoomMessageImage, RoomMessageText
from stack.bot.voice import TRANSCRIPT_KEY
from stack.name_trigger import strip_address

from ..familiar import Message
from .matrix_channel import turn_sent_scope
from .read_feedback import read as read_feedback

__all__ = ["MatrixEvents", "slugs"]


class MatrixEvents:
    """The agent's Matrix callbacks: each event to the bot's `familiar.Agent`.

    It works through the bot's MicroBot interface: who is a bot, the
    room's context, the thread root, the config commands.

        events = MatrixEvents(bot)
        events.register()
    """

    def __init__(self, bot):
        self.bot = bot

    def register(self) -> None:
        """Have the bot call this object for text, photos, reactions and redactions."""
        self.bot.add_event_callback(self._on_message, RoomMessageText)
        self.bot.add_event_callback(self._on_image, RoomMessageImage)
        self.bot.add_event_callback(self._on_feedback, (ReactionEvent, RedactionEvent))

    async def _on_feedback(self, room, event) -> None:
        """Record a reaction or redaction next to the turn it judges."""
        if not self.bot.is_bot_user(event.sender):
            self.bot.agent.feedback(room.room_id, read_feedback(event.source))

    async def _on_message(self, room, event: RoomMessageText) -> None:
        """Record feedback in the message, then hand what was said to the agent.

        An edit is feedback only. A config command is the bot's own.
        """
        if self.bot.is_bot_user(event.sender):
            return
        said = read_feedback(getattr(event, "source", None) or {})
        if said:
            self.bot.agent.feedback(room.room_id, said)
        if said and said.kind == "edit":
            return
        if await self.bot._maybe_handle_config_command(room, event):
            return
        message = await self._message(room, event, self._what_was_said(event))
        if message.text:
            await self._to_agent(message, heard=event.body if message.spoken else None)

    async def _on_image(self, room, event: RoomMessageImage) -> None:
        """Pass a photo event to the agent with its Matrix URL; fetched only if answered."""
        if self.bot.is_bot_user(event.sender):
            return
        text = self._what_was_said(event) if _caption(event) else ""
        await self._to_agent(await self._message(room, event, text, photo=event.url))

    async def _to_agent(self, message: Message, *, heard: str | None = None) -> None:
        """Deliver `message` to the agent while tracking sent Matrix event ids."""
        with turn_sent_scope():
            if heard is not None:
                self.bot.channel.heard[message.event_id] = heard
            try:
                await self.bot.agent.answer(message)
            finally:
                self.bot.channel.heard.pop(message.event_id, None)

    async def _message(self, room, event, text: str, *, photo: str = "") -> Message:
        """Convert a Matrix event and room context into a `familiar.Message`."""
        content = event.source.get("content", {}) if hasattr(event, "source") else {}
        relates = content.get("m.relates_to") or {}
        thread = self.bot.get_thread_root(event)
        context = await self.bot._message_context(room)
        people = [m for m in context.members if not self.bot.is_bot_user(m)]
        return Message(
            room=room.room_id, sender=event.sender, text=text, audience=slugs(people),
            named=self.bot._is_bot_mentioned(event), thread=thread,
            reply_to=None if thread else (relates.get("m.in_reply_to") or {}).get("event_id"),
            room_name=room.display_name or "", spoken=TRANSCRIPT_KEY in content, photo=photo,
            event_id=event.event_id, at=event.server_timestamp / 1000,
            voice_room=context.config.get("voice") == "on" and self._of_the_family(event.sender))

    def _of_the_family(self, user_id: str) -> bool:
        """Return whether `user_id` is an account on the stack's own homeserver."""
        return user_id.partition(":")[2] == self.bot.user_id.partition(":")[2]

    def _what_was_said(self, event) -> str:
        """The message's words without the bot's mention and its name in front."""
        content = event.source.get("content", {}) if hasattr(event, "source") else {}
        body = self.bot.strip_mention(event.body or "", self.bot.user_id,
                                      formatted_body=content.get("formatted_body"),
                                      display_name=self.bot.display_name)
        return strip_address(body, self.bot.display_name or "").strip()


# ── Reading an event ──────────────────────────────────────────────────────


def slugs(user_ids: list[str]) -> tuple[str, ...]:
    """Convert Matrix user ids into sorted person slugs (`@marge:simpson` -> `marge`)."""
    return tuple(sorted(u.split(":")[0].lstrip("@") for u in user_ids))


def _caption(event) -> str:
    """Return a photo's caption, or empty when `body` is only the filename."""
    content = event.source.get("content", {}) if hasattr(event, "source") else {}
    body, filename = (event.body or "").strip(), content.get("filename")
    return body if filename and body != filename else ""
