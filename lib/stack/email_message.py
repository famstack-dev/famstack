"""Email parsing — RFC822 bytes into the fields the brain needs.

Framework plumbing, not bot-specific. Email is an ingestion channel like the
Matrix interface itself, so the primitives live in `stack.*` where every
surface can import them: the mail bot (core), the archivist's capture pipeline
(docs), the host CLI, and the tests. Pure stdlib `email`, no I/O.

`parse_email` takes *bytes* (a Maildir file, an IMAP `RFC822` fetch) so declared
charsets decode correctly. Thread identity is resolved here: `thread_root` is
the Message-ID every reply folds into, the vault entry's identity per ADR-010.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from email import message_from_bytes
from email.policy import default as _email_policy
from email.utils import getaddresses, parsedate_to_datetime


@dataclass
class Attachment:
    """One file attached to an email: its name, MIME type, and raw bytes.

    The mail bot re-posts these into the room as Matrix media so the
    archivist files them through its existing binary-capture path; the bytes
    are carried verbatim, never re-encoded.
    """

    filename: str
    content_type: str
    data: bytes


@dataclass
class ParsedEmail:
    """The fields the capture pipeline needs from one email message."""

    subject: str | None
    from_name: str | None
    from_addr: str | None
    message_id: str | None
    date: str | None   # captured_at, YYYY-MM-DD
    body: str
    references: list[str] = field(default_factory=list)
    in_reply_to: str | None = None
    # The IMAP UID this message was fetched at, when known. The fetcher sets
    # it so the bot can advance its per-folder watermark; it is None for
    # transports without UIDs (a Maildir file) and irrelevant to parsing.
    uid: int | None = None
    attachments: list[Attachment] = field(default_factory=list)
    # Automated/marketing mail (a newsletter, a noreply notice, a bounce).
    # Set at parse time from the headers; the mail bot drops these when
    # `[mail] filter_noise` is on, so the brain isn't filled with marketing.
    noise: bool = False
    # Why this mail was skipped: `UNREADABLE`, `TOO_LARGE` or `TOO_LONG`. None
    # for a mail that is delivered. A skipped mail has only its `uid` and `date`.
    skipped: str | None = None

    @property
    def thread_root(self) -> str | None:
        """The Message-ID the conversation is keyed by.

        A reply carries `References` (ancestors, oldest first); its first
        entry is the thread root. Failing that, the immediate parent
        (`In-Reply-To`). A message that starts a thread has neither, so it
        is its own root. This is the vault entry's identity — every message
        in a conversation folds into the file keyed by this id (ADR-010).
        """
        if self.references:
            return self.references[0]
        if self.in_reply_to:
            return self.in_reply_to
        return self.message_id


UNREADABLE = "unreadable"
TOO_LARGE = "too_large"
# The mail was read, but the chat refused its card for its size.
TOO_LONG = "too_long"

# The longest subject and sender name, in characters. A header has no limit of
# its own, and both stand several times in one chat message of limited size.
_MAX_HEADER_CHARS = 200


def skipped_email(reason: str, *, uid: int | None, date: str | None) -> ParsedEmail:
    """A mail that is not delivered, for the bot to report. It holds nothing of
    the mail's own text, because that text is what could not be trusted."""
    return ParsedEmail(subject=None, from_name=None, from_addr=None, message_id=None,
                       date=date, body="", uid=uid, skipped=reason)


def parse_email(raw: bytes) -> ParsedEmail:
    """Parse an RFC822 message (a Maildir file's bytes) into a `ParsedEmail`.

    Parses with the stdlib `email` (modern `default` policy), never from a
    mail client's rendered output. It takes bytes, not str, because only then
    a declared charset decodes correctly. The plain-text body is preferred,
    with the HTML content as the fallback. Missing headers become None or "",
    which the classifier copes with.

    A malformed message can raise any exception. A caller that reads mail from
    outside catches them all.
    """
    msg = message_from_bytes(raw, policy=_email_policy)

    from_name, from_addr = _first_sender(msg["from"] or "")
    mid = _sendable(msg["message-id"] or "").strip().strip("<>").strip() or None

    captured_at = None
    if msg["date"]:
        try:
            captured_at = parsedate_to_datetime(str(msg["date"])).date().isoformat()
        except (TypeError, ValueError):
            captured_at = None

    in_reply = _parse_msgids(msg["in-reply-to"])
    return ParsedEmail(
        subject=_shortened(_one_line(msg["subject"] or "")) or None,
        from_name=_shortened(_one_line(from_name)) or None,
        from_addr=_one_line(from_addr) or None,
        message_id=mid,
        date=captured_at,
        body=_sendable(_email_body(msg)),
        references=_parse_msgids(msg["references"]),
        in_reply_to=in_reply[0] if in_reply else None,
        attachments=_attachments(msg),
        noise=_is_noise(msg, from_addr),
    )


def _first_sender(header: str) -> tuple[str, str]:
    """Name and address of the first sender in a From header.

    `From` may name several people, and a name can hold an unquoted comma
    ("Simpson, Homer <homer@...>"), which splits it into two entries. The
    first entry with an "@" is the first real address in both cases.
    """
    senders = getaddresses([header])
    return next((s for s in senders if "@" in s[1]), senders[0])


def _sendable(text: str) -> str:
    """`text` as valid UTF-8. A charset such as UTF-7 can decode to half a
    character (a lone surrogate), which no chat message can carry."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _one_line(text: str) -> str:
    """`text` with each run of whitespace as one space. An encoded header can
    hold line breaks, which would break the room's card apart."""
    return " ".join(_sendable(text).split())


def _shortened(text: str) -> str:
    """`text`, cut with an ellipsis when it is over `_MAX_HEADER_CHARS`."""
    if len(text) <= _MAX_HEADER_CHARS:
        return text
    return text[:_MAX_HEADER_CHARS - 1].rstrip() + "…"


# Sender localparts that mark machine-sent mail (no human behind them).
_NOISE_LOCALPARTS = frozenset({
    "noreply", "no-reply", "no_reply", "donotreply", "do-not-reply",
    "mailer-daemon", "mailerdaemon", "bounce", "bounces", "postmaster",
})


def _is_noise(msg, from_addr: str) -> bool:
    """Whether a message is automated/marketing (not personal mail).

    Standard mail-gateway signals, all from headers (never the body, which
    would false-positive on personal mail that merely mentions "unsubscribe"):
    a ``List-Unsubscribe`` or ``List-Id`` header (newsletter / mailing-list
    mail), ``Precedence: bulk|list|junk``, an ``Auto-Submitted`` other than
    ``no`` (auto-replies, notifications), or a machine sender localpart
    (noreply@, mailer-daemon@, bounce@). The mail bot drops these when
    ``[mail] filter_noise`` is on so the brain stays personal.
    """
    if msg["list-unsubscribe"] or msg["list-id"]:
        return True
    if (msg["precedence"] or "").strip().lower() in ("bulk", "list", "junk"):
        return True
    auto = (msg["auto-submitted"] or "").strip().lower()
    if auto and auto != "no":
        return True
    local = (from_addr or "").split("@", 1)[0].strip().lower()
    return local in _NOISE_LOCALPARTS


# Image parts below this size, unless declared a real attachment, are treated
# as chrome (icons, spacers, stray tracking images) and dropped.
_MIN_IMAGE_BYTES = 10_000
_CID_RE = re.compile(r"""cid:([^"')\s>]+)""", re.IGNORECASE)

# Only file types the capture pipeline handles well are kept: PDFs and images
# (Paperless / vision), and plain-text / markdown notes. Everything else (zip,
# office docs, calendar invites) is dropped rather than filed as junk. Matched
# by declared content type OR filename extension, since senders mislabel
# .md/.txt as application/octet-stream.
_ALLOWED_TYPES = frozenset({
    "application/pdf", "text/plain", "text/markdown", "text/x-markdown",
})
_ALLOWED_EXTS = frozenset({
    ".pdf", ".txt", ".md", ".markdown",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic",
})


def _is_allowed_attachment(content_type: str, filename: str) -> bool:
    """Whether an attachment is a type we want to ingest (PDF, image, txt, md)."""
    if content_type.split("/", 1)[0] == "image" or content_type in _ALLOWED_TYPES:
        return True
    _, _, ext = filename.rpartition(".")
    return bool(ext) and f".{ext.lower()}" in _ALLOWED_EXTS


def _referenced_cids(msg) -> set[str]:
    """Content-IDs the HTML body embeds as ``<img src="cid:...">``.

    These images are part of the message's display (logos, signatures, hero
    banners, tracking pixels), not files the sender attached. Lowercased,
    angle-brackets stripped, for matching against each part's Content-ID.
    """
    html_part = msg.get_body(preferencelist=("html",))
    if html_part is None:
        return set()
    try:
        html = html_part.get_content()
    except (KeyError, LookupError):
        return set()
    return {m.group(1).strip().strip("<>").lower() for m in _CID_RE.finditer(html or "")}


def _attachments(msg) -> list[Attachment]:
    """Real attachments on the message, with display chrome filtered out.

    `iter_attachments` yields the non-body parts; a real attachment carries a
    filename, so unnamed parts (most tracking pixels) are skipped. The harder
    noise is *named* images that are really display chrome — logos, signatures,
    footer banners. Email itself marks these: they are embedded in the HTML as
    ``cid:`` references, so any image part whose Content-ID is referenced there
    is dropped. A size backstop catches stray small icons that have a filename
    but no cid and weren't declared a real attachment. Finally, only types the
    pipeline handles are kept (PDF, image, txt, md); zip/office/calendar parts
    are dropped. Genuine attachments survive. Decode failures drop that part.
    """
    if not msg.is_multipart():
        return []
    inline_cids = _referenced_cids(msg)
    out: list[Attachment] = []
    for part in msg.iter_attachments():
        filename = _one_line(part.get_filename() or "")
        if not filename:
            continue
        cid = (part["content-id"] or "").strip().strip("<>").lower()
        if cid and cid in inline_cids:
            continue  # embedded display image (logo / signature / pixel)
        if not _is_allowed_attachment(part.get_content_type(), filename):
            continue  # only PDF / image / txt / md; skip zip, docx, ics, …
        try:
            payload = part.get_content()
        except (KeyError, LookupError):
            payload = part.get_payload(decode=True)
        if isinstance(payload, str):
            payload = payload.encode("utf-8", "replace")
        if not isinstance(payload, (bytes, bytearray)):
            continue
        data = bytes(payload)
        disposition = (part.get_content_disposition() or "").lower()
        if (part.get_content_maintype() == "image"
                and disposition != "attachment"
                and len(data) < _MIN_IMAGE_BYTES):
            continue  # stray icon/spacer, not a real attachment
        out.append(Attachment(
            filename=filename,
            content_type=part.get_content_type(),
            data=data,
        ))
    return out


_MSGID_RE = re.compile(r"<([^<>]+)>")


def _parse_msgids(header) -> list[str]:
    """Bare Message-IDs from a References / In-Reply-To header (angle-bracketed)."""
    if not header:
        return []
    return [m.strip() for m in _MSGID_RE.findall(_sendable(str(header))) if m.strip()]


def _email_body(msg) -> str:
    """Best-effort readable body from an EmailMessage (default policy).

    Prefers the plain-text part when present. An HTML-only message is
    converted to Markdown (`html2text`) so the room and the vault get clean,
    link-preserving text rather than a wall of tags — most non-trivial mail
    is HTML-only. Conversion failures degrade to the raw HTML, never an
    exception.
    """
    part = msg.get_body(preferencelist=("plain", "html"))
    target = part if part is not None else msg
    try:
        content = target.get_content()
    except (KeyError, LookupError):
        payload = target.get_payload(decode=True)
        content = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else (payload or "")
    content = content or ""
    ctype = target.get_content_type() if hasattr(target, "get_content_type") else "text/plain"
    if ctype == "text/html":
        content = _html_to_markdown(content)
    return content.strip()


_MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\((https?://[^)\s]+)\)")
_BARE_URL_RE = re.compile(r"(?<![`(])\bhttps?://[^\s)`<>\]]+")


def defang_links(text: str) -> str:
    """Reveal URLs as non-clickable plaintext (anti-phishing).

    A phishing email hides a hostile URL behind friendly link text
    ("[Your bank](https://evil.example)"). Defanging surfaces the *real*
    URL next to the label and wraps every URL in a Markdown code span, so
    neither Matrix nor Obsidian auto-links it — the reader sees where it
    actually points and can't click it by reflex.

    `[label](url)` -> ``label (`url`)``; a bare `url` -> `` `url` ``. The URL
    text is preserved (still copyable, reproducible), only its clickability
    is removed. Applied at render surfaces; the verbatim `raw_content` kept
    on the source event stays untouched.
    """
    if not text:
        return text

    def _link(m: "re.Match") -> str:
        label, url = m.group(1).strip(), m.group(2)
        return f"{label} (`{url}`)" if label else f"`{url}`"

    text = _MD_LINK_RE.sub(_link, text)
    return _BARE_URL_RE.sub(lambda m: f"`{m.group(0)}`", text)


# Where a reader pauses, the best place first: before a blank line, after a
# sentence, at a line end, between two words. A period after a digit ends no
# sentence, because German dates have one ("12. März").
_PAUSES = tuple(re.compile(p) for p in (
    r"(?=\n\s*\n)", r"(?<=[^\d\s][.!?])(?=\s)", r"(?=\n)", r"(?=\s)"))


def opening(text: str, limit: int) -> str:
    """The start of `text`, at most `limit` characters, cut where a reader pauses.

    A text within the limit is returned as it is. The start is at least half
    the limit long when the text has any pause there. A text with no pause at
    all is cut at the limit.

        >>> opening("See you on Friday. Bring the form.", 24)
        'See you on Friday.'
    """
    if len(text) <= limit:
        return text
    for earliest in (limit // 2, 0):
        for pause in _PAUSES:
            # One character past the limit, for a pause exactly at the limit.
            ends = [m.start() for m in pause.finditer(text, earliest, limit + 1)]
            if ends:
                return text[:ends[-1]].rstrip()
    return text[:limit]


def _html_to_markdown(html: str) -> str:
    """Convert an HTML email body to Markdown.

    `html2text` keeps headings, links, and emphasis while dropping styling
    and (configured here) images — email signatures and tracking pixels are
    noise. Falls back to the raw HTML if the library is unavailable, so the
    body is never lost.
    """
    try:
        import html2text
    except ImportError:
        return html
    h = html2text.HTML2Text()
    h.body_width = 0       # don't hard-wrap; let the renderer reflow
    h.ignore_images = True  # drop logos, tracking pixels, layout images
    return _ensure_table_spacing(h.handle(html))


def _is_table_separator(line: str) -> bool:
    """A markdown table separator row, e.g. ``---|---|---`` or ``:--|:-:``."""
    s = line.strip()
    return bool(s) and "|" in s and "-" in s and set(s) <= set("-:| ")


def _ensure_table_spacing(md: str) -> str:
    """Guarantee a blank line before each markdown table.

    html2text doesn't always leave a blank line before a table, and
    python-markdown's `tables` extension only recognizes a table that begins
    a fresh block. Without the blank line the table renders as a paragraph of
    raw ``|`` pipes (the mangled rendering seen in Element). Insert the missing
    blank line before the header row — the line directly above a ``---|---``
    separator.
    """
    lines = md.split("\n")
    out: list[str] = []
    for line in lines:
        if (_is_table_separator(line) and len(out) >= 2
                and out[-1].strip() and out[-2].strip()):
            out.insert(len(out) - 1, "")  # blank line before the header row
        out.append(line)
    return "\n".join(out)
