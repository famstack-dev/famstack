"""A made-up IMAP folder on localhost, for tests of the mail fetcher and the mail bot.

    folder = ImapFolder({1: mail(subject="Hi"), 2: BAD})
    with folder.served() as port:       # imaplib connects to 127.0.0.1:<port>
        ...
    folder.downloaded                   # the UIDs whose full text was fetched

It answers the commands the fetcher sends over a real socket. The test then
runs the real `imaplib`. A test sets the states a real server can be in:

- `refused`: UIDs the server answers with NO.
- `gone`: UIDs deleted after the search.
- `breaks_at`: UIDs whose download breaks the connection.
"""

from __future__ import annotations

import re

from tests.loopback import serving


def mail(*, sender="Marge <marge@springfield.example>", subject="Hello",
         message_id="<one@springfield.example>", body="See you on Friday.",
         charset="utf-8") -> bytes:
    """One plain-text mail as the server stores it."""
    head = [f"From: {sender}", f"Subject: {subject}",
            f"Content-Type: text/plain; charset={charset}"]
    if message_id:
        head.append(f"Message-ID: {message_id}")
    return ("\r\n".join(head) + "\r\n\r\n" + body + "\r\n").encode()


class ImapFolder:
    """One folder with its mails by UID, and what a client asked of it."""

    def __init__(self, mails: dict[int, bytes]):
        self.mails = mails
        self.sizes: dict[int, int] = {}     # a size the server states instead of the real one
        self.refused: set[int] = set()
        self.gone: set[int] = set()
        self.breaks_at: set[int] = set()
        self.downloaded: list[int] = []

    def served(self):
        """The folder on a free port of localhost while the block runs."""
        return serving(self._converse)

    def _converse(self, conn) -> None:
        stream = conn.makefile("rwb")
        stream.write(b"* OK ready\r\n")
        stream.flush()
        for line in stream:
            tag, _, command = line.decode().strip().partition(" ")
            answer = self._answer(command)
            if answer is None:
                return      # the connection breaks
            stream.write(answer + tag.encode() + self._status(command))
            stream.flush()
            if command.startswith("LOGOUT"):
                return

    def _status(self, command: str) -> bytes:
        fetch = re.match(r"UID FETCH (\d+)", command)
        refused = fetch and int(fetch[1]) in self.refused
        return b" NO not now\r\n" if refused else b" OK done\r\n"

    def _answer(self, command: str) -> bytes | None:
        if command.startswith("CAPABILITY"):
            return b"* CAPABILITY IMAP4rev1\r\n"
        if command.startswith("EXAMINE"):
            return b"* %d EXISTS\r\n* OK [UIDVALIDITY 7] ok\r\n" % len(self.mails)
        if search := re.match(r"UID SEARCH UID (\d+):\*", command):
            return self._search(int(search[1]))
        if fetch := re.match(r"UID FETCH (\d+) \((.*)\)", command):
            return self._fetch(int(fetch[1]), fetch[2].split())
        return b""

    def _search(self, lowest: int) -> bytes:
        # `N:*` names the highest UID even when it is below N (RFC 3501).
        found = [u for u in sorted(self.mails) if u >= lowest] or [max(self.mails)]
        return b"* SEARCH " + " ".join(map(str, found)).encode() + b"\r\n"

    def _fetch(self, uid: int, items: list[str]) -> bytes | None:
        if uid in self.refused or uid in self.gone:
            return b""
        raw = self.mails[uid]
        parts = [b"UID %d" % uid]
        if "RFC822.SIZE" in items:
            parts.append(b"RFC822.SIZE %d" % self.sizes.get(uid, len(raw)))
        if "INTERNALDATE" in items:
            parts.append(b'INTERNALDATE "15-Mar-2026 08:30:00 +0000"')
        if "RFC822" in items:
            if uid in self.breaks_at:
                return None
            self.downloaded.append(uid)
            parts.append(b"RFC822 {%d}\r\n" % len(raw) + raw)
        return b"* 1 FETCH (" + b" ".join(parts) + b")\r\n"
