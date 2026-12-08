"""archivist_rooms: what the archivist knows about the room a message came from.

    rooms = ArchivistRooms(bot, diary=diary, services=lambda: services)
    rooms.is_documents_room(ctx)              # the documents room feeds Paperless
    await rooms.topic_binding(room, sender)   # TopicBinding of a "Topic: ..." room, or None
    rooms.scope_bucket(room)                  # "marge" in a DM, "family" with two people
    await rooms.welcome_if_needed(room, ctx)  # the room's welcome, once

The archivist routes by room. One room is the documents room and feeds
Paperless. Every other room is a capture room. A room whose name starts
with `Topic:` or `Thema:` is a topic room, and its captures file into
the topic's folder. The humans in a room decide the scope: one person
means that person's bucket, two or more the shared bucket. Bots never count.

The topic binding is the bot's own `dev.famstack.capture` timeline event,
not room state, because a bot has power level 0 in a room a person
created and cannot write state there. It is read newest first, cached
for the process, and followed when a topic is renamed.

The welcome uses the room's history in the same way: it asks whether the
bot has posted there. The `help` command shows the same text.

The bot (a MicroBot) is the chat port: its client, `t`, `_send`,
`room_option` and its settings. This module does not import the bot's module.
"""

from __future__ import annotations

from typing import Callable

from loguru import logger

from stack.bot import RoomContext
from stack.cards.links import topic_card
from stack.cards.lookup import renamed_topic
from stack.links import go_topic, public
from stack.matrix.history import own_events
from stack.vault import RESERVED_TOPIC_IDS

from .topic_room.texts import topic_welcome
from .document_pipeline import utc_now_isoformat
from .pipeline import DEFAULT_LANGUAGE
from .topic_rooms import (
    TopicBinding,
    binding_from_state,
    bucket_for_scope,
    is_reserved,
    make_room_state,
    parse_topic_name,
    renamed_state,
    scope_from_members,
)

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .archivist_services import ArchivistServices

__all__ = ["ArchivistRooms"]


class ArchivistRooms:
    """The archivist's view of its rooms: kind, topic, scope and welcome.

    Two caches last for the process: the welcomed rooms and the topic
    bindings. Each room costs at most one history query for each.

        rooms = ArchivistRooms(bot, diary=diary, services=lambda: services)
        binding = await rooms.topic_binding(room, "@marge:simpson")
        binding.bucket if binding else rooms.scope_bucket(room)
    """

    def __init__(self, bot, *, diary, services: Callable[[], "ArchivistServices | None"]):
        self._bot = bot
        self._diary = diary
        # None before the bot started. The rename check reads its vault.
        self._services = services
        self._welcomed_rooms: set[str] = set()
        self._topic_bindings: dict[str, TopicBinding] = {}

    def _ai_status(self) -> str:
        if self._bot.openai_url:
            return self._bot.t("ai_on")
        return self._bot.t("ai_off")


    # ── Documents room ───────────────────────────────────────────────────
    #
    # The documents room is the one room whose alias is `documents_room_alias`.
    # Every other room, a DM included, is in capture mode as soon as the bot
    # joins it. The alias is compared on every event, so a renamed alias or
    # a room joined late needs no restart.

    def is_documents_room(self, ctx) -> bool:
        """Whether the room's alias is the documents room's alias.

        An empty alias (no Paperless) makes every room a capture room.
        """
        return bool(self._bot.documents_room_alias) and ctx.alias == self._bot.documents_room_alias


    # ── Topic rooms ──────────────────────────────────────────────────────
    #
    # A room whose name starts with `Thema:` or `Topic:` is a topic room.
    # The capture reads its binding from the room's history. When there is
    # none, it parses the room name and writes the binding then. The
    # result is a `TopicBinding` for the bucket and the tag seeds.

    def _reserved_topic_slugs(self) -> set[str]:
        """The slugs that name a folder inside a bucket, which a topic may not take."""
        return set(RESERVED_TOPIC_IDS)


    async def _read_topic_state(self, room_id: str) -> dict | None:
        """The room's `dev.famstack.capture` binding, or None.

        The binding is the bot's own timeline event, because a state event
        needs power level 50, which the bot lacks in a room a person
        created. `own_events` reads newest first, so the latest binding
        wins. None on a miss or any nio error: both mean "no binding yet".
        """
        if self._bot._client is None:
            return None
        try:
            events = await own_events(
                self._bot._client, room_id, self._bot.user_id, ["dev.famstack.capture"])
        except Exception as e:
            logger.debug(
                "[archivist] topic binding read failed for {}: {}",
                room_id, e,
            )
            return None
        for ev in events:
            source = getattr(ev, "source", None) or {}
            content = source.get("content")
            if isinstance(content, dict):
                return content
        return None


    async def _write_topic_state(self, room_id: str, content: dict) -> bool:
        """Post the `dev.famstack.capture` binding as the bot's own timeline event.

        Returns False on any nio error. The binding still applies to the
        current capture. Element does not show the event type.
        """
        if self._bot._client is None:
            return False
        try:
            await self._bot._client.room_send(
                room_id, "dev.famstack.capture", content,
            )
            return True
        except Exception as e:
            logger.warning(
                "[archivist] topic binding write failed for {}: {}",
                room_id, e,
            )
            return False


    def human_members(self, room) -> list[str]:
        """The room's members that are not bot accounts (`MicroBot.is_bot_user`).

        A room with mail-bot, archivist-bot and one person has one human.
        """
        users = getattr(room, "users", None) or {}
        return [u for u in users if not self._bot.is_bot_user(u)]


    def count_humans(self, room) -> int:
        """The number of humans in the room (`human_members`)."""
        return len(self.human_members(room))


    def scope_owner_localpart(self, room, sender_mxid: str, scope) -> str:
        """The localpart that owns a personal-scope topic bucket.

        With a personal scope and one human in the room, that human,
        because the sender of an email is a bot. Otherwise the sender.
        """
        if scope == "personal":
            humans = self.human_members(room)
            if len(humans) == 1:
                return humans[0].split(":")[0].lstrip("@").lower()
        return sender_mxid.split(":")[0].lstrip("@").lower()


    def scope_bucket(self, room) -> str:
        """The bucket of a room by its members: the one human's, else the shared bucket.

        Bot-posted content in a room with no topic binding files here. A
        human's capture uses the sender's bucket instead.
        """
        humans = self.human_members(room)
        if len(humans) == 1:
            return humans[0].split(":")[0].lstrip("@").lower()
        return self._bot.shared_bucket


    def write_in(self, ctx: RoomContext) -> str | None:
        """The language the room chose for its filings (`!config language`),
        or None for the household language.

        It reads the message's context, so a filing makes no second read:
        `{"language": "en"}` gives "en", `{}` or "default" gives None.
        """
        choice = self._bot.room_option(ctx, "language")
        return None if choice in ("", DEFAULT_LANGUAGE) else choice


    async def topic_binding(self, room, sender_mxid: str) -> TopicBinding | None:
        """The room's topic binding, following a rename of its topic.

        A rename (`stack memory topic rename`) moves the topic's folder.
        Every binding is checked against the vault, a cached one too, so
        no capture files into the old folder (`_followed`).
        """
        first = room is not None and room.room_id not in self._topic_bindings
        binding = await self._bound_topic(room, sender_mxid)
        if binding is None:
            return None
        binding = await self._followed(room.room_id, binding)
        if first:
            await self._declare_topic_card(binding)
        return binding


    async def _followed(self, room_id: str, binding: TopicBinding) -> TopicBinding:
        """`binding`, or the binding to the id a rename gave its topic.

        While the bound folder exists, this is one directory check. After
        a rename, the topic card that lists the bound id among its former
        ids names the new one (`renamed_topic`). The new binding is posted
        like any other and cached once the post landed.
        """
        services = self._services()
        root = services.vault.root() if services is not None else None
        owner = binding.bucket.rpartition("/")[0]
        found = renamed_topic(owner, binding.slug, root=root) if root and owner else None
        if found is None:
            return binding
        content = renamed_state(binding, topic=found[0], title=found[1])
        renamed = binding_from_state(content) or binding
        wrote = await self._write_topic_state(room_id, content)
        logger.info("[archivist] topic {!r} was renamed: room {} now files into {!r}",
                    binding.slug, room_id, renamed.bucket)
        if wrote:
            self._topic_bindings[room_id] = renamed
        else:
            self._topic_bindings.pop(room_id, None)
        return renamed


    async def _bound_topic(self, room, sender_mxid: str) -> TopicBinding | None:
        """The cached binding, else the one in the room's history, else a new one.

        Returns None when the room is no topic room.
        """
        if room is None:
            return None
        cached = self._topic_bindings.get(room.room_id)
        if cached is not None:
            return cached
        state = await self._read_topic_state(room.room_id)
        binding = binding_from_state(state)
        if binding is not None:
            self._topic_bindings[room.room_id] = binding
            return binding
        return await self._bootstrap_topic(room, sender_mxid)

    async def _bootstrap_topic(self, room, sender_mxid: str) -> TopicBinding | None:
        """Bind a room whose name reads as a topic, and post the binding.

        Returns None when the name is no topic or its slug is reserved.
        A failed post leaves the binding uncached, so the next capture tries again.
        """
        room_name = (
            getattr(room, "name", None)
            or getattr(room, "display_name", None)
            or ""
        )
        parsed = parse_topic_name(room_name)
        if parsed is None:
            return None
        if is_reserved(parsed.slug, self._reserved_topic_slugs()):
            logger.info(
                "[archivist] refusing topic bootstrap: slug {!r} from "
                "room {!r} collides with a reserved bucket name",
                parsed.slug, parsed.display_name,
            )
            return None

        scope = scope_from_members(self.count_humans(room))
        # A personal scope nests under the room's one human, not the sender,
        # because the sender of an email is a bot.
        owner_localpart = self.scope_owner_localpart(room, sender_mxid, scope)
        content = make_room_state(
            parsed=parsed, scope=scope,
            bootstrapped_by=sender_mxid,
            sender_localpart=owner_localpart,
            shared_bucket=self._bot.shared_bucket,
            bootstrapped_at=utc_now_isoformat(),
        )
        wrote = await self._write_topic_state(room.room_id, content)
        logger.info(
            "[archivist] bootstrapped topic {!r} → bucket {!r} (scope={}, "
            "bootstrapped_by={})",
            parsed.display_name, content["bucket"], scope, sender_mxid,
        )
        binding = binding_from_state(content)
        # A failed post stays uncached, so the next capture posts it again.
        if binding is not None and wrote:
            self._topic_bindings[room.room_id] = binding
        return binding


    async def _declare_topic_card(self, binding: TopicBinding) -> None:
        """Declare the topic's card with the room's name as its title.

        Only the room knows the name as written ("Itchy & Scratchy Land");
        the slug lost the `&`. `topic_binding` calls this the first time
        the process resolves the room, after a rename is followed. An
        existing card stays, so renaming the room changes nothing.
        """
        services = self._services()
        mirror = services.mirror if services is not None else None
        if mirror is None:
            return
        owner = binding.bucket.rpartition("/")[0]
        await mirror.declare(*topic_card(owner, binding.slug, binding.display_name))


    def room_by_id(self, room_id: str):
        """The nio Room for a room id, or None when the client is not connected
        or does not track the room."""
        if self._bot._client is None:
            return None
        rooms = getattr(self._bot._client, "rooms", None) or {}
        return rooms.get(room_id)


    # ── Welcome ──────────────────────────────────────────────────────────
    #
    # The first event the bot sees in a room gets a welcome that fits the
    # room (documents, topic, DM or capture). The room's history is the
    # gate: a query for the bot's own messages needs no power level, which
    # a state event would. The `help` command serves the same text.

    @staticmethod
    def _display_name(room) -> str:
        return (
            getattr(room, "name", None)
            or getattr(room, "display_name", None)
            or ""
        )


    def welcome_kind_for(self, room, ctx) -> str:
        """Which welcome fits the room: `topic`, `documents`, `personal` or `capture`.

        The order is topic name, documents alias, DM, then capture.
        """
        name = self._display_name(room)
        if parse_topic_name(name) is not None:
            return "topic"
        if self.is_documents_room(ctx):
            return "documents"
        if getattr(ctx, "is_dm", False):
            return "personal"
        return "capture"


    async def topic_page_link(self, room) -> str:
        """The address of the room's topic page, or "" when there is none.

        The bucket comes from the room's binding, else from the room's name
        and members as the first filing would bind it, because the welcome
        comes before any binding. A room that is no topic room, or a stack
        with no link base, has no link.
        """
        parsed = parse_topic_name(self._display_name(room))
        if parsed is None or not self._bot.link_base_url:
            return ""
        binding = binding_from_state(await self._read_topic_state(room.room_id))
        if binding is not None:
            bucket = binding.bucket
        else:
            scope = scope_from_members(self.count_humans(room))
            owner = self.scope_owner_localpart(room, "", scope)
            bucket = bucket_for_scope(parsed.slug, scope, sender_localpart=owner,
                                      shared_bucket=self._bot.shared_bucket)
        return public(go_topic(bucket), self._bot.link_base_url)

    def welcome_text_for(self, room, ctx, entries: str = "single", link: str = "") -> str:
        """The welcome text for the room's kind (`welcome_kind_for`).

        The topic welcome describes the room's `entries` mode (`single` or
        `grouped`, as `!config` holds it), `link` is its topic page.
        """
        kind = self.welcome_kind_for(room, ctx)
        parsed = parse_topic_name(self._display_name(room))
        if kind == "topic" and parsed is not None:
            return topic_welcome(
                self._bot.language, entries,
                display=parsed.display_name, minutes=self._bot.topic_window_minutes, link=link)
        if kind == "documents":
            return self._bot.t(
                "welcome_documents",
                url=self._bot.paperless_public_url,
                ai_status=self._ai_status(),
            )
        if kind == "personal":
            return self._bot.t("welcome_personal")
        return self._bot.t("welcome_capture")


    async def _bot_has_posted_in(self, room_id: str) -> bool:
        """Whether the bot has posted a message in the room.

        Returns False on any nio error. A new room then gets a welcome,
        possibly a second one, and is never left without.
        """
        if self._bot._client is None:
            return False
        try:
            return bool(await own_events(
                self._bot._client, room_id, self._bot.user_id, ["m.room.message"]))
        except Exception as e:
            logger.debug(
                "[archivist] welcome history check failed for {}: {}",
                room_id, e,
            )
            return False


    async def welcome_if_needed(self, room, ctx) -> None:
        """Post the room's welcome the first time the bot sees it.

        The room is marked before the send, so a burst of events in a new
        room posts one welcome.
        """
        # The diary room gets no welcome. Its daily notices explain the cards.
        if self._bot._diary.is_room(ctx):
            return

        if room is None:
            return
        room_id = room.room_id
        if room_id in self._welcomed_rooms:
            return
        if await self._bot_has_posted_in(room_id):
            self._welcomed_rooms.add(room_id)
            return
        self._welcomed_rooms.add(room_id)
        entries = await self._bot.room_entries(room_id)
        text = self.welcome_text_for(room, ctx, entries, await self.topic_page_link(room))
        await self._bot._send(room_id, text)
