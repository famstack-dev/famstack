"""IMAP fetcher: pulls new email off the server for ingestion.

It uses the stdlib `imaplib`, which blocks. The async mail bot therefore calls
`fetch_new` via `asyncio.to_thread`.

Fetching is incremental by IMAP UID. A per-folder watermark (`FolderCursor`)
remembers the highest UID read, and each poll asks only for UIDs above it. A
poll over a 50k-message inbox then transfers one new message, not the folder.

Message-ID dedup against the caller's seen set is the backstop (ADR-010). It
covers a UIDVALIDITY reset, the `N:*` search quirk and a batch that is fetched
again after a failed post. Ingestion is read-only: the folder is selected with
`readonly=True`, which leaves the server's flags as they are.

One mail must not stop the mails after it. The fetcher skips a mail that it
cannot read or that is over `MAX_MAIL_BYTES`, and reports it in the result. An
IMAP or socket error is no such fault. It ends the poll with the watermark
unmoved, because the mails behind it are still unread.
"""

from __future__ import annotations

import imaplib
import os
import re
from dataclasses import dataclass
from datetime import date

from loguru import logger

from stack.email_message import TOO_LARGE, UNREADABLE, ParsedEmail, parse_email, skipped_email

# The largest mail the fetcher downloads. It bounds the memory one mail takes,
# and is well above an ordinary mail with several photos.
MAX_MAIL_BYTES = 50 * 1024 * 1024

# IMAP SEARCH dates are DD-Mon-YYYY with English month abbreviations (RFC 3501),
# independent of the host locale — so build the month from a fixed table rather
# than strftime, which would localize "Jun" to the server's language.
_IMAP_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _imap_since(iso: str | None) -> str | None:
    """An ISO ``YYYY-MM-DD`` floor as an IMAP ``DD-Mon-YYYY`` date.

    Returns None for an empty or malformed value — a bad `since` must not
    silently widen or break the search; the fetch falls back to no date floor.
    """
    if not iso:
        return None
    try:
        d = date.fromisoformat(iso.strip())
    except ValueError:
        return None
    return f"{d.day:02d}-{_IMAP_MONTHS[d.month - 1]}-{d.year}"


_INTERNALDATE_RE = re.compile(
    rb'INTERNALDATE "(\d{2})-(\w{3})-(\d{4})', re.IGNORECASE,
)
_SIZE_RE = re.compile(rb"RFC822\.SIZE (\d+)", re.IGNORECASE)
_MONTH_NUM = {m.lower(): i for i, m in enumerate(_IMAP_MONTHS, start=1)}


def _internaldate(fetch_meta) -> str | None:
    """The server-received date (INTERNALDATE) from a FETCH response line.

    ``fetch_meta`` is an imaplib FETCH response line, e.g.
    ``b'1 (RFC822.SIZE 900 INTERNALDATE "15-Mar-2025 08:30:00 +0000")'``. We take
    the calendar date as the server recorded it (its own offset), to stay
    consistent with the Date-header path and independent of the host timezone.
    Returns YYYY-MM-DD, or None when no INTERNALDATE is present.
    """
    if not fetch_meta:
        return None
    if isinstance(fetch_meta, str):
        fetch_meta = fetch_meta.encode("latin-1", "replace")
    m = _INTERNALDATE_RE.search(fetch_meta)
    if not m:
        return None
    month = _MONTH_NUM.get(m.group(2).decode("ascii", "replace").lower())
    if not month:
        return None
    return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(1)):02d}"


def _since_widened(new: str | None, old: str | None) -> bool:
    """True when the date floor moved *earlier* (a wider, more inclusive window).

    ISO dates compare chronologically as strings. ``None`` means "no floor" —
    the widest possible window. Widening (or dropping the floor) must re-scan
    the now-in-range older mail; narrowing needs no re-fetch. ``old is None``
    is already unbounded, so nothing widens it.
    """
    if new == old:
        return False
    if old is None:
        return False
    if new is None:
        return True
    return new < old


@dataclass
class MailAccount:
    """Connection details for one IMAP account + folder."""

    host: str
    port: int
    user: str
    password: str
    folder: str = "INBOX"
    ssl: bool = True
    timeout: int = 30
    # The configured account name (stack.toml [[mail.accounts]] name).
    # Carried so the bot can tag a message with where it came from.
    name: str = ""
    # Optional backfill floor (ISO YYYY-MM-DD). When set, the fetch is bounded
    # to messages the server received on/after this date — so a fresh account
    # can ingest existing mail from a chosen point instead of the whole folder.
    since: str | None = None


def account_from_entry(entry: dict) -> "MailAccount | None":
    """Build a ``MailAccount`` from one rendered ``MAIL_ACCOUNTS_JSON`` entry.

    The single parser shared by the mail bot and the ``stack core mail``
    diagnostic, so connection details are read one way. The password rides in
    the entry (``imap_password``, rendered from the secret store) or falls back
    to ``MAIL_<NAME>_IMAP_PASSWORD`` in the env. Returns None when a required
    field (name, host, user, password) is missing — the caller decides whether
    that is a skip or an error. The ``room`` binding is the bot's concern and
    is read separately.
    """
    name = (entry.get("name") or "").strip()
    host = entry.get("imap_host")
    user = entry.get("imap_user")
    if not (name and host and user):
        return None
    password = entry.get("imap_password") or os.environ.get(
        f"MAIL_{name.upper()}_IMAP_PASSWORD", "",
    )
    if not password:
        return None
    return MailAccount(
        host=host,
        port=int(entry.get("imap_port") or 993),
        user=user,
        password=password,
        folder=entry.get("folder") or "INBOX",
        ssl=str(entry.get("ssl", "true")).lower() != "false",
        name=name,
        since=(entry.get("since") or None),
    )


@dataclass
class FolderCursor:
    """Per-folder UID watermark for incremental fetch.

    IMAP UIDs are stable within a folder *only while* its UIDVALIDITY is
    unchanged. We remember the validity we synced against and the highest UID
    we've downloaded. The next poll fetches strictly above ``last_uid``. If the
    server reports a different ``uidvalidity`` (the folder was recreated — rare
    but real), every stored UID is meaningless, so the fetcher drops the
    watermark to 0 and rescans; Message-ID dedup keeps the rescan from
    re-filing. The bot owns the object and persists it; the fetcher advances it
    on a clean download, and the bot rolls it back on a post failure.

    ``since`` records the date floor this watermark was built against. When the
    configured floor is *widened* (moved earlier), the watermark would hide the
    newly-in-range older mail, so the fetcher resets it and rescans the wider
    window — the documented "start narrow, then widen" backfill workflow.
    """

    uidvalidity: int | None = None
    last_uid: int = 0
    since: str | None = None


class _MailRefused(Exception):
    """The server did not hand over a mail that is still in the folder."""


class MailFetcher:
    """Read-only, UID-incremental IMAP fetch, parsed for the pipeline."""

    def __init__(self, account: MailAccount):
        self._a = account

    def fetch_new(
        self, seen_message_ids: set[str], cursor: FolderCursor | None = None,
    ) -> list[ParsedEmail]:
        """The messages with a UID above the cursor, not yet seen.

        Selects the folder read-only, searches for the UIDs above
        ``cursor.last_uid`` and downloads only those. It then advances
        ``cursor`` to the highest UID in the folder, also when every message
        was a duplicate. Without that, a UIDVALIDITY reset would cause a full
        rescan at every poll. Each message carries its ``uid``, which lets the
        bot roll the watermark back when a post fails.

        A message with ``skipped`` set was not read. It has only the reason, its
        ``uid`` and the date it was received.

        When the server refuses one message, the fetch stops there. The cursor
        stays below it, and the next poll starts with that message.

        ``cursor`` defaults to a throwaway (full scan, no persistence), for
        callers that only want Message-ID dedup. Messages already in
        ``seen_message_ids`` are dropped. A message without a Message-ID cannot
        be deduped and is always returned (rare in real mail).
        """
        cursor = cursor if cursor is not None else FolderCursor()
        client = self._connect()
        try:
            typ, _ = client.select(self._a.folder, readonly=True)
            if typ != "OK":
                return []

            # A changed (or first-seen) UIDVALIDITY invalidates the watermark.
            validity = self._uidvalidity(client)
            if validity is not None and validity != cursor.uidvalidity:
                cursor.uidvalidity = validity
                cursor.last_uid = 0

            # A widened date floor must re-open the lower UID range so the
            # older now-in-range mail is fetched; narrowing keeps the watermark.
            # Normalize an invalid floor to None (no floor) for the comparison.
            configured_since = self._a.since if _imap_since(self._a.since) else None
            if _since_widened(configured_since, cursor.since):
                cursor.last_uid = 0
            cursor.since = configured_since

            lo = cursor.last_uid + 1
            criteria = f"UID {lo}:*"
            since = _imap_since(self._a.since)
            if since:
                # Server-side date floor (INTERNALDATE); ANDs with the UID
                # range, so backfill stays bounded and incremental polls cheap.
                criteria = f"{criteria} SINCE {since}"
            typ, data = client.uid("SEARCH", criteria)
            if typ != "OK" or not data or not data[0]:
                return []
            uids = sorted(int(u) for u in data[0].split())
            if not uids:
                return []
            # `N:*` always returns at least the highest UID even when it is
            # below N, so filter to strictly-new UIDs before downloading.
            highest = uids[-1]
            new_uids = [u for u in uids if u > cursor.last_uid]

            out: list[ParsedEmail] = []
            for uid in new_uids:
                try:
                    parsed = self._read(client, uid)
                except _MailRefused as e:
                    logger.warning("[mail] {}: {}; trying again at the next poll",
                                   self._a.name or self._a.user, e)
                    highest = uid - 1
                    break
                if parsed is None:
                    continue
                if parsed.message_id and parsed.message_id in seen_message_ids:
                    continue
                out.append(parsed)

            # We've now accounted for every UID up to `highest`.
            cursor.last_uid = max(cursor.last_uid, highest)
            return out
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass

    def _read(self, client: imaplib.IMAP4, uid: int) -> ParsedEmail | None:
        """The message at `uid`, a skipped one when its content cannot be read,
        or None when it was deleted since the search.

        Raises `_MailRefused` when the server has the message but does not
        hand it over. IMAP and socket errors pass through.
        """
        about = self._fetch(client, uid, "(RFC822.SIZE INTERNALDATE)")
        if not about:
            return None
        meta = b" ".join(line for line in about if isinstance(line, bytes))
        size = _SIZE_RE.search(meta)
        if not size:
            raise _MailRefused(f"no size for UID {uid}")
        received = _internaldate(meta)
        if int(size[1]) > MAX_MAIL_BYTES:
            logger.warning("[mail] UID {} skipped: {} bytes", uid, int(size[1]))
            return skipped_email(TOO_LARGE, uid=uid, date=received)

        raw = next((bytes(part[1]) for part in self._fetch(client, uid, "(RFC822)")
                    if isinstance(part, tuple)), None)
        if raw is None:
            raise _MailRefused(f"no text for UID {uid}")
        try:
            parsed = parse_email(raw)
        except Exception as e:
            # The parser raises many types for a malformed mail. The log names
            # only the type, because the message can quote the mail.
            logger.warning("[mail] UID {} skipped: {}", uid, type(e).__name__)
            return skipped_email(UNREADABLE, uid=uid, date=received)
        parsed.uid = uid
        # A message without a Date header dates by when the server received it,
        # never by when the bot processed it. Matters when backfilling an old
        # folder.
        parsed.date = parsed.date or received
        return parsed

    @staticmethod
    def _fetch(client: imaplib.IMAP4, uid: int, items: str) -> list:
        """The server's answer for one UID; empty when the UID is gone."""
        typ, data = client.uid("FETCH", str(uid), items)
        if typ != "OK":
            raise _MailRefused(f"the server answered {typ} for UID {uid}")
        return [part for part in data or [] if part]

    @staticmethod
    def _uidvalidity(client: imaplib.IMAP4) -> int | None:
        """The selected folder's UIDVALIDITY (RFC 3501 SELECT response)."""
        typ, data = client.response("UIDVALIDITY")
        if typ == "UIDVALIDITY" and data and data[0]:
            try:
                return int(data[0])
            except (TypeError, ValueError):
                return None
        return None

    def _connect(self) -> imaplib.IMAP4:
        cls = imaplib.IMAP4_SSL if self._a.ssl else imaplib.IMAP4
        client = cls(self._a.host, self._a.port, timeout=self._a.timeout)
        client.login(self._a.user, self._a.password)
        return client

    def probe(self) -> dict:
        """Connect and report the server's folders for diagnosing config.

        Powers ``stack core mail``: logs in (so a bad host/credential surfaces
        as the raised exception), lists every folder with its flags — the real
        IMAP names, which often differ from the webmail labels (Gmail's
        ``[Gmail]/All Mail``, a localized ``Gesendet``, nested paths) — and
        counts the configured folder so the admin can confirm the `folder`
        value points where they think. Read-only. Raises on connection or
        auth failure; the caller renders the per-account result.
        """
        client = self._connect()
        try:
            folders: list[tuple[str, str]] = []
            typ, data = client.list()
            if typ == "OK":
                for line in data or []:
                    if line:
                        folders.append(_parse_list_line(line))
            count = None
            typ, data = client.select(self._a.folder, readonly=True)
            if typ == "OK" and data and data[0] is not None:
                try:
                    count = int(data[0])
                except (TypeError, ValueError):
                    count = None
            return {"folders": folders, "folder": self._a.folder, "count": count}
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass


_LIST_RE = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$')


def _parse_list_line(line) -> tuple[str, str]:
    """Parse an IMAP LIST response line into ``(flags, folder_name)``.

    A line looks like ``(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"``:
    flags in parens, a hierarchy delimiter, then the (often quoted) name.
    Falls back to the raw line as the name when the shape is unexpected.
    Modified UTF-7 in names is left as-is (rare for the folder-picking use).
    """
    s = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else str(line)
    m = _LIST_RE.match(s.strip())
    if not m:
        return ("", s.strip())
    name = m.group("name").strip()
    if len(name) >= 2 and name[0] == '"' and name[-1] == '"':
        name = name[1:-1]
    return (m.group("flags").strip(), name)
