"""MicroBot — shared base class for all famstack Matrix bots.

A MicroBot handles everything a Matrix bot needs to exist: login, session
persistence across container restarts, E2E encryption, the sync loop, and
auto-accepting room invitations. Subclasses only implement the interesting
part — what to do when a message arrives.

The contract is simple:
  1. Subclass MicroBot
  2. Set `name = "mybot"` (used for session files and logging)
  3. Implement `register_callbacks(client)` to wire event handlers

The base class then handles:
  - Login with password, or restore a saved session (survives restarts)
  - E2E encryption: a bot reads the encrypted rooms it was invited to
    (Element X encrypts DMs); its key store survives restarts
  - Auto-trust all device keys (the invite is the opt-in, ADR-004)
  - Initial sync that skips old messages (bots don't replay history)
  - Auto-accept room invitations
  - The sync loop with error recovery
  - Reliable, burst-safe delivery by draining the room timeline

The Matrix plumbing under the first three (the login kept across
restarts, the device's key store and key upkeep, cross-signing) is not
bot-specific and lives in `stack.matrix`; this module is what makes a
bot a bot on top of it.

Delivery model — Synapse is the queue: the room timeline is a durable,
ordered log; we treat it as the work queue rather than maintaining a
separate one. The live `sync()` is only a doorbell — it keeps the bot
present and tells us the room advanced. The actual work is read by
`_drain()`, which pages the timeline forward from a durable per-room
cursor via `room_messages` and dispatches each event to its handler in
order. Reading the timeline directly (instead of relying on the live
sync payload) means a burst can never be lost to a "limited" (gappy)
sync — every event since the cursor is still on the timeline.

The cursor (a per-room server_timestamp on disk) advances only *after*
a handler returns, so a crash mid-processing replays the event rather
than skipping it: at-least-once delivery. Handlers must therefore be
idempotent — keyed on a stable id, every write an upsert — so a replay
is a no-op. The timestamp cursor has a rare same-millisecond edge,
accepted for now.

The bot also sets the public `m.read` receipt to each processed event,
so the room shows its "Seen by" progress in Element. That is purely
cosmetic — the local cursor is the source of truth, so a failed receipt
never affects what gets processed. (Using the Matrix `m.fully_read`
marker *as* the cursor was tried and dropped: the account-data callback
that reads it back didn't fire reliably, so the local cursor stays.)
"""

import asyncio
import inspect
import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp
from loguru import logger
from nio import (
    AsyncClient,
    InviteMemberEvent,
    JoinResponse,
    MegolmEvent,
    MessageDirection,
    RoomMessage,
    RoomMessagesResponse,
    SyncResponse,
)
from nio.api import RelationshipType

from . import voice
from .due_rooms import GIVE_UP_AFTER_SECONDS, DueRooms, active_rooms
from .room_context import RoomContext, context_for
from stack.ai.client import LLM, LLMError, LLMUnavailableError, Transcriber
from stack.matrix.device import Device
from stack.matrix.html import matrix_html
from stack.matrix.media import Media, UploadRefused
from stack.users import TECH_ADMIN_USERNAME
from stack.name_trigger import addressed_by_name, addressed_by_voice, strip_address

# How long one sync waits for activity before it returns empty, and how
# long the loop waits after a failed sync. `stop()` ends the wait early.
SYNC_WAIT_MS = 30000
SYNC_RETRY_SECONDS = 5

# The framework's "I picked this up and I'm working on it" signal. A
# bot reacts with 👀 on the source message the moment it starts a
# capture — the same liveness role the typing indicator plays, but
# attached to the specific message instead of a separate timeline event.
EYES = "\U0001F440"

# Terminal outcome glyphs added alongside the 👀 when work finishes: ✅
# on success, ❌ on failure. They give an at-a-glance result in the main
# timeline, since the detailed filing reply now lives in a thread.
CHECK = "\U00002705"
CROSS = "\U0000274C"


# ── The framework's words ──────────────────────────────────────────────────

# What every bot says on its own, by the stack's language (`LANGUAGE`, from
# `[core] language`); English for any other language. A bot's own texts
# live in its own module; these are the ones the base class posts: the
# notice for a message it could not decrypt, a failed handler, and the
# `!config` view.
_WORDS = {
    "en": {
        "undecryptable": (
            "I couldn't read that message: it reached me encrypted, without "
            "the key to open it. Your app usually sends me the key a moment "
            "later, so try sending it again. If it keeps happening, remove me "
            "from the room and invite me again."),
        "timeout": "Sorry, that took longer than I'm willing to wait. Try again?",
        "failed": "Sorry, something went wrong handling that message.",
        "config_title": "⚙️ **Room config**",
        "config_set": "✅ **{key}** is now **{value}**: {meaning}.",
        "config_not_saved": ("⚠️ Couldn't save that setting (homeserver error). "
                             "The room config is unchanged."),
        "config_how": "Set one with `!config <option> <value>`",
        "config_example": ", for example `!config {example}`.",
        "process_auto": "file everything as it arrives",
        "process_react": "act only when you react 🔖 to a message",
    },
    "de": {
        "undecryptable": (
            "Diese Nachricht kam verschlüsselt bei mir an, aber ohne den Schlüssel "
            "dazu. Deine App schickt ihn meist kurz danach, also schick die "
            "Nachricht noch einmal. Passiert das öfter, entferne mich aus dem Raum "
            "und lade mich neu ein."),
        "timeout": "Das hat leider zu lange gedauert. Versuch es noch einmal.",
        "failed": "Bei dieser Nachricht ist leider etwas schiefgegangen.",
        "config_title": "⚙️ **Raum-Einstellungen**",
        "config_set": "✅ **{key}** ist jetzt **{value}**: {meaning}.",
        "config_not_saved": ("⚠️ Die Einstellung ließ sich nicht speichern "
                             "(Fehler am Chat-Server). Es bleibt alles, wie es war."),
        "config_how": "Ändern mit `!config <Option> <Wert>`",
        "config_example": ", zum Beispiel `!config {example}`.",
        "process_auto": "alles ablegen, sobald es ankommt",
        "process_react": "nur ablegen, was du mit 🔖 markierst",
    },
}


def in_language(text: str | Mapping[str, str], language: str) -> str:
    """`text` in `language`: a plain string as it is, a table by language
    (`{"en": ..., "de": ...}`) its entry for `language`, else its English.

        in_language({"en": "on", "de": "an"}, "de")   # "an"
        in_language("on", "de")                       # "on"
    """
    if isinstance(text, str):
        return text
    return text.get(language, text["en"])

def _is_duplicate_annotation(resp) -> bool:
    """True when the homeserver refused a reaction because the bot already
    set that same reaction on the message (M_DUPLICATE_ANNOTATION)."""
    return getattr(resp, "status_code", None) == "M_DUPLICATE_ANNOTATION"


class MicroBot:
    """Base class for lightweight Matrix bots.

    Subclasses must set `name` and implement `register_callbacks()`.
    All bot-specific config from bot.toml [settings] arrives as kwargs
    and is stored in `self.config` for the subclass to read.
    """

    name: str = "bot"

    # Per-event handler timeout. Long enough for the slowest realistic
    # operation (LLM classify with vision attachments, Paperless upload,
    # git mirror push), short enough that a stuck handler doesn't keep
    # the typing indicator pinned forever or block subsequent events.
    # Subclasses can raise this by setting a class attribute on themselves.
    HANDLER_TIMEOUT_SECONDS: int = 180

    def __init__(self, homeserver: str, user_id: str, password: str, session_dir: str, **config):
        self.homeserver = homeserver
        self.user_id = user_id
        self.password = password
        self.config = config
        # The stack's language (`[core] language`, rendered as LANGUAGE in
        # the bot runner): the language of everything the bot says.
        self.language = os.environ.get("LANGUAGE", "en")
        # The display name from bot.toml, applied to the Matrix profile on
        # launch (the runner sets it post-construction). bot.toml is
        # authoritative; account setup only runs for new bots, so this is how a
        # rename reaches an already-provisioned account.
        self.display_name: str | None = config.get("display_name")
        self._session_dir = Path(session_dir)
        self._cursor_file = self._session_dir / f"{self.name}-cursor"
        self._cursors = self._load_cursors()
        # (event_type_or_tuple, wrapped_handler) pairs. The drain dispatches
        # to these; we do not register them with nio, because the live sync
        # is only a doorbell — delivery happens in `_drain`.
        self._handlers: list[tuple] = []
        # Debt: the 👀 ids live in memory only. A restart between the 👀
        # and the result loses the id, so that 👀 stays for good, and a
        # message that never gets a result keeps its entry until then.
        # Trigger: anything else starts to depend on "👀 means working",
        # or a restart-during-work complaint. The fix is to look up the
        # bot's own reaction on the message when the result is set.
        # (room, message) -> event id of the bot's own 👀 on it, so the
        # result reaction can redact it (`_react`).
        self._eyes_reactions: dict[tuple[str, str], str] = {}
        # The rooms whose history the next drain must read. Built on first
        # use from the rooms joined then, because rule 1 (every joined room
        # is due at start) needs the rooms the first sync reported.
        self._due_rooms: DueRooms | None = None
        # Monotonic seconds, for how long a room's reads have failed.
        # Replaceable, so tests move time instead of sleeping.
        self._clock = time.monotonic
        # Up- and download, and the keys of the encrypted attachments seen.
        self._media = Media(homeserver, self.name)
        # Rooms we have auto-accepted but whose state hasn't yet arrived
        # via sync. The SyncResponse callback drains this set and fires
        # `on_room_joined` once nio has populated the room.
        self._pending_room_joins: set[str] = set()
        # Built at construction rather than on first use, because an
        # absent whisper is an ordinary configuration, not a fault.
        # Without it audio is simply never decoded and reaches no handler.
        try:
            self._transcriber = Transcriber.from_env(namespace=self.name)
        except LLMUnavailableError as e:
            logger.info(
                "[{}] no transcription: {} — voice messages will be left "
                "as audio", self.name, e,
            )
            self._transcriber = None
        # Optional. Without it the raw transcript is used unchanged.
        try:
            self._transcript_cleanup = LLM.from_env(namespace=self.name)
        except LLMUnavailableError:
            self._transcript_cleanup = None
        self._client: AsyncClient | None = None
        # Lazily-created shared aiohttp session for non-nio HTTP (media
        # download, and subclasses' own API calls). Owned by the
        # framework so its lifecycle is tied to start()/teardown.
        self._http: aiohttp.ClientSession | None = None
        self._running = False
        # The sync wait in progress, so `stop()` can end it: a long-poll
        # outlasts the container runtime's stop timeout.
        self._waiting: asyncio.Future | None = None

    @property
    def client(self) -> AsyncClient:
        """The nio client, from `start()` onwards.

        `_client` does not exist until `start()` builds it, which makes
        every use after that point read as "might be None" even though
        the bot cannot be running without one. Going through here says
        that out loud: connected is the precondition, and a caller that
        got it wrong hears so, instead of an `AttributeError: 'NoneType'
        object has no attribute 'room_send'` from somewhere downstream.

        Teardown and the paths that degrade gracefully when there is no
        connection still read `_client` directly and check it.
        """
        if self._client is None:
            raise RuntimeError(f"[{self.name}] not connected to Matrix yet")
        return self._client

    async def start(self) -> None:
        """Start the bot: login -> initial sync -> register callbacks -> sync loop."""
        # ── Login or restore session, E2E keys ───────────────────────
        # The device keeps its login and key store across restarts and
        # does the key upkeep around each sync (`stack.matrix.device`).
        device = Device(self.homeserver, self.user_id, self.password,
                        self._session_dir, self.name)
        self._client = device.client
        self._running = True

        if not await device.connect(self._ensure_http()):
            await self._aclose()
            return

        # ── Auto-accept invitations ──────────────────────────────────
        # Two-stage hand-off so subclass `on_room_joined` sees a fully
        # populated room: invite-accept queues the room id, and the
        # sync loop fires `on_room_joined` on the first sync that
        # contains that room's state. The hand-off is driven from the
        # sync loop directly — NOT via `add_response_callback` — since
        # nio only dispatches response callbacks inside
        # `sync_forever()`, which this runner does not use.

        async def on_invite(room, event):
            if isinstance(event, InviteMemberEvent) and event.state_key == self.user_id:
                logger.info("[{}] Invited to {} by {}", self.name, room.room_id, event.sender)
                resp = await self.client.join(room.room_id)
                logger.info("[{}] Join result: {}", self.name, resp)
                if isinstance(resp, JoinResponse):
                    self._pending_room_joins.add(room.room_id)
                    self._anchor_cursor_on_join(room.room_id)

        self.client.add_event_callback(on_invite, InviteMemberEvent)

        # ── Initial sync ─────────────────────────────────────────────
        await self._initial_sync(device)
        if not self._running:          # stopped before a sync succeeded
            await self._aclose()
            return

        rooms = self._client.rooms
        logger.info("[{}] In {} room(s): {}", self.name, len(rooms), list(rooms.keys()))

        await self._sync_display_name()

        # ── Undecryptable message handler ────────────────────────────
        # A bot reads the encrypted rooms it was invited to: the invite is
        # the opt-in. A message nio could not decrypt came without
        # its room key, which the sender's app usually shares a moment
        # later. Say so once per room (per process) instead of answering
        # nothing.
        decrypt_notified: set[str] = set()

        async def on_encrypted(room, event):
            if isinstance(event, MegolmEvent) and event.sender != self.user_id:
                logger.warning(
                    "[{}] Could not decrypt event in {} from {} (session {})",
                    self.name, room.room_id, event.sender,
                    getattr(event, "session_id", "?"),
                )
                if room.room_id in decrypt_notified:
                    return
                decrypt_notified.add(room.room_id)
                await self.client.room_send(
                    room_id=room.room_id,
                    message_type="m.room.message",
                    content={
                        "msgtype": "m.notice",
                        "body": self._said("undecryptable"),
                    },
                )

        self._client.add_event_callback(on_encrypted, MegolmEvent)

        # ── First-sync hook ────────────────────────────────────────
        welcome_marker = self._session_dir / f"{self.name}.welcomed"
        if not welcome_marker.exists():
            try:
                await self.on_first_sync()
                welcome_marker.touch()
            except Exception as e:
                logger.debug("[{}] on_first_sync: {}", self.name, e)

        # ── Subclass callbacks ───────────────────────────────────────
        self.register_callbacks(self._client)

        # ── Sync + drain loop ─────────────────────────────────────────
        # `sync()` is the doorbell (long-poll: returns on activity or after
        # the timeout); `_drain()` does the work, reading the timeline from
        # the durable cursor so nothing is lost to a limited sync.
        logger.info("[{}] Running", self.name)
        await self._sync_until_stopped(device)
        await self._aclose()
        logger.info("[{}] Stopped", self.name)

    async def _sync_until_stopped(self, device) -> None:
        """Wait for activity and work through it, until `stop()`.

        `stop()` ends a wait at once; work already under way (a drain)
        finishes first, so a message is never half handled.
        """
        while self._running:
            try:
                await self._sync_and_drain(device)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("[{}] Sync error: {}", self.name, e)
                if self._running:
                    await asyncio.sleep(SYNC_RETRY_SECONDS)

    async def _initial_sync(self, device) -> None:
        """The first sync, with full state, repeated until it succeeds or `stop()`.

        nio fills `client.rooms` only from a sync that succeeded (an error
        answer comes back as `SyncError`), and the first drain reads every
        room in it once, which is what finds a message whose handler the
        last stop cut off.
        """
        while self._running:
            logger.info("[{}] Initial sync...", self.name)
            try:
                resp = await device.sync(timeout=10000, full_state=True)
            except Exception as e:
                resp = e
            if isinstance(resp, SyncResponse):
                return
            logger.warning("[{}] Initial sync failed: {}, trying again in {}s",
                           self.name, resp, SYNC_RETRY_SECONDS)
            await asyncio.sleep(SYNC_RETRY_SECONDS)

    async def _sync_and_drain(self, device) -> None:
        """One turn of the sync loop: wait for activity, then read the rooms it touched.

        `sync()` is the doorbell (long-poll: returns on activity or after
        the timeout) and says which rooms moved; `_drain()` does the work,
        reading those rooms' timelines from the durable cursor so nothing
        is lost to a limited sync. `stop()` cancels the wait, and the
        `CancelledError` ends the loop.
        """
        waiting = asyncio.ensure_future(device.sync(timeout=SYNC_WAIT_MS))
        self._waiting = waiting        # what `stop()` cancels
        try:
            resp = await waiting
        except Exception:
            # nio stores the new sync token before it runs the event
            # callbacks, and `Device.sync` does the key upkeep after it, so
            # a sync that raised may have consumed activity the bot never
            # saw. The next sync will not report it again.
            self._due.after_sync_error(self.client.rooms)
            self._due.sync_failed()
            raise
        finally:
            self._waiting = None
        if not isinstance(resp, SyncResponse):
            # nio returns an error answer (a 5xx, or any other) as a
            # `SyncError` instead of raising. It keeps the old token, so the
            # next sync reports the same activity. Waiting, as after a sync
            # that raised, keeps the loop from asking a failing server
            # several times a second, and reading no history keeps those
            # passes from counting as failed reads.
            logger.warning("[{}] Sync failed: {}, trying again in {}s",
                           self.name, resp, SYNC_RETRY_SECONDS)
            self._due.sync_failed()
            if self._running:
                await asyncio.sleep(SYNC_RETRY_SECONDS)
            return
        self._due.after_sync(active_rooms(resp))
        # Bare `sync()` does NOT dispatch nio response callbacks (only
        # `sync_forever()` does), so the pending-joins hand-off must be
        # driven from here explicitly.
        await self._on_sync_for_pending_joins(resp)
        await self._drain()

    async def _aclose(self) -> None:
        """Close framework-owned network resources. Idempotent — safe on
        both the login-failure path and normal shutdown, and when a
        subclass never opened the http session."""
        if self._client is not None:
            await self._client.close()
        if self._http is not None:
            await self._http.close()

    def register_callbacks(self, client: AsyncClient) -> None:
        """Override in subclass to register event callbacks.

        Use self.add_event_callback() instead of client.add_event_callback()
        so the framework filters out already-processed messages.
        """
        raise NotImplementedError

    def add_event_callback(self, callback, event_type):
        """Register an event callback with the standard framework wrap.

        The wrap does two things every bot wants:

          1. **Typing indicator** — a typing-off is guaranteed in
             `finally`. It does NOT auto-set typing-on; handlers control
             when the indicator appears, because the right moment depends
             on whether they post an intermediate confirmation first
             (which clears the indicator on Element's side).
          2. **Timeout + error response** — runs the callback under
             ``HANDLER_TIMEOUT_SECONDS`` and, on timeout *or* any
             unhandled exception, posts a user-facing notice into the
             room via ``_send_error``. A silently-failing bot is worse
             than a bot that says "sorry, try again."

        The handler is not registered with nio; it is stored and invoked
        by `_drain` in timeline order. Dedup and cursor advancement live
        there — the drain only dispatches events past the cursor and
        advances it *after* the handler returns (at-least-once), so
        handlers must be idempotent. Subclasses customize the error
        wording by overriding ``_format_handler_error``.
        """
        async def wrapper(room, event):
            if event.sender == self.user_id:
                return
            try:
                await asyncio.wait_for(
                    callback(room, event),
                    timeout=self.HANDLER_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError as e:
                logger.error(
                    "[{}] handler timed out after {}s in {}",
                    self.name, self.HANDLER_TIMEOUT_SECONDS, room.room_id,
                )
                await self._send_error(room.room_id, event, e)
            except Exception as e:
                logger.error(
                    "[{}] handler error in {}: {}",
                    self.name, room.room_id, e, exc_info=True,
                )
                await self._send_error(room.room_id, event, e)
            finally:
                await self._set_typing(room.room_id, on=False)

        # Stored for the drain, not registered with nio: the live sync is
        # only a doorbell, delivery happens in `_drain`.
        self._handlers.append((event_type, wrapper))

    # ── Drain: the timeline is the queue ──────────────────────────────────
    #
    # Each cycle we read everything past the per-room cursor straight off
    # the timeline via `room_messages` and dispatch it in order, in the
    # rooms that can hold new events (`due_rooms.py` has the rules). Reading
    # the timeline (rather than trusting the live sync payload) is gap-free:
    # a burst that outran a "limited" sync is still fully on the timeline,
    # so nothing is dropped under load.

    DRAIN_PAGE_SIZE = 50
    # How far back the first look at a room reaches (see `_drain_room`).
    FIRST_LOOK_REACH_MS = 120_000
    MAX_DRAIN_PAGES = 40  # safety cap: up to ~2000 backlogged events per room

    @property
    def _due(self) -> DueRooms:
        """The rooms the next drain must read, every joined room at first."""
        if self._due_rooms is None:
            self._due_rooms = DueRooms(self.client.rooms)
        return self._due_rooms

    async def _drain(self) -> None:
        """Process new events in the due rooms, in timeline order."""
        if not self._handlers or self._client is None:
            return
        for room_id in sorted(self._due.due()):
            # A room nio never joined (an invite that was withdrawn) has no
            # history to read for the bot and no room to dispatch to.
            if room_id not in self._client.rooms:
                self._due.left(room_id)
                continue
            try:
                await self._drain_room(room_id)
            except Exception as e:
                # Raised while dispatching: the room stays due and the
                # event is handled again on the next pass. Not a failed
                # page, so it does not count towards giving up a read.
                logger.warning("[{}] drain error in {}: {}", self.name, room_id, e)

    async def _drain_room(self, room_id: str) -> None:
        """Dispatch the events past a room's cursor, oldest first, and report the read.

        The read pages back from the live sync position to the cursor, or
        to the start of the history or `MAX_DRAIN_PAGES`, and dispatches
        only once it got there. A page that fails, as an error response or
        an exception, dispatches nothing from the read and leaves the room
        due, so the next pass reads it again from the same cursor.
        Dispatching the pages already read would move the cursor past the
        older events on the page that failed, and those would never be
        read. Once the room's reads have failed for `GIVE_UP_AFTER_SECONDS`
        in a row, a failing read handles what it got and logs the events it
        skips. The room stays due until a read reaches the cursor.
        """
        # First sight of a room: anchor the cursor a little before "now". Not
        # at the start, so the room's history is not replayed; not at "now",
        # because a bot added without an invite (`stack messages join`) first
        # sees the room on this drain, and the first message typed into a new
        # room usually falls in between. Invites anchor at the join instead.
        if room_id not in self._cursors:
            self._advance_cursor(room_id, int(time.time() * 1000) - self.FIRST_LOOK_REACH_MS)

        cursor = self._cursors[room_id]
        pending, error = await self._read_back_to(room_id, cursor)
        if error is not None:
            if getattr(error, "status_code", None) == "M_FORBIDDEN":
                logger.info("[{}] not in {} any more, stop reading it: {}",
                            self.name, room_id, error)
                self._due.left(room_id)
                return
            if self._due.read_failed(room_id, self._clock()):
                logger.warning("[{}] history read failed in {}: {}",
                               self.name, room_id, error)
                return
            self._log_skipped(room_id, cursor, pending, error)
        else:
            self._due.read_succeeded(room_id)

        for event in sorted(pending, key=lambda e: getattr(e, "server_timestamp", 0)):
            await self._dispatch(room_id, event)
            # Advance only after the handler returns: a crash mid-handler
            # replays the event (at-least-once), it is never skipped.
            self._advance_cursor(room_id, getattr(event, "server_timestamp", cursor))
            # Move the public read receipt too, so the room shows the bot's
            # "Seen by" progress. Purely cosmetic — the cursor above is the
            # source of truth, so a failed receipt never affects delivery.
            await self._set_read_receipt(room_id, getattr(event, "event_id", None))
        if error is None:
            self._due.read_finished(room_id)

    async def _read_back_to(self, room_id: str, cursor: int) -> tuple[list, object | None]:
        """The events of a room newer than `cursor`, newest first, and the error that stopped the read.

        Pages back from the live sync position until it crosses the
        cursor, reaches the start of the history (no `end`, or an `end`
        that does not move), or `MAX_DRAIN_PAGES`. An empty page with an
        `end` is not the start of the history, so the read goes on. The
        error is None for a read that got there, else the error response
        or exception of the page that failed, with the pages read before
        it.
        """
        pending: list = []
        start = self.client.next_batch
        for _ in range(self.MAX_DRAIN_PAGES):
            try:
                resp = await self.client.room_messages(
                    room_id, start=start, direction=MessageDirection.back,
                    limit=self.DRAIN_PAGE_SIZE,
                )
            except Exception as e:
                return pending, e
            if not isinstance(resp, RoomMessagesResponse):
                return pending, resp
            crossed = False
            for event in resp.chunk:  # newest -> oldest
                if getattr(event, "server_timestamp", 0) <= cursor:
                    crossed = True
                    break
                pending.append(event)
            if crossed or not resp.end or resp.end == start:
                break
            start = resp.end
        return pending, None

    def _log_skipped(self, room_id: str, cursor: int, pending: list, error) -> None:
        """Say which events a read that gave up leaves behind."""
        if not pending:
            logger.warning(
                "[{}] history reads in {} have failed for {:.0f}s or more: {}. "
                "Nothing read, so nothing is skipped yet: the room is read "
                "again from the same cursor on the next pass",
                self.name, room_id, GIVE_UP_AFTER_SECONDS, error)
            return
        oldest = min(getattr(e, "server_timestamp", 0) for e in pending)
        logger.warning(
            "[{}] history reads in {} have failed for {:.0f}s or more: {}. "
            "Handling the {} newest events; the events after {} and before "
            "{} (server timestamps, ms) are skipped",
            self.name, room_id, GIVE_UP_AFTER_SECONDS, error, len(pending), cursor, oldest)

    async def ack_event(self, room_id: str, event) -> None:
        """Durably advance the cursor to `event` BEFORE its handler returns.

        Opt-in escape hatch from the drain's at-least-once contract, for
        handlers whose side effects must run at most once. The concrete
        case: stacker commands recreate this very container (`stack up`
        ends in a core refresh), so the handler can never return and
        advance-after would replay the command on every restart — a
        self-sustaining loop. Acking first trades a possibly-lost "Done"
        reply for never re-executing.

        Capture/document handlers must NOT call this: their replays are
        deliberate (61d2093) and dedup'd downstream.
        """
        ts = getattr(event, "server_timestamp", 0)
        if ts > self._cursors.get(room_id, 0):
            self._advance_cursor(room_id, ts)
        await self._set_read_receipt(room_id, getattr(event, "event_id", None))

    async def _set_read_receipt(self, room_id: str, event_id: str | None) -> None:
        """Best-effort public m.read receipt for the "Seen by" indicator."""
        if not event_id:
            return
        try:
            await self.client.update_receipt_marker(room_id, event_id)
        except Exception as e:
            logger.debug("[{}] read receipt update failed in {}: {}",
                         self.name, room_id, e)

    async def _dispatch(self, room_id: str, event) -> None:
        """Invoke every handler whose registered type matches the event.

        Speech is decoded first, so what handlers match against is the
        text of the message rather than its encoding.
        """
        room = self.client.rooms.get(room_id)
        if room is None:
            return

        event = self._media.plain(event)
        if voice.is_voice(event) and not self._wants_voice(room, event):
            return
        if voice.is_voice(event) and self._transcriber is None:
            await self._on_voice_unheard(room, event)
            return
        decoding = voice.is_voice(event)
        if decoding:
            # Transcription can run for minutes and happens before any
            # handler could raise the indicator itself. A handler that
            # matches clears it in the wrap's `finally`; the two paths
            # below clear it where no handler runs at all.
            await self._set_typing(room_id, on=True)
            event = await self._decode_voice(room_id, event)
            if event is None:
                await self._set_typing(room_id, on=False)
                return

        handled = False
        for event_type, handler in self._handlers:
            if isinstance(event, event_type):
                handled = True
                await handler(room, event)
        if decoding and not handled:
            await self._set_typing(room_id, on=False)

    def _wants_voice(self, room, event) -> bool:
        """Whether this bot decodes a voice message in `room`.

        Every voice message it can hear, by default. A bot present in a
        room only for part of what happens there declines the rest: the
        decode costs a transcription and shows the bot typing, which is
        noise to the people in the room. A declined voice message is
        dispatched to no handler.
        """
        return True

    async def _on_voice_unheard(self, room, event) -> None:
        """Speech is off: a voice message stays audio. Silent unless one bot says so."""

    async def _decode_voice(self, room_id: str, event):
        """Return the text event this voice message decodes to, or None.

        None means the words could not be recovered, because whisper is
        unreachable or found no speech. Without a transcriber the caller
        never gets here (`_on_voice_unheard`). The event is then
        dispatched to no handler rather than answered with an error: the
        recording remains visible in the room, and every bot present
        reporting the same failure for audio not addressed to it would
        add noise without adding information.
        """
        content = event.source.get("content", {})
        url = content.get("url", "")
        filename = content.get("filename") or content.get("body") or "voice.ogg"

        async def run() -> dict:
            audio = await self._download_media(url)
            if not audio:
                raise LLMError(f"could not download {url}")
            raw = await self._transcriber.transcribe(
                audio, filename=filename, vocabulary=voice.household_vocabulary(os.environ))
            # whisper returns an unpunctuated run of words; the polish
            # pass restores sentence boundaries. Both forms are stored,
            # since re-polishing later is cheap and re-transcribing is
            # not.
            text = raw
            if raw.strip() and self._transcript_cleanup is not None:
                text = await Transcriber.polish(raw, self._transcript_cleanup)
            return {"raw": raw, "text": text, "url": url, "filename": filename}

        try:
            transcript = (await voice.TRANSCRIPTS.run(event.event_id, run))["text"]
        except LLMError as e:
            logger.warning(
                "[{}] transcription failed for {}: {}",
                self.name, event.event_id, e,
            )
            return None
        if not transcript.strip():
            logger.info(
                "[{}] no speech found in {}", self.name, event.event_id,
            )
            return None

        logger.info(
            "[{}] heard {} in {}: {}...",
            self.name, event.sender, room_id, transcript[:80],
        )
        return RoomMessage.parse_event(
            voice.transcribed_source(event.source, transcript)
        )

    # ── Typing + error response ──────────────────────────────────────────
    #
    # The framework owns the "bot is working" signal. Handlers that used
    # to call `_set_typing` themselves can drop those calls — the wrap in
    # `add_event_callback` handles it.

    async def _set_typing(self, room_id: str, on: bool = True) -> None:
        """Toggle the bot's typing indicator in a room.

        Best-effort: a typing call that fails (room not joined yet,
        homeserver hiccup) shouldn't crash the message handler. The
        300000ms (5 min) timeout matches what the archivist used before
        this moved into the framework.
        """
        logger.info("[{}] typing -> {} in {}", self.name, "on" if on else "off", room_id)
        try:
            resp = await self.client.room_typing(
                room_id, typing_state=on, timeout=300000,
            )
            logger.info("[{}] typing response: {}", self.name, type(resp).__name__)
        except Exception as e:
            logger.warning("[{}] typing toggle failed: {}", self.name, e)

    async def _room_send(
        self,
        room_id: str,
        content: dict,
        message_type: str = "m.room.message",
    ):
        """Thin wrapper around ``self.client.room_send``.

        Exists so subclasses can route every send through a single
        framework-owned method — useful when we want to add cross-
        cutting behavior (audit logging, retries, etc.) without
        touching every call site. Returns the homeserver's answer: nio
        returns a refusal as an error response and does not raise it.
        """
        return await self.client.room_send(
            room_id=room_id, message_type=message_type, content=content,
        )

    async def _react(
        self, room_id: str, event_id: str | None, emoji: str,
    ) -> str | None:
        """Annotate an event with an emoji reaction (MSC2677).

        The bot's way to signal state on a specific message without a
        separate timeline reply, for example 👀 the moment it picks up a
        capture. Routes through `_room_send` so the transport seam stays
        in one place. Best-effort, like the typing indicator and read
        receipt: a reaction that fails (homeserver hiccup, room not
        joined) must not crash a handler mid-capture.

        Returns the reaction's own event id, or None when nothing was
        sent. A 👀 is remembered by message, and the ✅ or ❌ that ends
        the work on the same message removes it: a message then shows
        its result, not its history.
        """
        if not event_id:
            return None
        content = {
            "m.relates_to": {
                "rel_type": "m.annotation",
                "event_id": event_id,
                "key": emoji,
            },
        }
        try:
            resp = await self._room_send(
                room_id, content, message_type="m.reaction",
            )
        except Exception as e:
            logger.warning("[{}] reaction {} failed in {}: {}",
                           self.name, emoji, room_id, e)
            return None
        reaction_id = getattr(resp, "event_id", None)
        if not reaction_id:
            logger.warning("[{}] reaction {} refused in {}: {}",
                           self.name, emoji, room_id, resp)
        if emoji == EYES and reaction_id:
            self._eyes_reactions[(room_id, event_id)] = reaction_id
        elif emoji in (CHECK, CROSS) and (
            reaction_id or _is_duplicate_annotation(resp)
        ):
            # Only a result that is on the message may replace the 👀: a
            # refused result must leave the sign that the message was seen.
            # A duplicate annotation means the result is already there.
            await self._unreact(
                room_id, self._eyes_reactions.pop((room_id, event_id), None),
            )
        return reaction_id

    async def _unreact(self, room_id: str, reaction_id: str | None) -> None:
        """Remove one of the bot's own reactions by redacting its event.

        Best-effort like `_react`: a redaction that fails (homeserver,
        a room the bot left) is logged and never raised, because the
        result reaction is already set and the work is done.
        """
        if not reaction_id:
            return
        try:
            resp = await self.client.room_redact(room_id, reaction_id)
        except Exception as e:
            logger.warning("[{}] removing reaction failed in {}: {}",
                           self.name, room_id, e)
            return
        if not getattr(resp, "event_id", None):
            logger.warning("[{}] removing reaction refused in {}: {}",
                           self.name, room_id, resp)

    async def _send(
        self, room_id: str, text: str, reply_to: str | None = None,
        *, metadata: dict | None = None, thread_root_event_id: str | None = None,
        line_breaks: bool = False, msgtype: str = "m.text", html: str | None = None,
    ) -> None:
        """Send a formatted ``m.room.message``: markdown body + HTML.

        The single formatted-reply path for every bot. ``text`` is sent
        verbatim as the plaintext ``body`` and rendered to
        ``formatted_body`` for rich clients by ``stack.matrix.html``, the
        one converter every bot uses (tables and fenced code enabled).
        ``reply_to`` quotes a prior event; ``thread_root_event_id`` posts
        it as an ``m.thread`` reply under that root (e.g. an email's full
        body under its card); ``metadata`` merges extra top-level keys
        into the content dict.

        Matrix content is a JSON object, so custom keys (e.g.
        ``dev.famstack.event``) are invisible to clients but readable by
        the bot when it fetches the event back — that's how a filing
        notification carries its structured envelope on the same visible
        message.

        Routes through ``_room_send`` so the typing indicator refreshes
        after every send: Matrix clients clear the indicator when they
        see a new bot message, so a long handler that posts an
        intermediate status would otherwise run silently afterwards.

        ``line_breaks`` keeps every newline as a ``<br>``, as a chat does
        (Slack, WhatsApp): a pasted email body needs it, where single
        newlines would otherwise collapse.

        ``msgtype`` is ``m.text`` for anything people read as a normal
        answer; the framework's own error notices pass ``m.notice`` so
        Element renders them in the muted bot styling.

        ``html`` replaces the converted HTML, for a message whose HTML
        shows more than its markdown can, such as a part folded into
        ``<details>``; ``text`` stays what a client without HTML reads.
        """
        if html is None:
            html = matrix_html(text, line_breaks=line_breaks)
        content: dict = {
            "msgtype": msgtype,
            "body": text,
            "format": "org.matrix.custom.html",
            "formatted_body": html,
        }
        if thread_root_event_id:
            content["m.relates_to"] = {
                "rel_type": "m.thread",
                "event_id": thread_root_event_id,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": reply_to or thread_root_event_id},
            }
        elif reply_to:
            content["m.relates_to"] = {"m.in_reply_to": {"event_id": reply_to}}
        if metadata:
            content.update(metadata)
        await self._room_send(room_id, content)

    # Whether a bot's answer to a processed item threads under the source
    # message (keeping the main timeline quiet) or posts inline. On by
    # default; a per-room override is a planned knob.
    REPLY_IN_THREAD = True

    def _reply_in_thread(self, room_id: str) -> bool:
        """Per-room reply-placement policy. Today a single default for
        every room; the seam where per-room configuration will plug in."""
        return self.REPLY_IN_THREAD

    @staticmethod
    def get_thread_root(event) -> str | None:
        """The id of the thread ``event`` belongs to, or None if it's a
        top-level message.

        Reads the event's own ``m.thread`` relation. Matrix is the
        ledger, so the relation on the source event is authoritative —
        the bot keeps no thread bookkeeping of its own. A None/eventless
        argument is simply not in a thread.
        """
        rel = (
            getattr(event, "source", None) or {}
        ).get("content", {}).get("m.relates_to", {})
        if rel.get("rel_type") == "m.thread":
            return rel.get("event_id")
        return None

    @classmethod
    def check_in_thread(cls, event) -> bool:
        """Whether ``event`` was posted inside a thread."""
        return cls.get_thread_root(event) is not None

    async def _answer(
        self, room_id: str, text: str, source_event: str | None,
        *, metadata: dict | None = None, msgtype: str = "m.text", html: str | None = None,
    ) -> None:
        """Post the bot's answer to a processed item.

        Threads under the source message by default so routine filings
        don't crowd the main timeline; falls back to an inline reply
        when the room opts out (the historic behavior, kept for the
        per-room knob). With no source event there's nothing to attach
        to, so it posts plain.

        Matrix forbids nested threads: when the source message already
        lives in a thread, the answer joins *that* thread rather than
        spawning a malformed one rooted at an in-thread event. We fetch
        the source (Matrix is the ledger) and reuse its root; a top-
        level source roots a fresh thread at itself. Either way the
        answer quotes the source via the reply fallback. ``html`` is
        passed on to ``_send``.
        """
        if not (source_event and self._reply_in_thread(room_id)):
            await self._send(
                room_id, text, source_event, metadata=metadata, msgtype=msgtype, html=html,
            )
            return
        root = source_event
        try:
            resp = await self.client.room_get_event(room_id, source_event)
            existing = self.get_thread_root(getattr(resp, "event", None))
            if existing:
                root = existing
        except Exception as e:
            logger.debug("[{}] thread-root fetch failed for {}: {}",
                         self.name, source_event, e)
        await self._send(
            room_id, text, reply_to=source_event,
            thread_root_event_id=root, metadata=metadata, msgtype=msgtype, html=html,
        )

    # The famstack event envelope rides as a custom key on the visible
    # m.room.message (see `_send`'s `metadata`), so a filing is a single
    # replayable timeline event.
    FAMSTACK_EVENT_KEY = "dev.famstack.event"

    # The raw-ingest block on an inbound message: the verbatim original a
    # source posts before classification, distinct from the post-classify
    # `dev.famstack.event` filing envelope above.
    SOURCE_KEY = "dev.famstack.source"

    # Marks a media event as bot-posted on behalf of a source (an email
    # attachment today): tells the archivist not to attribute the bot as a
    # person and carries provenance for the capture's tags.
    ATTACHMENT_KEY = "dev.famstack.attachment"

    # The markers above are the two ways one component hands work to
    # another. An event carrying one is addressed by contract, not by who
    # is in the room, so the ambient rules that decide ordinary chat
    # (thread ownership, mention) have no say over it.
    HANDOFF_KEYS = (SOURCE_KEY, ATTACHMENT_KEY)

    @classmethod
    def is_handoff(cls, event) -> bool:
        """Whether ``event`` was posted for another component to act on."""
        content = (getattr(event, "source", None) or {}).get("content", {})
        return any(key in content for key in cls.HANDOFF_KEYS)

    @staticmethod
    def is_bot_user(user_id: str) -> bool:
        """Whether a Matrix user is one of the stack's own accounts, not a person.

        Bot accounts have a localpart ending in ``-bot`` (mail-bot,
        archivist-bot, stacker-bot, …). The tech admin is the other one: it
        creates every room and has to stay joined, because Synapse's admin
        join only works in rooms it is in, but nobody talks as it. The
        framework owns this one definition so every surface agrees on it:
        counting the humans in a room (scope/visibility), ignoring
        bot-to-bot chatter, deciding on-behalf-of attribution.
        """
        localpart = (user_id or "").split(":")[0].lstrip("@")
        return localpart.endswith("-bot") or localpart == TECH_ADMIN_USERNAME

    async def post_source_message(
        self,
        room_id: str,
        *,
        body: str,
        source: str,
        raw_content: str,
        fields: dict | None = None,
        thread_root_event_id: str | None = None,
    ) -> str | None:
        """Post a twofold ingest message and return its event id.

        Two faces on one timeline event: a human-readable rendered ``body``
        (markdown + HTML for rich clients) and a machine ``dev.famstack.source``
        block carrying the verbatim ``raw_content`` plus per-source ``fields``
        (an email's from / message_id / thread_root, a future source's own
        descriptors). ``raw_content`` is the reproducibility anchor (ADR-010):
        re-deriving the vault entry reads it, never the upstream server.

        When ``thread_root_event_id`` is given the message is posted as an
        ``m.thread`` reply under that root (with a reply fallback so
        non-threaded clients still show it in context), so an email
        conversation maps onto one Matrix thread. Returns the new event's id
        — the caller uses the first message's id as the thread root for the
        rest — or None on failure.

        Framework plumbing: any ingest source posts through here and gets the
        twofold + threaded shape without reimplementing the wire format.
        """
        source_block: dict = {"source": source, "raw_content": raw_content}
        if fields:
            source_block.update(fields)

        html = matrix_html(body)
        content: dict = {
            "msgtype": "m.text",
            "body": body,
            "format": "org.matrix.custom.html",
            "formatted_body": html,
            self.SOURCE_KEY: source_block,
        }
        if thread_root_event_id:
            content["m.relates_to"] = {
                "rel_type": "m.thread",
                "event_id": thread_root_event_id,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": thread_root_event_id},
            }
        try:
            resp = await self.client.room_send(
                room_id=room_id, message_type="m.room.message", content=content,
            )
        except Exception as e:
            logger.warning("[{}] post_source_message failed: {}", self.name, e)
            return None
        return getattr(resp, "event_id", None)

    async def _reply_parent_envelope(self, room_id: str, event) -> dict | None:
        """Return the famstack envelope on the message ``event`` replies to.

        When a user replies to one of the bot's own messages, fetch the
        parent from the homeserver and hand back its
        ``dev.famstack.event`` content (Matrix is the ledger — no local
        cache). The caller decides what the envelope *means*.

        Returns None when the event isn't a reply, the parent fetch
        fails, the parent isn't ours, or it carries no envelope. The
        ownership check matters: a reply to another user's message that
        happens to carry a matching key must not fire.
        """
        in_reply_to = (
            getattr(event, "source", {})
            .get("content", {})
            .get("m.relates_to", {})
            .get("m.in_reply_to", {})
            .get("event_id")
        )
        if not in_reply_to:
            return None
        try:
            resp = await self.client.room_get_event(room_id, in_reply_to)
        except Exception as e:
            logger.debug("[{}] reply parent fetch failed: {}", self.name, e)
            return None
        parent = getattr(resp, "event", None)
        if parent is None:
            return None
        if getattr(parent, "sender", None) != self.user_id:
            return None
        envelope = parent.source.get("content", {}).get(self.FAMSTACK_EVENT_KEY)
        return envelope if isinstance(envelope, dict) else None

    async def _thread_envelopes(
        self, room_id: str, root_event_id: str, *, limit: int = 10,
    ) -> list[tuple[str, dict]]:
        """Our own famstack envelopes in the thread rooted at
        ``root_event_id``, newest first.

        The threaded sibling of ``_reply_parent_envelope``. Someone
        writing inside a thread is answering what the thread holds, and
        their client's ``m.in_reply_to`` does not say which message that
        is: for a threaded message the relation is a *falling back*
        pointer at the newest event in the thread (Matrix v1.4), there
        so thread-blind clients still render some context. Following it
        lands on whatever we happened to post last. So we ask the
        homeserver for the thread's children instead — Matrix is the
        ledger, the bot keeps no thread bookkeeping — and hand back
        every envelope we ourselves posted there.

        In an encrypted room the homeserver hands the children back as
        ciphertext, and nio decrypts a relations answer no more than any
        other it did not sync (see ``_decrypted``). So each of our own
        children is decrypted with the bot's keys before its content is
        read; without that a correction in a private chat finds no
        filing.

        Newest first, because a bot's later message in a thread
        supersedes its earlier one. Bounded to ``limit`` events
        examined so one chat message can never turn into unbounded API
        calls. Returns ``(event_id, envelope)`` pairs; as with the
        single-hop sibling, the caller decides what an envelope
        *means*. An id that roots no thread simply has none.
        """
        envelopes: list[tuple[str, dict]] = []
        try:
            examined = 0
            async for related in self.client.room_get_event_relations(
                room_id, root_event_id, RelationshipType.thread,
            ):
                examined += 1
                if examined > limit:
                    break
                if getattr(related, "sender", None) != self.user_id:
                    continue
                related = self._decrypted(room_id, related)
                content = (getattr(related, "source", None) or {}).get("content", {})
                envelope = content.get(self.FAMSTACK_EVENT_KEY)
                event_id = getattr(related, "event_id", None)
                if isinstance(envelope, dict) and event_id:
                    envelopes.append((event_id, envelope))
        except Exception as e:
            logger.debug("[{}] thread relations fetch failed for {}: {}",
                         self.name, root_event_id, e)
        return envelopes

    def _decrypted(self, room_id: str, event):
        """``event`` decrypted with the bot's keys, or as it came.

        nio decrypts what a sync, ``room_messages`` and ``room_get_event``
        return, but not the events of ``room_get_event_relations``: those
        arrive as the ``MegolmEvent`` the homeserver stores. This decrypts
        one such event. It needs ``room_id``, because a relations answer
        does not set it on its events. An unencrypted event, or one the
        bot has no key for, comes back unchanged, so the caller reads no
        content from it rather than failing.

            related = self._decrypted("!chat:home", megolm_event)
            related.source["content"]["dev.famstack.event"]   # readable now
        """
        if not isinstance(event, MegolmEvent) or not getattr(self.client, "olm", None):
            return event
        event.room_id = event.room_id or room_id
        try:
            return self.client.decrypt_event(event)
        except Exception as e:
            logger.debug("[{}] could not decrypt {} in {}: {}",
                         self.name, event.event_id, room_id, e)
            return event

    async def thread_owner(
        self, room_id: str, root_event_id: str, *, limit: int = 20,
    ) -> str | None:
        """Which bot the thread at ``root_event_id`` belongs to.

        famstack's bots all thread, so one room carries several
        conversations at once: the archivist's filing under an upload,
        the mail bot's email under its card, the agent answering a
        question. Inside a thread nobody repeats a name on every line —
        the thread *is* the tie between a message and its responder — so
        a bot that treats every thread it can see as its own ends up
        answering, and filing, someone else's conversation.

        **A thread belongs to the first bot that replied into it, other
        than whoever started it.** Two halves, both load-bearing:

        *First reply*, because that is what created the thread. Our
        convention is that a bot answers by threading under the message
        it answers, so the root is normally the human's own upload or
        question; the reply is the bot's claim on it. Being first is also
        a fact that never changes, which is what makes ownership stable —
        a bot that merely spoke most recently could take a thread away
        from the bot people are actually in conversation with.

        *Other than the starter*, because a producer posting under its
        own root is still publishing, not conversing. The mail bot posts
        an email's card, then its full body and attachments underneath;
        the archivist's filing is the first real answer there, and the
        people must be able to correct it in that thread.

        Returns a bot mxid (possibly this bot's own), or None when no bot
        has answered — a thread between people, which belongs to nobody.
        Bounded by ``limit`` so one chat message can never become an
        unbounded walk. Best-effort: a homeserver failure reads as
        "nobody's", so a transient error leaves bots quiet rather than
        letting one act on a thread it may not own.
        """
        try:
            resp = await self.client.room_get_event(room_id, root_event_id)
        except Exception as e:
            logger.debug("[{}] thread root fetch failed for {}: {}",
                         self.name, root_event_id, e)
            return None
        starter = getattr(getattr(resp, "event", None), "sender", None)
        try:
            examined = 0
            async for related in self.client.room_get_event_relations(
                room_id, root_event_id, RelationshipType.thread,
                direction=MessageDirection.front,
            ):
                examined += 1
                if examined > limit:
                    break
                sender = getattr(related, "sender", None)
                if sender and sender != starter and self.is_bot_user(sender):
                    return sender
        except Exception as e:
            logger.debug("[{}] thread relations fetch failed for {}: {}",
                         self.name, root_event_id, e)
        return None

    def _ensure_http(self) -> aiohttp.ClientSession:
        """The shared aiohttp session, created on first use.

        Subclasses that make their own HTTP calls (Paperless, OpenAI,
        Forgejo) reuse this one session instead of spinning up their
        own, so there's a single pool with a single framework-owned
        lifecycle. Closed in `_aclose` on shutdown.

        The explicit timeout is load-bearing: aiohttp's default is
        300s total, and one black-holed request (e.g. a host port that
        accepts the connection and never answers) blocks the bot's
        whole event loop for five minutes of total silence. Bound it
        so a hang surfaces as a fast, named ClientError instead.
        """
        if self._http is None:
            self._http = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=60, connect=10),
            )
        return self._http

    async def _sync_display_name(self) -> None:
        """Make the Matrix profile match the configured display name.

        bot.toml's `name` is authoritative. Account provisioning only runs for
        bots without a session, so a rename would otherwise never reach an
        already-created account — this applies it on every launch. Best-effort:
        only writes when it differs, and a profile error is logged, not fatal.
        """
        if not self.display_name:
            return
        try:
            resp = await self.client.get_displayname(self.user_id)
            current = getattr(resp, "displayname", None)
            if current != self.display_name:
                await self.client.set_displayname(self.display_name)
                logger.info(
                    "[{}] Display name set to {!r}", self.name, self.display_name,
                )
        except Exception as e:
            logger.warning("[{}] Could not set display name: {}", self.name, e)

    async def _download_media(self, mxc_url: str) -> bytes | None:
        """A file from the media repository, decrypted if it came from an
        encrypted room; None on failure (`stack.matrix.media`)."""
        return await self._media.download(self._ensure_http(), self.client.access_token,
                                          mxc_url)

    async def _upload_media(
        self, data: bytes, filename: str, content_type: str,
    ) -> str | None:
        """Upload bytes to the media repo, returning the ``mxc://`` URI; None
        on failure (`stack.matrix.media`)."""
        return await self._media.upload(self._ensure_http(), self.client.access_token,
                                        data, filename, content_type)

    async def send_file(
        self,
        room_id: str,
        *,
        data: bytes,
        filename: str,
        mimetype: str,
        msgtype: str = "m.file",
        caption: str | None = None,
        thread_root_event_id: str | None = None,
        metadata: dict | None = None,
    ) -> str | None:
        """Upload bytes and post them as an ``m.file``/``m.image`` message.

        Framework plumbing so any bot can hand a file to the room without
        reimplementing upload + the event shape. ``caption`` rides in ``body``
        (MSC4274: ``filename`` is the real name, ``body`` the human note) so a
        downstream consumer can read it as a hint while keeping the true
        filename. ``thread_root_event_id`` threads it under a root (e.g. an
        email's message), ``metadata`` merges custom keys (a future
        attachment-reference block). Returns the event id, or None on failure.

        In an encrypted room the file goes up encrypted and the event
        carries it as ``file`` instead of ``url``, as an app sends it: nio
        parses an event with a plain ``url`` there as a ``BadEvent``, so no
        bot in the room would see the file.
        """
        content: dict = {
            "msgtype": msgtype,
            "body": caption or filename,
            "filename": filename,
            "info": {"mimetype": mimetype, "size": len(data)},
        }
        room = self.client.rooms.get(room_id)
        if room is None:
            # Whether it encrypts is unknown, and nio refuses to send there.
            logger.warning("[{}] send_file: not in room {}", self.name, room_id)
            return None
        if room.encrypted:
            try:
                content["file"] = await self._media.upload_encrypted(
                    self._ensure_http(), self.client.access_token, data)
            except UploadRefused as e:
                logger.error("[{}] send_file: the upload was refused: {}", self.name, e)
                return None
        else:
            mxc = await self._upload_media(data, filename, mimetype)
            if not mxc:
                return None
            content["url"] = mxc
        if thread_root_event_id:
            content["m.relates_to"] = {
                "rel_type": "m.thread",
                "event_id": thread_root_event_id,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": thread_root_event_id},
            }
        if metadata:
            content.update(metadata)
        try:
            resp = await self.client.room_send(
                room_id=room_id, message_type="m.room.message", content=content,
            )
        except Exception as e:
            logger.warning("[{}] send_file failed: {}", self.name, e)
            return None
        return getattr(resp, "event_id", None)

    def _format_handler_error(self, event, exc: BaseException) -> str:
        """Render an exception as a user-facing message.

        The default is a plain apology in the stack's language, so every
        bot has *something* sensible out of the box. Subclasses override
        to map specific exception types to kinder messages (e.g. "the
        model is asleep, try again in a minute").
        """
        if isinstance(exc, asyncio.TimeoutError):
            return self._said("timeout")
        return self._said("failed")

    def _said(self, text: str, **fields) -> str:
        """The framework's text named `text` in the bot's language, with
        `fields` filled in (`_WORDS`)."""
        words = _WORDS.get(self.language, _WORDS["en"])
        return words[text].format(**fields) if fields else words[text]

    @staticmethod
    def error_anchor(event) -> str | None:
        """The message a failure should be reported against.

        For an ordinary event that is the event itself. For a
        ``ReactionEvent`` it is ``reacts_to``: the user acted *on* another
        message (📎 a mail card), so the reaction event id is bot
        bookkeeping no client will render a reply to. Anchoring on the
        target instead puts the ❌ and the explanation exactly where the
        user is looking, next to the 👀 the handler already left there.
        """
        return getattr(event, "reacts_to", None) or getattr(event, "event_id", None)

    async def _send_error(self, room_id: str, event, exc: BaseException) -> None:
        """Report a handler failure where the user can see it.

        Two signals, both anchored on ``error_anchor``: a ❌ reaction so
        the outcome is visible at a glance in the timeline, and the
        explanation as a threaded reply, in the same thread every other
        answer about that message lands in. Uses ``m.notice`` so Element
        renders it with the bot-message styling rather than as a regular
        chat line.

        Best-effort — if the send itself fails we log at warning and
        stop, no recursion.
        """
        anchor = self.error_anchor(event)
        try:
            text = self._format_handler_error(event, exc)
            if anchor:
                await self._react(room_id, anchor, CROSS)
            await self._answer(room_id, text, anchor, msgtype="m.notice")
        except Exception as e:
            logger.warning(
                "[{}] error-response send failed in {}: {}",
                self.name, room_id, e,
            )

    async def on_first_sync(self) -> None:
        """Called once after the very first sync. Override to send welcome
        messages, announce the bot to rooms, etc. Not called on restarts."""
        pass

    async def on_room_joined(self, room_id: str) -> None:
        """Called once after the bot has joined a room AND its state
        is populated by the first sync that includes it.

        Hook for join-time behaviour like posting a welcome message.
        Default is a no-op so subclasses opt in explicitly. Contract:
        ``self.client.rooms[room_id]`` is guaranteed to exist and to
        carry members + name when this fires. The framework wires
        invite-accept to a sync-response callback to enforce that
        contract so subclasses do not need to poll or defer.
        """

        pass

    async def _on_sync_for_pending_joins(self, resp) -> None:
        """SyncResponse callback that drains ``_pending_room_joins``.

        For every room id queued by the invite-accept handler, check
        whether nio has populated its state in this sync. If so, fire
        ``on_room_joined`` exactly once and discard the entry.
        Rooms whose state hasn't arrived yet stay queued for the next
        sync.
        """

        if not isinstance(resp, SyncResponse) or not self._pending_room_joins:
            return
        for room_id in list(self._pending_room_joins):
            room = self._client.rooms.get(room_id) if self._client else None
            if room is None or not getattr(room, "users", None):
                logger.debug(
                    "[{}] joined {} but state not in client.rooms yet, "
                    "waiting for next sync", self.name, room_id,
                )
                continue
            self._pending_room_joins.discard(room_id)
            logger.info(
                "[{}] room state ready, firing on_room_joined({})",
                self.name, room_id,
            )
            try:
                await self.on_room_joined(room_id)
            except Exception as e:
                logger.warning(
                    "[{}] on_room_joined({}) failed: {}",
                    self.name, room_id, e,
                )

    # ── Per-event routing primitives ─────────────────────────────────────
    #
    # Every bot needs the same three answers per event: which room is this
    # and how was the bot set up there, was the bot addressed, and should
    # it act at all. They live in the framework so subclasses do not
    # reinvent them.
    #
    # The room's config is the one network read among them, so it happens
    # once, in `_message_context`, and the value travels on the context:
    # `_should_react` and every handler further down read `ctx.config`
    # instead of the homeserver. Subclasses override the small seam
    # ``_room_mode_allows_react`` when they want another gate.

    async def _message_context(self, room) -> RoomContext:
        """The context a message is handled with: the room as it is now,
        and the bot's config for it (``get_room_config``), read once.

        Call it once where a handler starts acting on a message (a text,
        a file, a reaction), and pass the value down: routing
        (``_should_react``) and the handlers read the same ``ctx.config``,
        so one message costs one account-data read. A room nobody
        configured, or a read that fails, gives an empty ``config``,
        which every option reads as its default.

            ctx = await self._message_context(room)
            # RoomContext(room_id="!family:simpson", alias="family-chat",
            #             ..., config={"process": "react"})
            if not self._should_react(ctx, mentioned=False):
                return                  # react mode: wait for a reaction
        """
        config = await self.get_room_config(room.room_id)
        return context_for(room, bot_user_id=self.user_id, config=config)

    def _room_context(self, room) -> RoomContext:
        """The room's identity, without its config: no network.

        For questions that need no setting: "is this the memories room?"
        before a message is routed, a welcome on joining a room, the
        members of a room. ``config`` is None here (not read), and routing
        refuses such a context, so code that routes or files by a setting
        takes ``_message_context`` instead.
        """
        return context_for(room, bot_user_id=self.user_id)

    def _is_bot_mentioned(self, event) -> bool:
        """True if the event explicitly addresses this bot.

        Three paths, OR-ed:

          1. ``m.mentions.user_ids`` (MSC3952) — modern Matrix clients
             (Element X, Element-web) populate this list when the user
             tab-completes a mention. This is the authoritative signal:
             the user *meant* to ping the bot.
          2. Mxid substring in the body — for clients that don't emit
             ``m.mentions`` and for messages that pasted the full
             ``@bot:server`` form. The check is on the full mxid, not
             the localpart, so a casual mention of the bot's name in
             chat doesn't trip the gate.
          3. Addressed by name, the way people talk: "Archivist, when does
             the insurance renew?" (`stack.name_trigger`, the same rule the
             agent uses, from the bot's `name` in bot.toml). Only on the
             main timeline: in a thread or a reply the conversation already
             has an address, and there a message without a pick from the
             list keeps its meaning (for the archivist, a correction).
        """
        content = (
            event.source.get("content", {}) if hasattr(event, "source") else {}
        )
        mentions = content.get("m.mentions") or {}
        if self.user_id in (mentions.get("user_ids") or []):
            return True
        body = getattr(event, "body", "") or ""
        if self.user_id in body:
            return True
        relates = content.get("m.relates_to") or {}
        if relates.get("rel_type") == "m.thread" or relates.get("m.in_reply_to"):
            return False
        if voice.was_transcribed(content):
            return addressed_by_voice(body, self.display_name or "")
        return addressed_by_name(body, self.display_name or "")

    def _should_react(self, ctx: RoomContext, *, mentioned: bool) -> bool:
        """Whether the bot acts on the current event at all.

        An explicit ``mentioned`` @-tag is never gated: addressing the bot
        by name is an unambiguous request that overrides any room mode.

        Everything else goes through ``_room_mode_allows_react``, which
        reads the room's ``process`` option from ``ctx.config``. That
        includes DMs: a one-person room defaults to ``auto``, but a person
        who sets ``!config process react`` there gets react mode too.
        "Who is this for" (a DM has one obvious answer) and "when should I
        act" (auto or react) are separate questions; the mode configures
        only the second. No network: the config came with the context.

        Raises TypeError for a context whose config was not read
        (``_room_context``), mentioned or not: read as ``auto`` it would
        act on a message in a room set to ``react``. Raises TypeError too
        when a subclass overrides ``_room_mode_allows_react`` with
        ``async def``, as in 0.4: the coroutine would count as True.

            ctx = await self._message_context(room)   # config: process=react
            self._should_react(ctx, mentioned=False)  # False
            self._should_react(ctx, mentioned=True)   # True
            self._should_react(self._room_context(room), mentioned=False)
            # TypeError: ... use `await self._message_context(room)`
        """
        self._config_of(ctx)
        if mentioned:
            return True
        allows = self._room_mode_allows_react(ctx)
        if inspect.isawaitable(allows):
            # 0.4 had this seam async. An unawaited coroutine is truthy,
            # so an old override would open the gate it meant to close.
            if inspect.iscoroutine(allows):
                allows.close()
            raise TypeError(
                f"{type(self).__name__}._room_mode_allows_react is async; since "
                "0.5 it is a plain method that reads `ctx.config`: drop "
                "`async` and any `await` in it"
            )
        return allows

    def _room_mode_allows_react(self, ctx: RoomContext) -> bool:
        """The configurable branch of ``_should_react``.

        Reads the room's ``process`` option from ``ctx.config``:

          * ``react``: the bot ignores plain messages; the only trigger
            is an explicit reaction (🔖 to save). Returns False.
          * ``auto`` or unset: the bot processes messages as they arrive
            (the default). Returns True.

        Set per room with ``!config process auto|react``. A subclass that
        overrides it writes a plain method: the config is on ``ctx``, so
        there is nothing to await.
        """
        return self.room_option(ctx, "process") != "react"

    @staticmethod
    def _config_of(ctx: RoomContext) -> Mapping[str, Any]:
        """``ctx.config``, or a TypeError when the context never read it.

        A context from ``_room_context`` carries None, not ``{}``: treating
        it as "nobody configured this room" would silently drop every
        setting, react mode included. The message names the fix.
        """
        if ctx.config is None:
            raise TypeError(
                "this RoomContext was built without the room's config "
                "(`_room_context`); route and read settings with the context "
                "from `await self._message_context(room)`"
            )
        return ctx.config

    # ── Per-room config (the bot's room account data) ────────────────────
    #
    # Per-room bot settings live in the bot's *room account data*, not a
    # room state event. Writing room state needs power level 50 (a room
    # moderator), which a bot invited to a room does not have, so a
    # state-event write is silently rejected. Account data is the bot's
    # own: writable regardless of power level, server-stored (survives
    # restarts), and read fresh — no local cache. nio has no high-level
    # account-data setter, so we hit the REST endpoint directly with the
    # bot's token. The friendly `!config` command is the write interface;
    # a handler reads the values from its message's context
    # (`_message_context`, `RoomContext.config`), not from here.

    ROOM_CONFIG_TYPE = "dev.famstack.room"

    # Declarative registry of room-config options. One entry drives
    # validation, the `!config` status view, and the set acknowledgement,
    # so they never drift. `default` is the value assumed when the option
    # is unset; `describe` maps each allowed value to a one-line meaning,
    # a string or a table by language (`in_language`). An option may carry
    # `confirm`, a function `(value, language) -> str` that gives a value its
    # own answer to `!config <option> <value>` instead of the generic one.
    # Subclasses extend this dict to add their own options, and read a
    # room's value with `room_option(ctx, <option>)` on the message's
    # context, which falls back to the `default` declared here.
    CONFIG_OPTIONS: dict[str, dict] = {
        "process": {
            "default": "auto",
            "describe": {
                "auto": {lang: words["process_auto"] for lang, words in _WORDS.items()},
                "react": {lang: words["process_react"] for lang, words in _WORDS.items()},
            },
        },
    }

    def room_option(self, ctx: RoomContext, name: str) -> Any:
        """The room's value for the option ``name``, or its default.

        ``ctx`` is the message's context (``_message_context``); the
        default is the one ``CONFIG_OPTIONS`` declares, so a bot never
        repeats it. Raises TypeError for a context without its config,
        like routing does, and KeyError for an option the bot never
        declared.

            # Marge sent `!config process react` in the kitchen; nobody
            # set `process` in the living room.
            self.room_option(kitchen_ctx, "process")      # "react"
            self.room_option(living_room_ctx, "process")  # "auto"
        """
        return self._option_value(self._config_of(ctx), name)

    def _option_value(self, config: Mapping[str, Any], name: str) -> Any:
        """``config``'s value for ``name``, else the declared default: the
        one home of an option's default, for ``room_option`` and the
        ``!config`` status view."""
        return config.get(name, self.CONFIG_OPTIONS[name]["default"])

    def _room_config_url(self, room_id: str) -> str:
        return (
            f"{self.homeserver}/_matrix/client/v3/user/"
            f"{quote(self.user_id)}/rooms/{quote(room_id)}"
            f"/account_data/{self.ROOM_CONFIG_TYPE}"
        )

    def _auth_headers(self) -> dict:
        return {"Authorization": f"Bearer {self.client.access_token}"}

    async def get_room_config(self, room_id: str) -> dict:
        """The bot's config for this room (its ``dev.famstack.room`` room
        account data), or ``{}`` when unset. Read fresh; best-effort, so a
        404 or a transient error reads as "no config" rather than crashing
        routing."""
        try:
            async with self._ensure_http().get(
                self._room_config_url(room_id), headers=self._auth_headers(),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data if isinstance(data, dict) else {}
                return {}
        except Exception as e:
            logger.debug("[{}] room config read failed in {}: {}",
                         self.name, room_id, e)
            return {}

    async def set_room_config(self, room_id: str, **updates) -> bool:
        """Merge ``updates`` into the room's config. Returns True on a
        confirmed write — the caller reports honestly rather than acking a
        write that never landed."""
        merged = {**await self.get_room_config(room_id), **updates}
        try:
            async with self._ensure_http().put(
                self._room_config_url(room_id),
                headers=self._auth_headers(), json=merged,
            ) as resp:
                if resp.status >= 400:
                    logger.warning("[{}] room config write failed in {}: {} {}",
                                   self.name, room_id, resp.status,
                                   await resp.text())
                    return False
                return True
        except Exception as e:
            logger.warning("[{}] room config write error in {}: {}",
                           self.name, room_id, e)
            return False

    async def _maybe_handle_config_command(self, room, event) -> bool:
        """Handle a ``!config`` room-config command. Returns True when the
        message was a config command (and is now handled), so the caller
        stops routing it as anything else.

        Grammar:
          ``!config``                 show the current config + options
          ``!config <option> <value>``  set an option (from CONFIG_OPTIONS)

        Any room member may set it; the room's members trust each other. Dispatched
        ahead of the room-mode gate so a room can always be switched back
        out of react mode.
        """
        body = (getattr(event, "body", "") or "").strip()
        if not body.startswith("!config"):
            return False
        reply_to = getattr(event, "event_id", None)
        parts = body.split()

        # `!config <option> <value>` — set, if the option/value are known.
        if len(parts) >= 3:
            key, value = parts[1], parts[2]
            opt = self.CONFIG_OPTIONS.get(key)
            if opt and value in opt["describe"]:
                # An option may refuse a value for this room, with its reason.
                refusal = await opt["refuse"](room, value, getattr(event, "sender", "")) if "refuse" in opt else None
                if refusal:
                    await self._send(room.room_id, refusal, reply_to)
                    return True
                if await self.set_room_config(room.room_id, **{key: value}):
                    if "confirm" in opt:
                        ack = opt["confirm"](value, self.language)
                    else:
                        meaning = in_language(opt["describe"][value], self.language)
                        ack = self._said("config_set", key=key, value=value, meaning=meaning)
                else:
                    ack = self._said("config_not_saved")
                await self._send(room.room_id, ack, reply_to)
                return True

        # Bare `!config`, or an unrecognized option/value: show the status
        # view, which doubles as the help (it lists every option + values).
        await self._send(
            room.room_id, await self._render_config(room.room_id), reply_to,
        )
        return True

    async def _render_config(self, room_id: str) -> str:
        """The `!config` status view: current value of each option and the
        values it can take, built from CONFIG_OPTIONS so it never drifts.
        Greeting-flavored but compact."""
        cfg = await self.get_room_config(room_id)
        lines = [self._said("config_title"), ""]
        for key, opt in self.CONFIG_OPTIONS.items():
            current = self._option_value(cfg, key)
            lines.append(f"**{key}**: {current}")
            for value, desc in opt["describe"].items():
                mark = "▸" if value == current else "·"
                lines.append(f"  {mark} {value}: {in_language(desc, self.language)}")
            lines.append("")
        example = self._example_setting()
        lines.append(
            self._said("config_how")
            + (self._said("config_example", example=example) if example else ".")
        )
        return "\n".join(lines)

    def _example_setting(self) -> str | None:
        """``"<option> <value>"`` for the status view's example: the bot's
        first option with its first value other than the default, so the
        example names only what this bot has. ``{"voice": default "off",
        values off/on}`` gives ``"voice on"``; the framework's options give
        ``"process react"``. None when no option has a second value."""
        for name, opt in self.CONFIG_OPTIONS.items():
            for value in opt["describe"]:
                if value != opt["default"]:
                    return f"{name} {value}"
        return None

    @staticmethod
    def normalize_emoji(key: str) -> str:
        """Strip the emoji variation selector so a reaction key like
        ``'👍️'`` (👍 + U+FE0F) compares equal to ``'👍'``. Reaction keys
        frequently carry the selector; matching a binding without
        normalizing silently misses those reactions."""
        return (key or "").replace("\uFE0F", "").strip()

    @staticmethod
    def strip_mention(
        body: str, bot_user_id: str, *, formatted_body: str | None = None,
        display_name: str | None = None,
    ) -> str:
        """Remove the bot mention (and any clinging punctuation/whitespace)
        from a message body.

        Used after ``_is_bot_mentioned`` to recover the *actual* query
        the user typed: ``"@archivist-bot:home.local Pollos?"`` → ``"Pollos?"``.
        Idempotent: callers can apply it unconditionally; if neither
        mxid nor display-name mention is present, the body is returned
        unchanged.

        Three rendering paths to handle:
          1. Legacy: the raw mxid appears in ``body``. Strip it.
          2. Modern: clients with ``m.mentions`` support (Element X,
             Element-web) render the mention as the bot's DISPLAY NAME
             in ``body`` (``"Archivist: find MLX"``) and put the mxid
             only inside the HTML ``formatted_body``. We pull the
             display name from the formatted_body's anchor element and
             strip it from the start of ``body``.
          3. Addressed by name ("Archivist, find MLX", "..., Archivist?"):
             the address is dropped, see `stack.name_trigger`.
          4. None of these: nothing to strip.

        Conservative on punctuation: trims a single trailing ``:`` or
        ``,`` after the mention (common in tab-complete output) and
        collapses the surrounding whitespace, nothing more.
        """
        if not body:
            return body

        # Path 1: raw mxid in body.
        if bot_user_id in body:
            cleaned = body.replace(bot_user_id, " ", 1)
            cleaned = cleaned.replace(" : ", " ").replace(" , ", " ")
            return " ".join(cleaned.split()).strip()

        # Path 2: anchored mention in formatted_body. Find the anchor
        # whose href points at the bot's mxid, take its text content,
        # and strip that prefix from `body`. Display names are
        # user-controlled; this also tolerates Element's
        # ``"DisplayName: "`` colon suffix and the bare-token form.
        if formatted_body:
            import re
            pattern = re.compile(
                r'<a[^>]+href="(?:https?://)?matrix\.to/#/'
                + re.escape(bot_user_id)
                + r'"[^>]*>([^<]+)</a>',
                re.IGNORECASE,
            )
            match = pattern.search(formatted_body)
            if match:
                display = match.group(1).strip()
                if display and body.startswith(display):
                    rest = body[len(display):]
                    rest = rest.lstrip()
                    if rest[:1] in {":", ","}:
                        rest = rest[1:].lstrip()
                    return rest.strip()

        # Path 3: addressed by name, no pill.
        if display_name:
            return strip_address(body, display_name)
        return body

    async def stop(self) -> None:
        """End the sync loop: at once while it waits, after the work in hand."""
        self._running = False
        if self._waiting is not None and not self._waiting.done():
            self._waiting.cancel()

    # ── Message cursor ───────────────────────────────────────────────
    # Per-room timestamp of the last processed message. Callbacks
    # registered via add_event_callback() only see newer messages.

    def _load_cursors(self):
        try:
            return json.loads(self._cursor_file.read_text())
        except Exception:
            return {}

    def _advance_cursor(self, room_id, server_timestamp):
        self._cursors[room_id] = server_timestamp
        self._cursor_file.write_text(json.dumps(self._cursors))

    def _anchor_cursor_on_join(self, room_id) -> None:
        """Start a freshly joined room's cursor at the join itself.

        Without this the anchor is set by whichever drain first notices
        the room, which also discards everything sent in between. That
        window is not theoretical: the bot posts a welcome from the join
        handler, so the first thing a member types in reply to it lands
        squarely inside it and was dropped in silence.

        A room already carrying a cursor keeps it, so a re-invite cannot
        rewind or skip a room the bot was already following.
        """
        if room_id not in self._cursors:
            self._advance_cursor(room_id, int(time.time() * 1000))
