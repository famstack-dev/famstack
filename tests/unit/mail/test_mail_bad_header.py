"""A mail that cannot be read never stops the mails around it.

The first half drives `MailFetcher.fetch_new` against a made-up IMAP folder
on localhost. The second half polls the same folder with the mail bot and
looks at what reaches the room.
"""

from __future__ import annotations

import imaplib
import json
from types import SimpleNamespace

import pytest
from loguru import logger

from stack.mail_fetcher import MAX_MAIL_BYTES, FolderCursor, MailAccount, MailFetcher
from tests.unit.mail.imap_folder import ImapFolder, mail

ROOM = "!kitchen:springfield.example"

FIRST = mail(subject="First", message_id="<first@springfield.example>")
LAST = mail(subject="Last", message_id="<last@springfield.example>")
# An encoded line break in the sender's name. Python's parser refuses it.
BROKEN = mail(sender="=?utf-8?q?Bart=0D=0ASecret?= <bart@springfield.example>",
              subject="Broken", message_id="<broken@springfield.example>")


def _fetch(folder: ImapFolder, cursor: FolderCursor):
    with folder.served() as port:
        account = MailAccount(host="127.0.0.1", port=port, user="homer", password="x", ssl=False)
        return MailFetcher(account).fetch_new(set(), cursor)


# ── The fetcher ──────────────────────────────────────────────────────────

def test_the_mails_around_an_unreadable_one_are_read():
    """Given a mail with a line break in its From between two good mails.
    When the folder is fetched, then both good mails are read. The bad one is
    returned as skipped, with its UID and date. The watermark passes all three."""
    cursor = FolderCursor()

    mails = _fetch(ImapFolder({1: FIRST, 2: BROKEN, 3: LAST}), cursor)

    assert [(m.uid, m.subject, m.skipped) for m in mails] == [
        (1, "First", None), (2, None, "unreadable"), (3, "Last", None)]
    assert mails[1].date == "2026-03-15"
    assert cursor.last_uid == 3


def test_an_oversize_mail_is_skipped_without_a_download():
    """Given a mail over the ceiling by the server's own word, then it is
    skipped before the download. The mail after it is read."""
    folder = ImapFolder({1: FIRST, 2: LAST})
    folder.sizes[1] = MAX_MAIL_BYTES + 1

    mails = _fetch(folder, FolderCursor())

    assert [(m.uid, m.skipped) for m in mails] == [(1, "too_large"), (2, None)]
    assert folder.downloaded == [2]


def test_a_mail_at_the_ceiling_is_read():
    """Given a mail exactly at the ceiling, then it is read."""
    folder = ImapFolder({1: FIRST})
    folder.sizes[1] = MAX_MAIL_BYTES

    assert [m.skipped for m in _fetch(folder, FolderCursor())] == [None]


def test_a_broken_connection_leaves_the_watermark():
    """Given the connection breaks at the second mail, then the poll fails.
    The watermark stays, and the next poll reads both mails."""
    folder = ImapFolder({4: FIRST, 5: LAST})
    folder.breaks_at = {5}
    cursor = FolderCursor(uidvalidity=7, last_uid=3)

    with pytest.raises((imaplib.IMAP4.error, OSError)):
        _fetch(folder, cursor)
    assert cursor.last_uid == 3

    folder.breaks_at = set()
    assert [m.uid for m in _fetch(folder, cursor)] == [4, 5]


def test_the_watermark_stops_below_a_mail_the_server_refuses():
    """Given the server refuses the second of three mails, then the first is
    read and the watermark stays below the second. The next poll reads the
    other two, and none twice."""
    folder = ImapFolder({1: FIRST, 2: mail(), 3: LAST})
    folder.refused = {2}
    cursor = FolderCursor()

    assert [m.uid for m in _fetch(folder, cursor)] == [1]
    assert cursor.last_uid == 1

    folder.refused = set()
    assert [m.uid for m in _fetch(folder, cursor)] == [2, 3]


def test_a_mail_deleted_after_the_search_is_passed():
    """Given a mail deleted between the search and the fetch, then the others
    are read. Nothing is reported, and the watermark passes it."""
    folder = ImapFolder({1: FIRST, 2: mail(), 3: LAST})
    folder.gone = {2}
    cursor = FolderCursor()

    assert [(m.uid, m.skipped) for m in _fetch(folder, cursor)] == [(1, None), (3, None)]
    assert cursor.last_uid == 3


@pytest.mark.parametrize("sender, name, address", [
    ("Homer <homer@springfield.example>, Marge <marge@springfield.example>",
     "Homer", "homer@springfield.example"),
    ("Simpson, Homer <homer@springfield.example>", "Homer", "homer@springfield.example"),
    ("=?utf-8?q?Homer=09_Simpson?= <homer@springfield.example>",
     "Homer Simpson", "homer@springfield.example"),
    ("", None, None),
])
def test_the_sender_is_the_first_address_on_one_line(sender, name, address):
    """Given a From header that is unusual but valid enough to read, then the
    first address and its name are read."""
    [read] = _fetch(ImapFolder({1: mail(sender=sender)}), FolderCursor())

    assert (read.from_name, read.from_addr) == (name, address)


def test_a_subject_is_one_line():
    """Given an encoded line break in the subject, then the subject is one
    line. The room's card shows it as a heading."""
    [read] = _fetch(ImapFolder({1: mail(subject="=?utf-8?q?Lunch=0D=0A_=23_menu?=")}),
                    FolderCursor())

    assert read.subject == "Lunch # menu"


def test_text_the_chat_cannot_carry_is_replaced():
    """Given a body that decodes to half a character, then the text read is
    valid UTF-8. No chat message can carry it otherwise."""
    [read] = _fetch(ImapFolder({1: mail(body="Hello +2AA- Marge", charset="utf-7")}),
                    FolderCursor())

    assert read.body.encode("utf-8").startswith(b"Hello ")
    assert read.body.endswith("Marge")


# ── The room ─────────────────────────────────────────────────────────────

class _Homeserver:
    """The bot's Matrix client at its edge. It keeps each accepted message and
    refuses, as nio does, by an answer without an event id. `raises_on` is a
    text whose send breaks the connection. As Matrix does, it refuses an event
    over 65,536 bytes. In an `encrypted` room that counts the event as base64
    of the JSON that nio writes, which escapes each character beyond ASCII."""

    MAX_EVENT_BYTES = 65_536

    def __init__(self):
        self.sent: list[dict] = []
        self.encrypted = False
        self.refuses: str | None = None
        self.raises_on: str | None = None

    async def room_send(self, room_id, message_type, content, **_):
        body = content.get("body", "")
        if self.raises_on and self.raises_on in body:
            raise OSError("connection lost")
        if self.refuses and self.refuses in body:
            return SimpleNamespace(message="refused")
        if self._event_bytes(content) > self.MAX_EVENT_BYTES:
            return SimpleNamespace(message="event too large", status_code="M_TOO_LARGE")
        self.sent.append(content)
        return SimpleNamespace(event_id=f"${len(self.sent)}")

    def _event_bytes(self, content: dict) -> int:
        if self.encrypted:
            return len(json.dumps(content)) * 4 // 3
        return len(json.dumps(content, ensure_ascii=False).encode())

    @property
    def cards(self) -> list[str]:
        """The subjects of the mails delivered."""
        return [c["dev.famstack.source"]["subject"] for c in self.sent
                if "dev.famstack.source" in c]

    @property
    def threaded(self) -> list[str]:
        """The full texts posted under the cards."""
        return [c["body"] for c in self.sent
                if "dev.famstack.source" not in c and "m.relates_to" in c]

    @property
    def notes(self) -> list[str]:
        """The room lines that are neither a mail's card nor in its thread."""
        return [c["body"] for c in self.sent
                if "dev.famstack.source" not in c and "m.relates_to" not in c]


@pytest.fixture
def polled(tmp_path, monkeypatch):
    """`polled(folder)`: a mail bot on that folder, its homeserver, and `poll()`."""
    from stacklets.core.bot.mail import MailBot

    with_folder = []

    def start(folder: ImapFolder):
        served = folder.served()
        port = served.__enter__()
        with_folder.append(served)
        monkeypatch.setenv("MAIL_ACCOUNTS_JSON", json.dumps([{
            "name": "family", "imap_host": "127.0.0.1", "imap_port": port, "ssl": "false",
            "imap_user": "homer@springfield.example", "imap_password": "x", "room": ROOM}]))
        bot = MailBot(homeserver="http://hs", user_id="@mail-bot:springfield.example",
                      password="x", session_dir=str(tmp_path))
        bot._client = _Homeserver()
        return bot, bot._client

    yield start
    for served in with_folder:
        served.__exit__(None, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "de"])
async def test_the_room_hears_once_about_a_skipped_mail(polled, monkeypatch, language):
    """Given an unreadable mail between two good ones and two polls,
    then both good mails arrive once. One line names the mailbox and
    the date. It holds no text of the unreadable mail."""
    monkeypatch.setenv("LANGUAGE", language)
    bot, room = polled(ImapFolder({1: FIRST, 2: BROKEN, 3: LAST}))

    await bot._poll_once()
    await bot._poll_once()

    assert room.cards == ["First", "Last"]
    [note] = room.notes
    assert "homer@springfield.example" in note and "2026-03-15" in note
    assert "Bart" not in note and "Secret" not in note and "Broken" not in note


@pytest.mark.asyncio
async def test_the_room_hears_when_every_new_mail_was_skipped(polled):
    """Given a folder with only an oversize mail, then the room still hears."""
    folder = ImapFolder({1: FIRST})
    folder.sizes[1] = MAX_MAIL_BYTES + 1
    bot, room = polled(folder)

    await bot._poll_once()

    assert (len(room.cards), len(room.notes)) == (0, 1)


@pytest.mark.asyncio
async def test_a_note_that_did_not_arrive_is_sent_again(polled):
    """Given the connection to the chat breaks at the note, then the mail
    after it waits. The next poll sends the note and that mail, once each."""
    bot, room = polled(ImapFolder({1: FIRST, 2: BROKEN, 3: LAST}))
    room.raises_on = "homer@springfield.example"

    await bot._poll_once()
    assert (room.cards, room.notes) == (["First"], [])

    room.raises_on = None
    await bot._poll_once()
    assert room.cards == ["First", "Last"] and len(room.notes) == 1


@pytest.mark.asyncio
async def test_a_retried_mail_does_not_repeat_the_note(polled):
    """Given the homeserver refuses the mail after a skipped one, then the
    retry delivers that mail and does not repeat the note."""
    bot, room = polled(ImapFolder({1: BROKEN, 2: LAST}))
    room.refuses = "Last"

    await bot._poll_once()
    room.refuses = None
    await bot._poll_once()

    assert room.cards == ["Last"] and len(room.notes) == 1


@pytest.mark.asyncio
async def test_a_lost_thread_reply_does_not_lose_the_next_mail(polled):
    """Given the connection breaks at the full text under the first card,
    then the mail after it is still delivered."""
    bot, room = polled(ImapFolder({
        1: mail(subject="First", message_id="<first@springfield.example>", body="Only here."),
        2: LAST}))
    room.raises_on = "Only here."

    await bot._poll_once()

    assert room.cards == ["First", "Last"]


# ── A mail longer than a chat message ────────────────────────────────────

LONG = "<long@springfield.example>"


@pytest.mark.asyncio
@pytest.mark.parametrize("encrypted", [False, True])
@pytest.mark.parametrize("long_mail", [
    mail(message_id=LONG, body="See you on Friday.\r\n" * 3800),
    mail(message_id=LONG, body="Grüße aus Köln 🎉 " * 4000),
    mail(message_id=LONG, subject="s" * 70_000),
    mail(message_id=LONG, sender=f"{'n' * 70_000} <marge@springfield.example>"),
    mail(message_id=LONG, subject="🎉" * 9_000, body="🎉" * 20_000,
         sender=f"{'🎉' * 9_000} <marge@springfield.example>"),
    mail(message_id=LONG, body="ok\r\n" * 9000),
    mail(message_id=LONG, body="- milk\r\n" * 3000),
    mail(message_id=LONG, body="<a>&</a> " * 4000),
], ids=["text", "text beyond ASCII", "subject", "sender", "all three",
        "short lines", "bullets", "tags"])
async def test_a_long_mail_arrives_and_so_does_the_next(polled, long_mail, encrypted):
    """Given a mail with more text than one chat message holds. When the folder
    is polled twice, then the mail and its thread arrive once. The mail after
    it arrives too."""
    bot, room = polled(ImapFolder({1: long_mail, 2: LAST}))
    room.encrypted = encrypted

    await bot._poll_once()
    await bot._poll_once()

    assert len(room.cards) == 2 and room.cards[1] == "Last"
    assert len(room.threaded) == 2
    assert room.notes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "de"])
async def test_a_cut_text_is_marked_as_cut(polled, monkeypatch, language):
    """Given a long mail, then the card and its thread both say that the text
    is cut. The filed text is the start of the mail, unchanged, and ends with
    the same line. A reader of the stored card then knows that text is missing."""
    from stacklets.core.bot.mail import _WORDS

    monkeypatch.setenv("LANGUAGE", language)
    text = " ".join(f"word{n}" for n in range(10_000))
    bot, room = polled(ImapFolder({1: mail(body=text)}))

    await bot._poll_once()

    card, thread = room.sent
    filed = card["dev.famstack.source"]["raw_content"]
    start, _, last_line = filed.rpartition("\n\n")
    assert last_line == _WORDS[language]["cut"]
    assert text.startswith(start) and len(start) > 20_000
    assert _WORDS[language]["cut"] in card["body"]
    assert _WORDS[language]["cut"] in thread["body"]


@pytest.mark.asyncio
async def test_a_text_cut_only_in_the_thread_is_marked_there(polled):
    """Given a list whose HTML is much longer than its text. Then the whole
    text is filed. The thread shows its start and says that it is cut."""
    from stacklets.core.bot.mail import _WORDS

    text = "\r\n".join(["- milk"] * 2000)
    bot, room = polled(ImapFolder({1: mail(body=text)}))

    await bot._poll_once()

    card, thread = room.sent
    assert card["dev.famstack.source"]["raw_content"].splitlines() == text.splitlines()
    start, _, last_line = thread["body"].rpartition("\n\n")
    assert last_line == _WORDS["en"]["cut"]
    assert start.startswith("- milk\n- milk")


@pytest.mark.asyncio
async def test_a_refused_thread_text_is_logged(polled):
    """Given the homeserver refuses the text under a card, then the log says
    so. The mail after it is still delivered."""
    bot, room = polled(ImapFolder({1: mail(body="Only here."), 2: LAST}))
    room.refuses = "Only here."
    warnings: list[str] = []
    sink = logger.add(warnings.append, level="WARNING")
    try:
        await bot._poll_once()
    finally:
        logger.remove(sink)

    assert len(room.cards) == 2
    assert any("refused" in line for line in warnings)


@pytest.mark.asyncio
async def test_an_ordinary_mail_is_not_cut(polled):
    """Given an ordinary mail, then its whole text arrives without a mark."""
    from stacklets.core.bot.mail import _WORDS

    bot, room = polled(ImapFolder({1: mail(body="See you on Friday.")}))

    await bot._poll_once()

    card, thread = room.sent
    assert card["dev.famstack.source"]["raw_content"] == thread["body"] == "See you on Friday."
    assert _WORDS["en"]["cut"] not in card["body"]


@pytest.mark.asyncio
async def test_a_mail_the_chat_finds_too_large_is_skipped(polled):
    """Given a mail whose Message-ID alone makes its card too large. Then one
    line names the mailbox and the mail after it arrives. A second poll
    repeats nothing."""
    bot, room = polled(ImapFolder({
        1: FIRST, 2: mail(message_id=f"<{'i' * 70_000}@springfield.example>"), 3: LAST}))

    await bot._poll_once()
    await bot._poll_once()

    assert room.cards == ["First", "Last"]
    [note] = room.notes
    assert "homer@springfield.example" in note
