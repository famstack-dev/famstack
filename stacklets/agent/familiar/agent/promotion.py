"""Moves a slow turn to the background and keeps the bot free for every other room.

A channel hands the agent one message at a time, across all rooms. While
it waits for one long answer, nobody else is answered. For that reason, a
turn that still runs after `PROMOTE_AFTER` seconds is promoted. The room
reads that the answer comes later. `Agent.answer` returns, and the same
turn goes on as a task. The model decides nothing, and its prompt does not
change.

    promotion = Promotion(conversations, plugins, channel, markers, language_of=turns.language_of)
    result = await promotion.promote_when_slow(message, answer)   # None: it answers later
    await promotion.queue(message, answer)                        # its room is busy: after that turn

What happens to a promoted turn:

| | Foreground turn | Background turn |
|---|---|---|
| its room | a second message waits for it | a second message gets a fixed line and waits as a task |
| each model call | at once | when no foreground turn runs (`Conversations.wait_for_foreground`) |
| its time limit | `Settings.turn_seconds` | `BACKGROUND_SECONDS`, because it waits for others |
| a failure | raised to the channel's handler | `Channel.failed`, because no handler waits for it |

A message that waited is a background turn from its start. It gets no
second line when it is slow too. A message in a thread of a busy room does
not wait, because a thread is a conversation of its own.

The fixed lines go to the room only. They are not in the conversation,
because the model would copy them.

A restart ends the background turns, and the channel does not hand their
messages over again. While a room waits for such an answer, a marker file
says so (`Markers`). It also stays when the chat took neither the answer
nor the notice that the turn failed. The next start finds it and tells the
room:

    await promotion.tell_cut_answers()     # "... Please ask me again."
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from ..kernel import LANGUAGES, Message
from ..sessions import file_name

if TYPE_CHECKING:
    from ..kernel import Channel, Plugins, Turn, TurnResult
    from ..sessions import Conversations

__all__ = ["BACKGROUND_SECONDS", "PROMOTE_AFTER", "Job", "Markers", "Promotion"]

_log = logging.getLogger("agent.promotion")

# Seconds after which a turn that still runs moves to the background.
PROMOTE_AFTER = 15.0
# The time limit of a background turn, from the turn's start.
BACKGROUND_SECONDS = 15 * 60.0


class Job:
    """One message being answered, in the foreground or in the background.

    The Agent tells it when the turn began and when the answer is ready.

        job.began(turn)
        result = await answerers.answer(turn, conversation)
        await job.ready()      # the line that announces a late answer is in the room
        await channel.deliver(message, result)
    """

    def __init__(self, message: Message, slow_down: Callable[[Turn], None]):
        self.message = message
        self.turn: Turn | None = None
        self.background = False
        self.answered = False
        # Whether the room has its answer, or read that there is none.
        self.told = False
        self._slow_down = slow_down
        # Held while a fixed line is on its way to the room.
        self.line = asyncio.Lock()

    def began(self, turn: Turn) -> None:
        """The turn starts. In the background it starts at the background's pace."""
        self.turn = turn
        if self.background:
            self._slow_down(turn)

    def to_background(self) -> None:
        """From here on no handler waits for the turn."""
        self.background = True
        if self.turn:
            self._slow_down(self.turn)

    async def ready(self) -> None:
        """The answer is there. It waits for a fixed line that is on its way,
        and after it the turn is not promoted any more."""
        async with self.line:
            self.answered = True


class Markers:
    """The conversations that wait for a background answer, one file each in `folder`.

    A marker keeps what the restart line needs: the room, the thread and
    the language. It holds nothing of what was asked.

        markers = Markers(records / "background")
        markers.write(message, "de")        # before the room reads that the answer comes later
        markers.leftovers()                 # after a restart: [(Message(room=...), "de")]
        markers.remove(message)             # the room has its answer
    """

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def write(self, message: Message, language: str) -> None:
        """Mark the message's conversation. A marker that is there is replaced."""
        self.folder.mkdir(parents=True, exist_ok=True)
        self._path(message).write_text(json.dumps(
            {"room": message.room, "thread": message.thread, "language": language}))

    def remove(self, message: Message) -> None:
        """Take the mark off the message's conversation, if it has one."""
        self._path(message).unlink(missing_ok=True)

    def leftovers(self) -> list[tuple[Message, str]]:
        """Each marked conversation as a message without words, and its language.

        A file that cannot be read is logged and skipped, because a stop can
        cut a write short.
        """
        found = []
        for path in sorted(self.folder.glob("*.json")):
            try:
                kept = json.loads(path.read_text())
                found.append((Message(room=kept["room"], sender="", text="", audience=(),
                                      thread=kept["thread"]), kept["language"]))
            except (OSError, ValueError, KeyError) as e:
                _log.warning("the marker %s was not read: %r", path.name, e)
        return found

    def _path(self, message: Message) -> Path:
        return self.folder / f"{file_name(message.conversation)}.json"


# Answers a job's message, from the hold on its conversation to the record.
Answer = Callable[[Job], Awaitable["TurnResult"]]


class Promotion:
    """Runs each answer as a task, and lets go of the ones that are slow.

    `language_of` gives the language a message is answered in, for the
    fixed lines. `after` and `seconds` are the two clocks.

        promotion = Promotion(conversations, plugins, channel, markers,
                              language_of=turns.language_of)
        await promotion.tell_cut_answers()                   # at the start, before any message
        await promotion.promote_when_slow(message, answer)   # TurnResult, or None when promoted
        await promotion.stop()                               # the bot ends: so do its tasks
    """

    def __init__(self, conversations: Conversations, plugins: Plugins, channel: Channel,
                 markers: Markers, *, language_of: Callable[[str], str], after: float = PROMOTE_AFTER,
                 seconds: float = BACKGROUND_SECONDS):
        self.conversations, self.plugins, self.channel = conversations, plugins, channel
        self.markers, self.language_of = markers, language_of
        self.after, self.seconds = after, seconds
        # The conversations with an answer that never reached the room. Their
        # markers stay for the next start, whatever is answered there later.
        self._owed: set[str] = set()
        # The event loop holds tasks only weakly.
        self._tasks: set[asyncio.Task] = set()

    async def promote_when_slow(self, message: Message, answer: Answer) -> TurnResult | None:
        """The result of `answer`, or None when it is slow and goes on in the background.

        A turn that ends in time behaves as if it was awaited here: its
        failure is raised, and cancelling this call cancels it.
        """
        job = Job(message, self._slow_down)
        task = self._start(job, answer)
        try:
            done, _ = await asyncio.wait({task}, timeout=self.after)
        except asyncio.CancelledError:
            task.cancel()
            raise
        if done or not await self._promote(job):
            return await task
        return None

    async def queue(self, message: Message, answer: Answer) -> None:
        """Answer `message` after the background turn of its conversation.

        The room reads at once that the bot is still at the question
        before. The conversation's hold keeps the order.
        """
        job = Job(message, self._slow_down)
        async with job.line:
            self._to_background(job)
            self._start(job, answer)
            await self._say(message, self._line("still_busy", message))

    async def stop(self) -> None:
        """Cancel the turns that run, and wait until they ended.

        Their markers stay, because their rooms still wait for an answer.
        """
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def tell_cut_answers(self) -> None:
        """Tell each room whose answer the last stop cut to ask again, once.

        It runs before the first message, because a new background turn
        writes a marker of its own. A marker stays when its line cannot be
        sent, and the next start tries again.
        """
        for message, language in self.markers.leftovers():
            if await self._say(message, LANGUAGES.text("restarted", language)):
                self.markers.remove(message)
            else:
                self._owed.add(message.conversation)

    # ── Into the background ───────────────────────────────────────────────

    async def _promote(self, job: Job) -> bool:
        """Move the job to the background and tell its room. False when its answer is ready."""
        async with job.line:
            if job.answered:
                return False
            self._to_background(job)
            _log.info("the turn in %s goes on in the background", job.message.conversation)
            line = self._line("background", job.message)
            shown = job.turn and await self.plugins.moved_to_background(line, job.turn)
            if not shown:
                await self._say(job.message, line)
        return True

    def _to_background(self, job: Job) -> None:
        self.conversations.promote(job.message.conversation)
        job.to_background()
        try:
            self.markers.write(job.message, self.language_of(job.message.text))
        except OSError as e:  # the answer still comes, unless a restart cuts it
            _log.warning("no marker for %s: %s", job.message.conversation, e)

    def _slow_down(self, turn: Turn) -> None:
        turn.pace.slow_down(turn.started + self.seconds, self.conversations.wait_for_foreground)

    # ── The task ──────────────────────────────────────────────────────────

    def _start(self, job: Job, answer: Answer) -> asyncio.Task:
        task = asyncio.create_task(self._run(job, answer))
        self._tasks.add(task)
        task.add_done_callback(lambda ended: self._ended(job, ended))
        return task

    async def _run(self, job: Job, answer: Answer) -> TurnResult | None:
        """Answer the job. The room hears of a failure from here once no handler waits."""
        began = time.monotonic()
        try:
            result = await answer(job)
            job.told = True
            return result
        except Exception as e:
            await job.ready()
            if not job.background:
                raise
            _log.warning("the background turn in %s failed after %.0f s: %r",
                         job.message.conversation, time.monotonic() - began, e)
            job.told = await self._report(job.message, e)
            return None

    def _ended(self, job: Job, task: asyncio.Task) -> None:
        """Forget the task. Its conversation's hold is released by now, so a
        handler that takes the next message there does not wait for it.

        The marker goes with the conversation's last background turn. It
        stays when one of them, cancelled or not delivered, told the room
        nothing."""
        self._tasks.discard(task)
        if not job.background:
            return
        key = job.message.conversation
        self.conversations.demote(key)
        if not job.told:
            self._owed.add(key)
        if key not in self.conversations.promoted and key not in self._owed:
            self.markers.remove(job.message)

    # ── What the room reads ───────────────────────────────────────────────

    def _line(self, name: str, message: Message) -> str:
        return LANGUAGES.text(name, self.language_of(message.text))

    async def _say(self, message: Message, line: str) -> bool:
        """Post a fixed line. False when the channel could not, which is only logged."""
        try:
            await self.channel.say(message, line)
        except Exception as e:  # noqa: BLE001  (a line never fails a turn or the start)
            _log.warning("the line for %s was not sent: %s", message.conversation, e)
            return False
        return True

    async def _report(self, message: Message, error: Exception) -> bool:
        """Tell the room that the turn failed. False when the channel could not."""
        try:
            await self.channel.failed(message, error)
        except Exception as e:  # noqa: BLE001  (the next start tells the room)
            _log.error("the failure in %s was not told: %s", message.conversation, e)
            return False
        return True
