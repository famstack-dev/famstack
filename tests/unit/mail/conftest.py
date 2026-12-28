"""The mail bot on a made-up mailbox, with the room it posts into.

    bot, room = polled(ImapFolder({1: mail(body="See you on Friday.")}))
    await bot._poll_once()
    room.cards, room.threaded, room.notes
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.unit.mail.imap_folder import ImapFolder

ROOM = "!kitchen:springfield.example"


class Homeserver:
    """The bot's Matrix client at its edge. It keeps each accepted message. Like
    nio, it refuses a message by an answer without an event id. `raises_on` is a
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
        bot._client = Homeserver()
        return bot, bot._client

    yield start
    for served in with_folder:
        served.__exit__(None, None, None)
