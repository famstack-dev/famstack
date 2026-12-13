"""archivist: the document filing bot, a router over its collaborators.

    # loaded by the bot runner from bot/bot.toml
    bot = ArchivistBot(homeserver, user_id, password, session_dir, **kw)
    await bot.start()

A person sends a photo of a letter, a PDF, a link or a pasted text to a
chat room. In the documents room it goes to Paperless: OCR, classification
by the AI, tags, a card in the family memory, and a reply with a link. In
every other room it becomes a capture: a bookmark or a note, written as a
card into the room's topic or the sender's bucket. A reply on a filing
corrects it; `(` and `)` combine a multi-page scan; any other text in the
documents room, or to the bot by name, searches.

This module holds what a MicroBot must: the settings, the callbacks,
`start`, and the routing of `_on_file`, `_on_text` and `_on_reaction`.
Each topic is a collaborator built in `__init__`, like `DiaryRoom`:

    _on_file ──────┬──> ArchivistScan         a page of an open scan
                   ├──> ArchivistDocuments    Paperless, the filing reply
                   └──> ArchivistCaptures     a capture, its reply
    _on_text ──────┬──> ArchivistCorrections  a reply on one of our filings
                   ├──> ArchivistSources      an email the mail bot posted
                   ├──> ArchivistScan         `(` and `)`
                   ├──> ArchivistSearch       search, `show <n>`
                   └──> ArchivistDocuments, ArchivistCaptures  a link, a paste
    _on_reaction ──────> ArchivistReactions   🔖 keep, 📎 to Paperless, 🔁 retry

    ArchivistRooms     which room is which: documents, topic, scope, welcome
    archivist_texts    the chat's words, in the household language
    archivist_services the services the work is handed to (Paperless, ...)

A collaborator gets the services it uses and its siblings explicitly. It
gets this bot as its chat port (send, react, answer, the client, `t`),
never this module, because the bot runner and the tests replace those
methods on the bot after it is built. The MicroBot base class does the
Matrix login, the encryption and the sync loop.
"""

import asyncio
import os
from dataclasses import replace
from pathlib import Path

from loguru import logger
from nio import (
    AsyncClient,
    ReactionEvent,
    RoomMessageMedia,
    RoomMessageImage,
    RoomMessageFile,
    RoomMessageAudio,
    RoomMessageText,
)

from .pdf_analysis import (
    DEFAULT_REFORMAT_MAX_PDF_PAGES,
    DEFAULT_VISION_MAX_PDF_PAGES,
)
from .pipeline import DEFAULT_CLASSIFY_MAX_CHARS
from stack import resolve_model
from stack.bot import EYES, MicroBot, normalize_alias, voice
from stack.matrix.messages import held_message, replaced_words
from stack.message_groups.collector import GroupCollector
from stack.message_groups.held import HeldMessage
from stack.message_groups.links import link_of

from .archivist_captures import ArchivistCaptures
from .archivist_corrections import ArchivistCorrections
from .archivist_documents import SUPPORTED_MSGTYPES, ArchivistDocuments, event_date
from .archivist_reactions import ArchivistReactions
from .archivist_rooms import ArchivistRooms
from .archivist_services import ArchivistServices, build_services
from .archivist_scan import ArchivistScan
from .archivist_search import ArchivistSearch
from .archivist_sources import ArchivistSources
from .archivist_texts import HELP_COMMANDS, SCAN_BEGIN, SCAN_END, entries_option, language_option, t
from .topic_room.desk import file_topic_group, lift_sign, sign_collecting
from .topic_room.texts import entries_switch_text
from .text_utils import (
    attachment_caption as _attachment_caption,
    clean_filename as _clean_filename,
    is_just_url as _is_just_url,
    looks_like_paste,
    split_scan_command as _split_scan_command,
)
from .diary_room import DEFAULT_JOB_AT, DiaryRoom

__all__ = ["ArchivistBot"]


def _held_text(event, query: str | None = None) -> HeldMessage:
    """A text or voice event as the held message that `capture_held` files.

    `query` replaces the event's words, as the router read them without a
    mention. A voice message keeps the caption of its transcript block.
    """
    content = event.source.get("content", {})
    kind = "voice" if voice.was_transcribed(content) else "text"
    caption = _attachment_caption(content.get(voice.TRANSCRIPT_KEY) or {})
    held = held_message(event, content, kind=kind, caption=caption)
    return held if query is None else replace(held, body=query)


def _upload_kind(content: dict) -> str:
    return "image" if content.get("msgtype") == "m.image" else "file"


class ArchivistBot(MicroBot):
    """The archivist: routes each message to a collaborator.

        bot = ArchivistBot(homeserver, user_id, password, session_dir, services=services)
        await bot.start()
    """

    name = "archivist-bot"

    # Set by the constructor or by `start()`. Reading it earlier raises an
    # AttributeError that names it, where a None would reach a handler.
    _services: ArchivistServices

    # The framework's default (180s) is a chat budget. A document costs the
    # Paperless OCR wait (up to 120s) and three LLM calls (classify,
    # reformat, enrich), each with its own prefill, and a long PDF on a
    # small Mac takes more than eight minutes. 30 minutes only guards
    # against a stuck handler: the pipeline's own step timeouts bound
    # normal slowness. A handler that reaches it fails with ❌ and a
    # threaded notice, and 🔁 retries it.
    HANDLER_TIMEOUT_SECONDS = 1800

    def __init__(
        self, homeserver, user_id, password, session_dir, *,
        services: ArchivistServices | None = None, **settings,
    ):
        super().__init__(homeserver, user_id, password, session_dir, **settings)
        if services is not None:
            self._services = services
        self._read_environment()
        # Built here because the language option names the household language.
        self.CONFIG_OPTIONS = {
            **MicroBot.CONFIG_OPTIONS,
            "language": language_option(self.language),
            # `!config entries`: a topic room or a person's own room files
            # what a person sends in one go as one note. A shared room
            # without a topic refuses it.
            "entries": {
                **entries_option(),
                # The window is read when the answer is built, because the
                # settings load later.
                "confirm": lambda value, lang: entries_switch_text(
                    lang, value, minutes=self.topic_window_minutes),
            },
        }
        # The memories room: the archivist posts the diary's cards there once
        # a day and takes corrections in their threads (`diary_room.py`).
        self._diary = DiaryRoom(
            self,
            alias=normalize_alias(settings.get("memories_room_alias", "memories")),
            job_at=str(settings.get("diary_job_at", DEFAULT_JOB_AT)),
            state_path=Path(self._session_dir) / "diary-room.json",
        )
        self._diary_task: asyncio.Task | None = None
        self._topics_task: asyncio.Task | None = None
        self._read_settings(settings)
        self._build_collaborators()
        self._paperless_version: str = ""

    def _read_environment(self) -> None:
        """Read the stack's config the bot runner rendered into the env."""
        # `*_url` is the container-internal address (`stack-paperless:8000`)
        # and only feeds calls from the bot to a service. `*_public_url` is
        # the only address that may reach chat, the memory or an envelope,
        # and it has no fallback to the internal one: with it empty, the
        # formatters show a path or a bold title instead of a link.
        # A link to a document is built from `link_base_url` below.
        self.paperless_url = os.environ.get("PAPERLESS_URL", "")
        self.paperless_token = os.environ.get("PAPERLESS_TOKEN", "")
        self.paperless_public_url = os.environ.get("PAPERLESS_PUBLIC_URL", "")
        self.code_url = os.environ.get("CODE_URL", "")
        self.code_public_url = os.environ.get("CODE_PUBLIC_URL", "")
        # Base of every `/go` link the bot posts into chat or an envelope
        # (`stack.links` joins the path). Empty before core renders it, and
        # the reply then has no link.
        self.link_base_url = os.environ.get("LINK_BASE_URL", "")
        self.openai_url = os.environ.get("OPENAI_URL", "")
        # The stack runs without an AI for now (`[ai] provider = "none"`).
        self.ai_off = os.environ.get("AI_OFF") == "true"
        self.openai_key = os.environ.get("OPENAI_KEY", "")
        self.language = os.environ.get("LANGUAGE", "en")

    def _read_settings(self, settings: dict) -> None:
        """Read the bot's own settings (`bot.toml`, `[settings]`)."""
        self.classify_enabled = settings.get("classify", True)
        self.reformat_enabled = settings.get("reformat", True)
        # The most OCR characters the classifier sees.
        self.classify_max_chars = int(settings.get(
            "classify_max_chars", DEFAULT_CLASSIFY_MAX_CHARS,
        ))
        # Page caps for the PDF vision and reformat passes. A rendered page
        # costs 1-3K tokens, so raise both with the model's context size.
        self.vision_max_pdf_pages = int(settings.get(
            "vision_max_pdf_pages", DEFAULT_VISION_MAX_PDF_PAGES,
        ))
        self.reformat_max_pdf_pages = int(settings.get(
            "reformat_max_pdf_pages", DEFAULT_REFORMAT_MAX_PDF_PAGES,
        ))
        # The Forgejo org that holds the memory repository (`<org>/memory`).
        self.mirror_org = settings.get("mirror_org", "family")
        # A group (`stack.message_groups.collector`) closes with "--" or
        # after this window, in every room.
        self.topic_window_minutes = int(settings.get("topic_window_minutes", 30))
        # The shared bucket's slug (`[core] shared_bucket`). Documents and
        # correspondents file under it, a personal capture under its sender.
        self.shared_bucket = os.environ.get("SHARED_BUCKET", "family")
        # The alias of the one documents room. Every other room captures.
        self.documents_room_alias = normalize_alias(
            settings.get("documents_room_alias", "documents"),
        )
        # A bookmark keeps the URL and a summary. With this on, it keeps
        # the extracted body too. A note always keeps its body.
        self.capture_keep_body = bool(settings.get("capture_keep_body", False))

    def _build_collaborators(self) -> None:
        """Build one collaborator per topic, siblings handed in explicitly."""
        self._rooms = ArchivistRooms(
            self, diary=self._diary, services=lambda: getattr(self, "_services", None),
        )
        self._documents = ArchivistDocuments(
            self, rooms=self._rooms, services=lambda: self._services,
        )
        self._captures = ArchivistCaptures(
            self, rooms=self._rooms, services=lambda: self._services,
        )
        self._sources = ArchivistSources(
            self, rooms=self._rooms, captures=self._captures,
            services=lambda: self._services,
        )
        self._scan = ArchivistScan(self, documents=self._documents)
        self._reactions = ArchivistReactions(
            self, captures=self._captures, documents=self._documents,
            sources=self._sources,
        )
        self._search = ArchivistSearch(
            self, rooms=self._rooms, documents=self._documents,
            captures=self._captures, services=lambda: self._services,
        )
        self._corrections = ArchivistCorrections(
            self, rooms=self._rooms, captures=self._captures,
            services=lambda: self._services,
        )
        # Built for every room, because its loop files the groups that were
        # open when a room was turned back to `single`.
        self._topics = GroupCollector(
            Path(self._session_dir) / "topic-groups.json",
            file_group=lambda *group: file_topic_group(self, *group),
            window_minutes=self.topic_window_minutes, enabled=self._room_groups,
            behind=lambda: self._due.due(),
            present=lambda room_id: self._rooms.room_by_id(room_id) is not None,
            sign_first=lambda room_id, first: sign_collecting(self, room_id, first),
            lift_sign=lambda room_id, sign: lift_sign(self, room_id, sign),
        )

    def t(self, key: str, **kwargs) -> str:
        """The message `key` in the household language."""
        return t(self.language, key, **kwargs)

    def register_callbacks(self, client: AsyncClient) -> None:
        """Route uploads, texts and reactions to their handlers."""
        self.add_event_callback(
            self._on_file,
            (RoomMessageMedia, RoomMessageImage, RoomMessageFile, RoomMessageAudio),
        )
        self.add_event_callback(self._on_text, RoomMessageText)
        self.add_event_callback(self._on_reaction, ReactionEvent)

    async def start(self) -> None:
        """Build the services unless a test handed them in, start the loops and sync."""
        logger.info("[archivist] Config: paperless={} openai={} language={} classify={} reformat={}",
                     self.paperless_url, self.openai_url, self.language,
                     self.classify_enabled, self.reformat_enabled)
        try:
            default_model = resolve_model(f"{self.name}/classifier")
            logger.info("[archivist] Model (classifier): {}", default_model)
        except ValueError as e:
            logger.warning("[archivist] {}", e)

        if not hasattr(self, "_services"):
            self._services = build_services(self)
        # Probe the model's vision capability on every start. The classifier
        # caches the answer on disk, so a known model costs nothing.
        classifier = self._services.classifier
        if self.classify_enabled and classifier is not None:
            asyncio.create_task(classifier.has_vision())
        # The loops start here, not in `on_first_sync`, which runs once per install.
        if self._diary_task is None:
            self._diary_task = asyncio.create_task(self._diary.loop())
        if self._topics_task is None:
            self._topics_task = asyncio.create_task(self._topics.loop())
        # The framework's `start` runs the sync loop and closes the HTTP session.
        await super().start()

    async def on_first_sync(self) -> None:
        """Welcome every joined room the bot has not greeted yet.

        A room greeted in an earlier run stays silent. Rooms joined later
        get theirs from `on_room_joined`, or from the first event.
        """
        for room_id in list(self.client.rooms):
            room = self.client.rooms[room_id]
            ctx = self._room_context(room)
            try:
                await self._rooms.welcome_if_needed(room, ctx)
            except Exception as e:
                logger.warning(
                    "[archivist] welcome on first sync failed for {}: {}",
                    room_id, e,
                )

    async def on_room_joined(self, room_id: str) -> None:
        """Post the room's welcome after an invite is accepted."""
        room = self._rooms.room_by_id(room_id)
        if room is None:
            return
        ctx = self._room_context(room)
        try:
            await self._rooms.welcome_if_needed(room, ctx)
        except Exception as e:
            logger.warning(
                "[archivist] welcome on join failed for {}: {}", room_id, e,
            )


    def _wants_voice(self, room, event) -> bool:
        """Whether to transcribe a voice message.

        In the memories room only a voice reply in a thread qualifies,
        because it may correct a card. The diary transcribes the memos.
        """
        if self._diary.is_room(self._room_context(room)):
            return self.get_thread_root(event) is not None
        return True

    async def _on_voice_unheard(self, room, event) -> None:
        """Say that a voice message is not read, because speech is off.

        The answer comes only where the archivist would capture: not for a
        bot, not in another bot's thread, and as the room mode allows.
        Without it a person thinks the memo was filed. In the memories room
        a memo says that it waits: the diary keeps it and transcribes it on
        a later run with speech on. A voice reply in a thread there gets no
        answer.
        """
        if self.is_bot_user(event.sender):
            return
        if self._diary.is_room(self._room_context(room)):
            if self.get_thread_root(event) is None:
                await self._answer(room.room_id, self.t("voice_memo_waits"), event.event_id)
            return
        if not await self._thread_is_ours(room.room_id, event):
            return
        ctx = await self._message_context(room)
        if not self._should_react(ctx, mentioned=False):
            return
        await self._answer(room.room_id, self.t("voice_speech_off"), event.event_id)

    _looks_like_paste = staticmethod(looks_like_paste)

    # ── Matrix helpers ───────────────────────────────────────────────────

    def _format_handler_error(self, event, exc: BaseException) -> str:
        key = "handler_timeout" if isinstance(exc, asyncio.TimeoutError) else "handler_error"
        return self.t(key)


    async def _thread_is_ours(self, room_id: str, event) -> bool:
        """Whether `event` is ours to act on, as far as threads decide it.

        Inside a thread the archivist acts only when the thread is its own,
        such as the filing thread under an upload, where "this is Marge's,
        not Homer's" is a correction. Any other thread belongs to someone
        else's conversation, one no bot has answered in included. A message
        in no thread is always ours. The agent answers in threads, and a
        person talking to it does not repeat its name, so those lines would
        otherwise read as material to file.

        An @-mention skips this gate at the call site.
        """
        # A handoff is addressed to us. The mail bot posts an email's
        # attachments under its own card before our filing lands, so the
        # thread has no owner yet.
        if self.is_handoff(event):
            return True
        root = self.get_thread_root(event)
        if root is None:
            return True
        owner = await self.thread_owner(room_id, root)
        if owner == self.user_id:
            return True
        logger.info(
            "[archivist] thread {} belongs to {}; ignoring {} in {}",
            root, owner or "nobody", event.sender, room_id,
        )
        return False

    # ── Event handlers ───────────────────────────────────────────────────
    #
    # The callbacks route and the collaborators work. `_on_text` applies
    # the gates (own message, memories room, a bot's source, room mode,
    # another's thread), then `_route_text` reads a correction, a command
    # or content.

    async def _on_file(self, room, event) -> None:
        """An upload: a page of an open scan, a document in the documents
        room, or a capture in any other room."""
        content = self._upload_content(event)
        if content is None:
            return
        # A photo or a recording in the memories room belongs to the diary.
        # The check comes before the config read and costs no account-data read.
        if self._diary.is_room(self._room_context(room)):
            return
        ctx = await self._message_context(room)
        # The welcome comes before any other reply in the room.
        await self._rooms.welcome_if_needed(room, ctx)
        mentioned = self._is_bot_mentioned(event)
        if not self._should_react(ctx, mentioned=mentioned):
            logger.debug(
                "[archivist] skipping file from {} in {} per room mode",
                event.sender, ctx.room_id,
            )
            return
        # An upload in someone else's thread is not ours, as for a text.
        if not mentioned and not await self._thread_is_ours(room.room_id, event):
            return
        if not mentioned and await self._hold_upload(room, event, content, ctx):
            return
        await self._file_upload(room, event, content, ctx)

    def _upload_content(self, event) -> dict | None:
        """The content of a file or image upload from someone else, else None."""
        if event.sender == self.user_id:
            return None
        content = event.source.get("content", {})
        if content.get("msgtype", "") not in SUPPORTED_MSGTYPES:
            return None
        url = content.get("url", "")
        if not url or not url.startswith("mxc://"):
            return None
        return content

    async def _file_upload(self, room, event, content: dict, ctx) -> None:
        """Download an upload and hand it on: to the open scan, to Paperless
        in the documents room, else to the capture pipeline."""
        msgtype = content.get("msgtype", "")
        url = content["url"]
        # The caption (MSC4274) goes to the classifier as a hint, the way a
        # correction does. A capture also keeps it on its entry as written.
        raw_filename = content.get("filename") or content.get("body") or "document"
        caption = _attachment_caption(content)
        display_name = _clean_filename(raw_filename, msgtype)
        reply_to = event.event_id

        # With a scan open, a page waits until `)` files the batch as one document.
        if self._scan.is_open(event.sender):
            await self._scan.add_page(room.room_id, event, url, raw_filename, caption)
            return

        file_data = await self._download_media(url)
        if not file_data:
            await self._send(room.room_id, self.t("download_failed_matrix", name=display_name), reply_to)
            return

        # 👀 on the upload when the work starts, then the typing indicator.
        # The reaction is the last send before the work, so the indicator
        # stays on until the reply.
        await self._react(room.room_id, reply_to, EYES)
        await self._set_typing(room.room_id, on=True)

        # The documents room files into Paperless. Every other room captures.
        if self._rooms.is_documents_room(ctx):
            await self._documents.file(
                room.room_id, raw_filename, display_name, file_data, reply_to,
                ctx=ctx, date_filed=event_date(event),
                submitter_mxid=event.sender,
                user_hint=caption or None,
            )
        else:
            await self._captures.capture_held(
                held_message(event, content, kind=_upload_kind(content), caption=caption),
                ctx=ctx, room_id=room.room_id, data=file_data,
                attachment=content.get(self.ATTACHMENT_KEY) if isinstance(
                    content.get(self.ATTACHMENT_KEY), dict) else None)

    async def _on_text(self, room, event: RoomMessageText) -> None:
        """A text: a reply in the diary, a bot's source, or a message the
        archivist routes with `_route_text` once the gates pass."""
        if event.sender == self.user_id:
            return

        # In the memories room only replies in our card threads are ours,
        # and they are corrections (`diary_room.py`).
        if self._diary.is_room(self._room_context(room)):
            await self._diary.on_text(room, event)
            return

        # A `dev.famstack.source` block is content another bot (the mail
        # bot) posted. It goes through the capture pipeline, not the routing below.
        source = event.source.get("content", {}).get(self.SOURCE_KEY)
        if isinstance(source, dict):
            await self._sources.file_source(room, event, source)
            return

        # Other chatter from a bot is ignored, so bots cannot capture each
        # other (the mail bot's welcome as a note).
        if event.sender.split(":")[0].lstrip("@").endswith("-bot"):
            return

        query = event.body.strip()
        if not query:
            return
        # `!config` commands come before the room-mode gate, so a room can
        # always leave react mode, and before routing, so they never capture.
        if await self._refused_entries(room, event):
            return
        if await self._maybe_handle_config_command(room, event):
            return

        ctx = await self._message_context(room)
        await self._rooms.welcome_if_needed(room, ctx)
        mentioned = self._is_bot_mentioned(event)
        if not await self._text_is_ours(room, event, ctx, mentioned=mentioned):
            return
        if mentioned:
            query = self._without_mention(query, event)
        await self._route_text(room, event, query, ctx, mentioned=mentioned)

    async def _text_is_ours(self, room, event, ctx, *, mentioned: bool) -> bool:
        """Whether the room mode and the thread let this text through."""
        logger.info(
            "[archivist] text from {} in {} (alias={!r}, dm={}, docs={}, "
            "members={}, mention={})",
            event.sender, ctx.room_id, ctx.alias, ctx.is_dm,
            self._rooms.is_documents_room(ctx), len(ctx.members), mentioned,
        )
        if not self._should_react(ctx, mentioned=mentioned):
            logger.debug(
                "[archivist] skipping {} in {} per room mode",
                event.sender, ctx.room_id,
            )
            return False

        return mentioned or await self._thread_is_ours(room.room_id, event)

    def _without_mention(self, query: str, event) -> str:
        """The message without the bot's mention, or "help" for a bare mention."""
        formatted_body = event.source.get("content", {}).get("formatted_body")
        query = self.strip_mention(
            query, self.user_id, formatted_body=formatted_body,
            display_name=self.display_name,
        )
        return query or "help"

    async def _route_text(self, room, event, query: str, ctx, *, mentioned: bool) -> None:
        """Read a text that passed its gates: a correction, a command, or content."""
        # A message that quotes a filing or sits in its thread is a
        # correction, unless it mentions the bot. A mention is a question
        # to the bot, also inside a filing thread, and Element X adds an
        # `m.in_reply_to` to mentioned messages that no reply was meant.
        if not mentioned:
            anchor = await self._corrections.anchor(room.room_id, event)
            if anchor is not None and await self._corrections.handle(
                room.room_id, event, anchor, event.event_id, ctx=ctx,
            ):
                return
        if await self._route_command(room, event, query, ctx):
            return
        await self._route_content(room, event, query, ctx, mentioned=mentioned)

    async def _route_command(self, room, event, query: str, ctx) -> bool:
        """Answer `help`, a scan's opener or closer, or `show <n>`.
        Returns whether the text was one of them."""
        query_lower = query.lower()
        reply_to = event.event_id
        if query_lower in HELP_COMMANDS:
            entries = await self.room_entries(room.room_id)
            link = await self._rooms.topic_page_link(room)
            await self._send(
                room.room_id, self._rooms.welcome_text_for(room, ctx, entries, link), reply_to)
        # `(` and `scan` open a scan and take a caption: `( neue Personalausweise`.
        elif (begin := _split_scan_command(query, SCAN_BEGIN))[0]:
            await self._scan.open(room.room_id, event.sender, begin[1], reply_to)
        elif (end := _split_scan_command(query, SCAN_END))[0]:
            await self._scan.close(
                room.room_id, event.sender, end[1], reply_to, ctx=ctx,
                date_filed=event_date(event),
            )
        elif query_lower.startswith("show ") and query[5:].strip().isdigit():
            await self._search.show(room.room_id, int(query[5:].strip()), reply_to)
        else:
            return False
        return True

    async def _route_content(self, room, event, query: str, ctx, *, mentioned: bool) -> None:
        """File a link, search, keep a text, or say there is no filing here."""
        if not mentioned and await self._hold_text(room, event, query, ctx):
            return
        is_documents = self._rooms.is_documents_room(ctx)
        # Speech is deliberate, so a transcribed message passes the paste gate below.
        transcribed = voice.was_transcribed(event.source.get("content", {}))
        # With a scan open in this room, a line or a voice message between
        # `(` and `)` is kept as a note, and the reply says the scan waits.
        # Search, links and mentions still come first.
        scanning = self._scan.is_open_in(event.sender, room.room_id)
        if _is_just_url(query):
            # A mention does not change a bare link: Paperless in the
            # documents room, a bookmark elsewhere.
            await self._route_link(room, event, query, ctx, is_documents=is_documents)

        elif not mentioned and link_of(query) is not None:
            # A link inside a sentence: the link is the payload. A bookmark
            # keeps the words around it as its hint; the documents room
            # files the link alone. A mentioned message searches.
            await self._route_link(room, event, query, ctx, is_documents=is_documents)

        elif mentioned or is_documents:
            # A mention in any room, or any text in the documents room, is a search.
            await self._search.search(room.room_id, query, event.event_id, sender=event.sender)

        elif scanning or transcribed or (
            self._looks_like_paste(query) and self._rooms.count_humans(room) < 2
        ):
            await self._keep_text(room, event, query, ctx)
            if scanning:
                await self._scan.say_still_open(room.room_id, event.event_id)

        elif self.get_thread_root(event) is not None:
            # `_thread_is_ours` let this message through, and no filing of
            # ours is readable there. Say so, because silence reads as a
            # correction that was taken.
            await self._answer(room.room_id, self.t("correction_no_filing"), event.event_id)

        else:
            # Chat: short, or long in a room with other people, where 📌 keeps it.
            logger.debug(
                "[archivist] {} ignored text from {}: {!r}",
                room.room_id, event.sender, query[:60],
            )

    async def _route_link(
        self, room, event, query: str, ctx, *, is_documents: bool,
    ) -> None:
        """A link: into Paperless in the documents room, a bookmark elsewhere."""
        if is_documents:
            await self._documents.file_url(
                room.room_id, link_of(query).url, event.event_id, ctx=ctx,
                date_filed=event_date(event),
                submitter_mxid=event.sender,
            )
        else:
            await self._captures.capture_held(
                _held_text(event, query), ctx=ctx, room_id=room.room_id)

    # ── Topic rooms: a person's group of messages ─────────────────────
    #
    # With `!config entries grouped`, a topic room hands what a person sends
    # to the collector, which files each group as one note. A link joins
    # the group, is filed as the topic's bookmark when the group closes,
    # and the note lists it. A question, a command, a mention, a thread
    # message and anything during an open scan keep their normal route.

    async def _hold_text(self, room, event, query: str, ctx) -> bool:
        """Hand a text to the collector; True when taken.

        An edit (`m.replace`) is always taken. It changes a waiting message
        of the same sender, or nothing.
        """
        if not await self._holds_topics(room, event, ctx):
            return False
        content = event.source.get("content", {})
        if (edit := replaced_words(content)) is not None:
            await self._topics.edit(room.room_id, *edit, sender=event.sender)
            return True
        if (query.rstrip().endswith("?")
                or self.get_thread_root(event) is not None
                or self._scan.is_open_in(event.sender, room.room_id)):
            return False
        await self._topics.add(room.room_id, _held_text(event))
        return True

    async def _hold_upload(self, room, event, content: dict, ctx) -> bool:
        """Hand a photo or a file to the collector before any download; True when taken.

        A page of an open scan is not taken.
        """
        if self._scan.is_open(event.sender) or not await self._holds_topics(room, event, ctx):
            return False
        await self._topics.add(room.room_id, held_message(
            event, content, kind=_upload_kind(content), caption=_attachment_caption(content)))
        return True

    async def _refused_entries(self, room, event) -> bool:
        """Refuse `!config entries grouped` in a room that cannot group.

        True when answered. The setting is then not saved.
        """
        if event.body.strip().split() != ["!config", "entries", "grouped"]:
            return False
        refusal = await self._refuse_entries(room, "grouped", event.sender)
        if not refusal:
            return False
        await self._send(room.room_id, refusal, event.event_id)
        return True

    async def _refuse_entries(self, room, value: str, sender: str) -> str | None:
        """The refusal text for a room with two or more people and no topic, else None."""
        if value != "grouped" or self._rooms.count_humans(room) == 1:
            return None
        if await self._rooms.topic_binding(room, sender) is not None:
            return None
        return self.t("entries_refused")

    async def _holds_topics(self, room, event, ctx) -> bool:
        """Whether the room can group, and does or still has a group waiting.

        It can in a topic room or a person's own room. A waiting group
        stays open so that "--" closes it.
        """
        if self._rooms.is_documents_room(ctx):
            return False
        if not (self.room_option(ctx, "entries") == "grouped"
                or self._topics.has_waiting(room.room_id)):
            return False
        return (self._rooms.count_humans(room) == 1
                or await self._rooms.topic_binding(room, event.sender) is not None)

    async def room_entries(self, room_id: str) -> str:
        """The room's `entries` mode, `single` when none is stored."""
        return (await self.get_room_config(room_id)).get("entries", "single")

    async def _room_groups(self, room_id: str) -> bool:
        """Whether `room_id` has `!config entries grouped`, read from the server.

        A room holds a message only after `entries` was set, so a config
        without the key means the read failed (`get_room_config` answers {}).
        The room then counts as grouped, and a failed read files no
        half-written entry.
        """
        config = await self.get_room_config(room_id)
        return config.get("entries", "grouped") == "grouped"

    async def _keep_text(self, room, event, query: str, ctx) -> None:
        """Keep a paste or a voice memo as a note.

        `_route_content` sends a text here when a scan is open, the words
        were spoken, or the message looks like a paste and the room has one
        human. With more humans the room is a conversation, so only 📌
        keeps a text. A voice memo is deliberate, like an upload, so it
        passes in any room.
        """
        await self._captures.capture_held(_held_text(event, query), ctx=ctx, room_id=room.room_id)

    async def _on_reaction(self, room, event) -> None:
        """Hand a person's reaction to the handler for its emoji.

        Reactions from bots, and any in the memories room, are ignored. The
        handler gets the reacted message, fetched once. Repeats are the
        handler's concern.
        """
        if event.sender == self.user_id or self.is_bot_user(event.sender):
            return
        if self._diary.is_room(self._room_context(room)):
            return
        emoji = self.normalize_emoji(getattr(event, "key", ""))
        handler = self._reactions.handlers().get(emoji)
        if handler is None:
            return
        target_id = getattr(event, "reacts_to", None)
        if not target_id:
            return
        # The collector files a held message with its group, so 📌 or 🔁
        # would file it a second time.
        if self._topics.holds(room.room_id, target_id):
            return
        try:
            resp = await self.client.room_get_event(room.room_id, target_id)
        except Exception as e:
            logger.debug("[archivist] reaction target fetch failed: {}", e)
            return
        target = getattr(resp, "event", None)
        if target is None:
            return
        await handler(room, event, target, target_id)
