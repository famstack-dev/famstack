"""The Matrix `Channel` port: delivery, media fetching and event tracking.

`MatrixChannel` implements `familiar.Channel` over a `MicroBot`. It posts
answers with a speaker mark when spoken and quotes a voice message's
transcript above its reply. It fetches photos and thread roots only after
the agent decides to answer.

    channel = MatrixChannel(bot)
    with turn_sent_scope():
        sent = await channel.deliver(message, result)

This module exists because Matrix delivery, photo fallback notes and
per-turn sent-event tracking belong to the chat transport rather than the
bot's event handlers.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace

from loguru import logger
from nio import RoomSendResponse

from ..familiar import Message, ThreadRoot, TurnResult, as_data_url

__all__ = [
    "PHOTO_MISSING",
    "PHOTO_UNREADABLE",
    "PHOTO_UNSEEN",
    "SPOKEN",
    "MatrixChannel",
    "accepted",
    "record_sent",
    "turn_sent_scope",
]

# Marks an answer in the chat that was also spoken in the house.
SPOKEN = "🔊"
# What the model reads in place of a photo it cannot have, in its own words.
PHOTO_UNSEEN = "[A photo came with this message, and the model I run on cannot see images.]"
PHOTO_MISSING = "[A photo came with this message, but it could not be downloaded.]"
PHOTO_UNREADABLE = "[A photo came with this message, in a format I cannot open.]"

# Event ids sent in the active turn (answers, status notices, voice messages).
_SENT: ContextVar[list[str] | None] = ContextVar("agent_sent", default=None)


def quoted(heard: str, answer: str) -> str:
    """The answer to a voice message, after what was heard as a quote.

    The quote is what the agent acted on. A word Whisper got wrong is then
    visible next to what it caused.
    """
    quote = "\n".join(f"> {line}" for line in heard.splitlines() if line.strip())
    return f"{quote}\n\n{answer}" if quote and answer else answer


@contextmanager
def turn_sent_scope() -> Iterator[list[str]]:
    """Collect Matrix event ids sent during a single turn.

    Each message opens a scope of its own. A turn that goes on in the
    background runs in a task made inside that scope. The task keeps the
    list after the scope ends here, and no other turn writes to it.

        with turn_sent_scope() as sent:
            record_sent("$event-1")
            assert sent == ["$event-1"]
    """
    sent: list[str] = []
    token = _SENT.set(sent)
    try:
        yield sent
    finally:
        _SENT.reset(token)


def record_sent(event_id: str | None) -> None:
    """Append `event_id` to the active turn's sent list when one is open.

        with turn_sent_scope() as sent:
            record_sent("$answer")
    """
    if event_id and (sent := _SENT.get()) is not None:
        sent.append(event_id)


def accepted(answer) -> bool:
    """Whether the homeserver took a message. nio returns a refusal and does not raise it.

        accepted(await client.room_send(room, "m.room.message", content))
    """
    return isinstance(answer, RoomSendResponse)


class MatrixChannel:
    """The `Channel` port over Matrix: delivers results and resolves references.

    A spoken message's answer has its transcript quoted above it so a word
    whisper misheard stays visible next to the reply.

        channel = MatrixChannel(bot)
        sent = await channel.deliver(message, result)
    """

    def __init__(self, bot):
        self.bot = bot
        self._agents: dict[str, bool] = {}

    async def deliver(self, message: Message, result: TurnResult) -> list[str]:
        """Post `result` in the message's room or thread and return sent event ids.

        Raises when the homeserver refuses the message."""
        answer = _chat_text(result) or "…"
        if message.spoken:
            answer = quoted(message.heard or message.text, answer)
        await self._post(message, answer)
        return list(_SENT.get() or [])

    async def say(self, message: Message, line: str) -> None:
        """Post the runtime's `line` as a notice, with no quote and no speaker mark."""
        await self._post(message, line, msgtype="m.notice")

    async def failed(self, message: Message, error: Exception) -> None:
        """Post the framework's error notice, as it does for a handler that fails.

        The framework reads only `event_id` of what it reports on, and a
        `Message` has it. It logs a notice that did not go out and raises
        nothing. Therefore the events sent say whether the room got it.
        """
        with turn_sent_scope() as sent:
            await self.bot._send_error(message.room, message, error)
        if not sent:
            raise RuntimeError("the error notice did not reach the room")

    async def _post(self, message: Message, text: str, *, msgtype: str = "m.text") -> None:
        """Send `text` to the message's room or thread. Raises when the homeserver refuses it."""
        answer = await self.bot._send(message.room, text, thread_root_event_id=message.thread,
                                      msgtype=msgtype)
        if not accepted(answer):
            raise RuntimeError(f"the homeserver refused the message: {answer}")

    async def resolve(self, message: Message, *, new_thread: bool) -> Message:
        """Fetch the message's photo and, for a new thread, its thread root."""
        if message.photo:
            message = await self._with_photo(message)
        if new_thread:
            root = await self._thread_root(message.room, message.thread)
            message = replace(message, thread_root=root)
        return message

    async def sent_by_agent(self, room: str, event_id: str) -> bool:
        """Return whether `event_id` in `room` was sent by the bot's own account."""
        if event_id not in self._agents:
            try:
                resp = await self.bot.client.room_get_event(room, event_id)
                sender = getattr(getattr(resp, "event", None), "sender", None)
            except Exception as e:  # noqa: BLE001  (unknown reads as not the agent's)
                logger.debug("[agent] event {} not read: {}", event_id, e)
                return False
            self._agents[event_id] = sender == self.bot.user_id
        return self._agents[event_id]

    async def _with_photo(self, message: Message) -> Message:
        """Attach the photo as a data URL when the model sees images, else a note."""
        photos: tuple[str, ...] = ()
        if not await self.bot._vision.has_vision(model_override=self.bot.model.model):
            note = PHOTO_UNSEEN
        elif not (data := await self.bot._download_media(message.photo)):
            note = PHOTO_MISSING
        else:
            try:
                photos, note = (as_data_url(data),), ""
            except Exception as e:  # noqa: BLE001  (a format the library cannot open: HEIC)
                logger.warning("[agent] photo {} not read: {}", message.event_id, e)
                note = PHOTO_UNREADABLE
        return replace(message, text=" ".join(w for w in (message.text, note) if w),
                       photos=photos)

    async def _thread_root(self, room: str, root: str) -> ThreadRoot | None:
        """Read the root message a thread hangs off; return None when unreadable or empty."""
        try:
            event = getattr(await self.bot.client.room_get_event(room, root), "event", None)
        except Exception as e:  # noqa: BLE001  (the thread is answered without its root)
            logger.debug("[agent] thread root {} not read: {}", root, e)
            return None
        body = (getattr(event, "body", "") or "").strip()
        if not body:
            return None
        return ThreadRoot(sender=event.sender, text=body, by_agent=event.sender == self.bot.user_id)


# ── Formatting ────────────────────────────────────────────────────────────


def _chat_text(result: TurnResult) -> str:
    """Format the turn's answer for chat, prefixed with `SPOKEN` when spoken aloud."""
    text = result.text
    return f"{SPOKEN} {text}" if result.spoken and text else text
