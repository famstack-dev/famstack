"""Mail bot — fetches email and posts it into the bound Matrix room.

A *core ingestion capability*, not a stacklet: email is another inbound
channel, like the Matrix interface itself, so it lives beside the framework
rather than as its own service. Credential note: this bot holds IMAP creds, so
long-term it should run in an egress-scoped container; the class is identical
wherever it runs, and isolation is a security-hardening step (gated by the
email security review), not a code change.

It is a thin transport adapter. It does NOT classify or write the vault. For
each new message it posts a *twofold source message* (see
`MicroBot.post_source_message`): a human-readable body plus a
`dev.famstack.source` block carrying the verbatim text and per-message fields.
The archivist then files it from the room exactly as it files a pasted URL —
one capture path, no duplicated pipeline.

Two pieces of state, persisted so restarts stay idempotent:
  - seen Message-IDs — new-mail detection (ADR-010 dedup).
  - thread_root -> Matrix root event id — so an email conversation folds onto
    one Matrix thread (every reply posted under its root).

Config comes from the environment (rendered from `stack.toml [mail]`; passwords
from the secret store), never from chat — a credential must not transit Matrix.
"""

from __future__ import annotations

import asyncio
import json
import os

from loguru import logger

from email_reply_parser import EmailReplyParser

from stack.bot import MessageTooLarge, MicroBot, cut_to_size, message_size
from stack.email_message import TOO_LONG, defang_links, opening, skipped_email
from stack.mail_fetcher import (
    MAX_MAIL_BYTES,
    FolderCursor,
    MailAccount,
    MailFetcher,
    account_from_entry,
)
from stack.matrix.html import matrix_html

# How much of a mail's text one message carries, in bytes as `cut_to_size`
# counts them. An encrypted room leaves about 47,000 of an event's 65,536
# bytes. The card also carries the subject and the sender, up to 15,000 bytes.
_CARD_TEXT_BYTES = 30_000
# How many characters of a mail the thread shows. The rest is on the card,
# because a long mail would bury the other messages of the room.
_PREVIEW_CHARS = 1_500
# The message in the thread holds its text twice, as markdown and as HTML. The
# HTML of a wide table can be many times longer than its text. The limit is for
# both together and leaves room for the reference to the thread.
_THREAD_MESSAGE_BYTES = 45_000


# ── The bot's words ───────────────────────────────────────────────────────

# What the bot says in a room, by the stack's language (`LANGUAGE`, from
# `[core] language`); English for any other language. An email's own
# subject, sender and text are posted as they came.
_WORDS = {
    "en": {
        "intro": "mail bot here. I'll deliver new email into this room:",
        "mailbox": "- **{user}**, folder `{folder}`{since} (checked every {seconds}s)",
        "since": ", from {date}",
        "no_mailbox": ("mail bot here, but no mailbox in `stack.toml [mail]` routes "
                       "to this room yet, so I won't deliver anything. Add this "
                       "room's id to a `[[mail.accounts]]` entry and restart."),
        "no_subject": "(no subject)",
        "unknown_sender": "unknown sender",
        "from": "**From** {sender}",
        "date": "**Date** {date}",
        "attachment": "📎 1 attachment",
        "attachments": "📎 {count} attachments",
        "received": " of {date}",
        "unreadable": ("📭 I skipped one email{received} in the mailbox **{user}**, because "
                       "I cannot read its format. You find it in your email app."),
        "too_large": ("📭 I skipped one email{received} in the mailbox **{user}**, because "
                      "it is larger than {limit} MB. You find it in your email app."),
        "too_long": ("📭 I skipped one email{received} in the mailbox **{user}**, because "
                     "it does not fit into a chat message. You find it in your email app."),
        "on_the_card": "✂️ Whole email on the card",
        "cut": "✂️ Long text, cut here. You find the whole email in your email app.",
    },
    "de": {
        "intro": "Hier ist der Mail-Bot. Neue E-Mails stelle ich in diesen Raum:",
        "mailbox": "- **{user}**, Ordner `{folder}`{since} (Abruf alle {seconds} s)",
        "since": ", ab {date}",
        "no_mailbox": ("Hier ist der Mail-Bot. In `stack.toml [mail]` ist noch kein Postfach "
                       "mit diesem Raum verbunden, also kommt hier nichts an. Trag die ID "
                       "dieses Raums in einen `[[mail.accounts]]`-Eintrag ein und starte neu."),
        "no_subject": "(kein Betreff)",
        "unknown_sender": "unbekannter Absender",
        "from": "**Von** {sender}",
        "date": "**Datum** {date}",
        "attachment": "📎 1 Anhang",
        "attachments": "📎 {count} Anhänge",
        "received": " vom {date}",
        "unreadable": ("📭 Eine E-Mail{received} im Postfach **{user}** habe ich ausgelassen, "
                       "weil ich ihr Format nicht lesen kann. Du findest sie in deiner Mail-App."),
        "too_large": ("📭 Eine E-Mail{received} im Postfach **{user}** habe ich ausgelassen, "
                      "weil sie größer als {limit} MB ist. Du findest sie in deiner Mail-App."),
        "too_long": ("📭 Eine E-Mail{received} im Postfach **{user}** habe ich ausgelassen, "
                     "weil sie nicht in eine Chat-Nachricht passt. Du findest sie in deiner Mail-App."),
        "on_the_card": "✂️ Ganze E-Mail auf der Karte",
        "cut": "✂️ Langer Text, hier gekürzt. Du findest die ganze E-Mail in deiner Mail-App.",
    },
}


def _attachment_msgtype(content_type: str) -> str:
    """Matrix msgtype for an attachment's MIME type.

    The archivist files m.image/m.audio/m.file; everything that isn't an
    image or audio clip (PDFs, docs, spreadsheets) rides as a generic m.file.
    """
    ct = (content_type or "").lower()
    if ct.startswith("image/"):
        return "m.image"
    if ct.startswith("audio/"):
        return "m.audio"
    return "m.file"


class MailBot(MicroBot):
    name = "mail-bot"

    def __init__(self, *, homeserver, user_id, password, session_dir, **config):
        super().__init__(homeserver, user_id, password, session_dir, **config)
        self._interval = int(os.environ.get("MAIL_POLL_INTERVAL", "120"))
        # Drop automated/marketing mail before the room (default on). From
        # stack.toml [mail] filter_noise via MAIL_FILTER_NOISE.
        self._filter_noise = os.environ.get("MAIL_FILTER_NOISE", "true").lower() != "false"
        # [(MailAccount, room_id), ...] — one entry per configured mailbox.
        self._accounts = self._load_accounts()
        self._state_file = self._session_dir / f"{self.name}-mail-state.json"
        self._seen, self._threads, self._cursors = self._load_state()
        self._poll_task: asyncio.Task | None = None
        # Indirection so tests inject a fake fetcher; production builds a real
        # read-only IMAP fetcher per account.
        self._fetcher_factory = MailFetcher

    # ── Config (from env, rendered from stack.toml [mail]) ────────────────

    def _load_accounts(self) -> list[tuple[MailAccount, str]]:
        raw = os.environ.get("MAIL_ACCOUNTS_JSON", "").strip()
        if not raw:
            return []
        try:
            entries = json.loads(raw)
        except json.JSONDecodeError as e:
            logger.warning("[mail-bot] bad MAIL_ACCOUNTS_JSON: {}", e)
            return []
        out: list[tuple[MailAccount, str]] = []
        for entry in entries if isinstance(entries, list) else []:
            acc, room = self._account_from_entry(entry)
            if acc and room:
                out.append((acc, room))
        return out

    def _account_from_entry(self, entry: dict):
        """One `[[mail.accounts]]` entry -> (MailAccount, room_id).

        Connection details are parsed by the shared `account_from_entry`
        (the same parser `stack core mail` uses); the bot adds the `room`
        binding. A missing connection field/password or no room -> the account
        is skipped with a warning rather than crashing the bot.
        """
        account = account_from_entry(entry)
        room = entry.get("room")
        if account is None or not room:
            logger.warning(
                "[mail-bot] skipping incomplete mail account (need name, "
                "imap_host, imap_user, password, room): {}",
                {k: entry.get(k) for k in ("name", "imap_host", "imap_user", "room")},
            )
            return (None, None)
        return (account, room)

    # ── Lifecycle ────────────────────────────────────────────────────────

    def register_callbacks(self, client) -> None:
        """Start the IMAP poll loop — once per launch.

        Deliberately here and not in `on_first_sync`: that hook is gated by a
        `.welcomed` marker to fire once *ever* (for one-time welcomes), so a
        poller started there silently stops running after the first restart.
        `register_callbacks` runs on every launch, inside `start()`'s event
        loop, so the background task comes back with the bot.

        v1 registers no message handlers (post-only); the config conversation
        lands later, and credentials never come through chat.
        """
        if not self._accounts:
            logger.info("[mail-bot] no accounts configured; idle")
            return
        if self._poll_task is None:
            logger.info(
                "[mail-bot] polling {} account(s) every {}s",
                len(self._accounts), self._interval,
            )
            self._poll_task = asyncio.create_task(self._poll_loop())

    async def on_room_joined(self, room_id: str) -> None:
        """Introduce the bot and name the mailbox that feeds this room.

        Self-explaining UX: when invited, the bot states what it will deliver
        here so the family isn't left guessing which inbox is wired up. Bound
        mailboxes (from stack.toml [mail]) that route to this room are named
        with their folder; if none route here, it says so plainly.
        """
        words = self._words()
        matches = [acc for acc, room in self._accounts if room == room_id]
        if matches:
            lines = [words["intro"]]
            for acc in matches:
                since = words["since"].format(date=acc.since) if acc.since else ""
                lines.append(words["mailbox"].format(
                    user=acc.user, folder=acc.folder, since=since, seconds=self._interval))
            await self._send(room_id, "\n".join(lines))
        else:
            await self._send(room_id, words["no_mailbox"])

    def _words(self) -> dict[str, str]:
        """The bot's texts in the stack's language (`_WORDS`)."""
        return _WORDS.get(self.language, _WORDS["en"])

    async def _poll_loop(self) -> None:
        while self._running:
            try:
                await self._poll_once()
            except Exception as e:
                logger.warning("[mail-bot] poll cycle failed: {}", e)
            await asyncio.sleep(self._interval)

    async def _poll_once(self) -> None:
        for account, room_id in self._accounts:
            await self._poll_account(account, room_id)

    async def _poll_account(self, account: MailAccount, room_id: str) -> None:
        """Fetch new mail for one account and post each message to its room.

        Blocking IMAP runs in a thread (like the git mirror). The fetcher only
        downloads UIDs above this folder's watermark and advances it to the
        folder's highest UID. Messages are posted oldest-UID-first so a thread's
        root is in place before its replies. On the first post failure the
        watermark is rolled back below that message and the loop stops, so the
        failure and everything after it is re-fetched next poll (no silent
        drop); the Message-ID seen set dedups anything already delivered.
        A skipped mail is told to the room in the same order and under the same
        rule, so its line neither gets lost nor repeats when a later mail fails.
        """
        cursor = self._cursors.setdefault(account.name, FolderCursor())
        fetcher = self._fetcher_factory(account)
        new = await asyncio.to_thread(fetcher.fetch_new, set(self._seen), cursor)
        if not new:
            self._save_state()  # the watermark may have advanced past dedups
            return
        new.sort(key=lambda p: (p.uid if p.uid is not None else 0, p.date or ""))
        for parsed in new:
            # Drop automated/bulk/marketing mail before it reaches the room —
            # a family brain has no use for newsletters and noreply notices.
            # Mark it seen so it isn't re-evaluated; the watermark already
            # advanced past it, so this is just belt-and-suspenders.
            if self._filter_noise and parsed.noise:
                if parsed.message_id:
                    self._seen.add(parsed.message_id)
                logger.info("[mail-bot] skipping noise (bulk/automated): {!r}",
                            parsed.subject or "(no subject)")
                continue
            deliver = self._report_skipped if parsed.skipped else self._post
            if not await deliver(parsed, room_id, account):
                logger.warning("[mail-bot] the room did not take a mail; "
                               "trying again at the next poll")
                if parsed.uid is not None:
                    cursor.last_uid = min(cursor.last_uid, parsed.uid - 1)
                break
        self._save_state()

    async def _report_skipped(self, parsed, room_id: str, account: MailAccount) -> bool:
        """Tell the room about a skipped mail; True once the line arrived.

        The line names the mailbox and the day of the mail.
        It never quotes the mail, because its text comes from outside.
        """
        words = self._words()
        received = words["received"].format(date=parsed.date) if parsed.date else ""
        text = words[parsed.skipped].format(
            received=received, user=account.user, limit=MAX_MAIL_BYTES // (1024 * 1024))
        try:
            answer = await self._room_send(room_id, {
                "msgtype": "m.text",
                "body": text,
                "format": "org.matrix.custom.html",
                "formatted_body": matrix_html(text),
            })
        except Exception as e:
            logger.warning("[mail-bot] could not report a skipped mail: {}", e)
            return False
        return getattr(answer, "event_id", None) is not None

    async def _post(self, parsed, room_id: str, account: MailAccount) -> bool:
        """Post one message; True on success, False if the send failed.

        A False return tells the caller to hold the watermark so the message is
        retried; the archivist's mid: marker keeps a retried double-post from
        duplicating the vault section. A card the chat refuses for its size is
        reported as a skipped mail, because each retry would fail the same way
        and hold back every later mail.
        """
        root = self._threads.get(parsed.thread_root) if parsed.thread_root else None
        # The timeline entry is a compact card; it carries the verbatim
        # raw_content for the archivist, so the visible card stays scannable.
        text = self._raw_content(parsed)
        filed = self._filed_text(text)
        card = self._card(parsed)
        if filed != text:
            card += f"\n>\n> {self._words()['cut']}"
        try:
            event_id = await self.post_source_message(
                room_id,
                body=card,
                source="email",
                raw_content=filed,
                fields=self._source_fields(parsed, account),
                thread_root_event_id=root,
            )
        except MessageTooLarge as e:
            logger.warning("[mail-bot] UID {} skipped: {}", parsed.uid, e)
            skipped = skipped_email(TOO_LONG, uid=parsed.uid, date=parsed.date)
            return await self._report_skipped(skipped, room_id, account)
        if event_id is None:
            return False
        if parsed.thread_root and parsed.thread_root not in self._threads:
            self._threads[parsed.thread_root] = event_id
        if parsed.message_id:
            self._seen.add(parsed.message_id)
        try:
            await self._post_thread(parsed, room_id, root or event_id, source_event=event_id)
        except Exception as e:
            # The card is in the room, and a retry would post it again. The
            # error must not end the loop either: the mails after this one
            # are below the watermark and would be lost.
            logger.warning("[mail-bot] the thread under a mail is incomplete: {}", e)
        return True

    async def _post_thread(
        self, parsed, room_id: str, thread_parent: str, *, source_event: str,
    ) -> None:
        """Post the text and the attachments under the mail's card."""
        # The text is the first item in the thread. It is a plain message with
        # no source block, because the archivist files from the card's
        # raw_content. line_breaks keeps the email's own newlines in markdown.
        body = self._thread_text(parsed)
        if body:
            await self._send(room_id, body, thread_root_event_id=thread_parent,
                             line_breaks=True)
        await self._post_attachments(parsed, room_id, thread_parent,
                                     source_event=source_event)

    async def _post_attachments(
        self, parsed, room_id: str, thread_parent: str, *, source_event: str,
    ) -> None:
        """Post the email's attachments as Matrix files under its thread.

        Each lands as an `m.file`/`m.image` the archivist files through its
        existing binary-capture path (vault summary/text extraction). The
        subject rides as the caption so the capture has context. Best-effort:
        a failed upload is logged, not retried — the text message is already
        recorded as seen, and retrying would re-post it.
        """
        # Mark each file as a bot-posted email attachment so the archivist
        # files it on behalf of the source (no bot-as-person) with email
        # provenance, instead of attributing it to the mail bot. `source_event`
        # is the generic back-reference to this email's source card, so a
        # consumer can regroup an email's attachments without parsing our
        # email-specific fields (message_id et al.).
        marker = {self.ATTACHMENT_KEY: {
            "source": "email",
            "source_event": source_event,
            "from": parsed.from_addr or "",
            "subject": parsed.subject or "",
            "message_id": parsed.message_id or "",
            "thread_root": parsed.thread_root or "",
        }}
        for att in parsed.attachments:
            ev = await self.send_file(
                room_id,
                data=att.data,
                filename=att.filename,
                mimetype=att.content_type,
                msgtype=_attachment_msgtype(att.content_type),
                caption=parsed.subject or None,
                thread_root_event_id=thread_parent,
                metadata=marker,
            )
            if ev is None:
                logger.warning(
                    "[mail-bot] attachment '{}' ({}) failed to post",
                    att.filename, att.content_type,
                )

    # ── Rendering ────────────────────────────────────────────────────────

    def _card(self, p) -> str:
        """The timeline card: subject, sender, date, attachment count.

        The scannable inbox-row view. The text rides as a threaded reply
        (see `_post`) so the timeline stays clean; the archivist files from the
        card's machine `raw_content`, not this visible text, so trimming it to
        a card is free.
        """
        words = self._words()
        subject = p.subject or words["no_subject"]
        sender = p.from_name or p.from_addr or words["unknown_sender"]
        if p.from_name and p.from_addr:
            sender = f"{p.from_name} ({p.from_addr})"
        meta = [words["from"].format(sender=sender)]
        if p.date:
            meta.append(words["date"].format(date=p.date))
        if p.attachments:
            n = len(p.attachments)
            meta.append(words["attachment"] if n == 1 else words["attachments"].format(count=n))
        return f"📧 **{subject}**\n\n> " + " · ".join(meta)

    def _thread_text(self, p) -> str:
        """The email body for the threaded reply: the whole text of a short
        mail, or the start of a long one and a line that names the whole text.

        Links are defanged, so a phishing URL shows as plain, non-clickable
        text. `_post` sends it with `line_breaks`, so the email's own newlines
        survive markdown. The mail bot cannot link the card, because the card
        exists only after the archivist filed it. The archivist's reply in the
        same thread carries that link.
        """
        raw = self._raw_content(p)
        text = defang_links(raw.strip())
        # The card of a very long mail is cut too. Only the mailbox then holds
        # the whole text.
        filed_whole = self._filed_text(raw) == raw
        line = self._words()["on_the_card" if filed_whole else "cut"]
        limit = _PREVIEW_CHARS
        while True:
            start = opening(text, limit)
            shown = text if start == text else f"{start}\n\n{line}"
            html = matrix_html(shown, line_breaks=True)
            if message_size(shown) + message_size(html) <= _THREAD_MESSAGE_BYTES:
                return shown
            limit = limit * 3 // 4

    def _filed_text(self, text: str) -> str:
        """`text`, or its start and a last line that says it is cut.

        The filed text needs the line too. Without it, the stored card of a
        long mail would look complete.
        """
        start = cut_to_size(text, _CARD_TEXT_BYTES)
        return text if start == text else f"{start}\n\n{self._words()['cut']}"

    def _raw_content(self, p) -> str:
        """The reproducibility anchor: this message's own text.

        Quoted history is dropped (the Matrix thread already holds the prior
        messages, so re-quoting would duplicate the conversation in every
        section).
        """
        return self._strip_reply(p.body)

    @staticmethod
    def _strip_reply(body: str) -> str:
        """Just this message's text — quoted history and signature removed.

        `email-reply-parser` extracts the latest reply across the common
        client quoting styles. Falls back to the full body when parsing
        yields nothing (a quote-only message, an unrecognised format) so the
        bot never posts an empty message.
        """
        if not body:
            return ""
        try:
            reply = EmailReplyParser.parse_reply(body)
        except Exception:
            return body
        return reply.strip() or body

    @staticmethod
    def _source_fields(p, account: MailAccount) -> dict:
        fields: dict = {}
        if p.from_addr:
            fields["from"] = p.from_addr
        # The archivist keeps the sender's name on the email's card, and
        # reads the email only from this event.
        if p.from_name:
            fields["from_name"] = p.from_name
        if p.subject:
            fields["subject"] = p.subject
        if p.message_id:
            fields["message_id"] = p.message_id
        if p.thread_root:
            fields["thread_root"] = p.thread_root
        if p.date:
            fields["captured_at"] = p.date
        # Provenance: which mailbox + folder this arrived in, so the
        # archivist can tag it (filter "all work mail", "everything in
        # Schule").
        if account.name:
            fields["account"] = account.name
        if account.folder:
            fields["folder"] = account.folder
        return fields

    # ── State (seen Message-IDs + thread roots) ──────────────────────────

    def _load_state(
        self,
    ) -> tuple[set[str], dict[str, str], dict[str, FolderCursor]]:
        if not self._state_file.exists():
            return (set(), {}, {})
        try:
            data = json.loads(self._state_file.read_text())
            cursors = {
                name: FolderCursor(
                    uidvalidity=c.get("uidvalidity"),
                    last_uid=int(c.get("last_uid") or 0),
                    since=c.get("since"),
                )
                for name, c in (data.get("cursors") or {}).items()
            }
            return (
                set(data.get("seen") or []),
                dict(data.get("threads") or {}),
                cursors,
            )
        except (json.JSONDecodeError, OSError, AttributeError, TypeError) as e:
            logger.warning("[mail-bot] bad state file ({}), starting empty", e)
            return (set(), {}, {})

    def _save_state(self) -> None:
        self._session_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._state_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "seen": sorted(self._seen),
            "threads": self._threads,
            "cursors": {
                name: {
                    "uidvalidity": c.uidvalidity,
                    "last_uid": c.last_uid,
                    "since": c.since,
                }
                for name, c in self._cursors.items()
            },
        }))
        tmp.replace(self._state_file)
