"""Finding a card by its id, in a copy of the family memory.

    find_card("capture", "$grill", root=vault)     # a card by the id of its kind (`CARD_ID_FIELDS`)
    find_by_card_id("note-7f3a9c21e4", root=vault) # by its own `card_id`, or one it had before
    find_document("72", root=vault)                # a document's card by its Paperless number
    document_of(path, fields, repo=vault)          # the Paperless document a card was filed from
    find_list("garage", root=vault, shared_bucket="family")   # a list by its name
    find_filed_from("$grill", under="marge/notes", root=vault)   # a note by the message it was filed from
    card_id_at(path, root=vault)                   # the id of the card at a path
    renamed_topic("family", "nahprojekte", root=vault)   # a topic by an id from before a rename
    paths_with_card_id("note-7f3a9c21e4", root=vault)    # every file with one id, copies too
    removal_of("note-7f3a9c21e4", repo=vault)      # when a card that is gone was removed

Every reader runs them over the copy of the family memory that it reads from:

- Core's tools server reads its own mount.
- The archivist reads its own mount before it corrects a capture.
- The curator's card check reads the curator's clone. The curator also serves `GET /filed-from/`.

There is one implementation, and no reader waits until another's copy catches up.

It uses the standard library only, like `stack.cards`.
The host CLI, the bot runner and core's tools server all import it.

WHY A SCAN AND NOT AN INDEX

An index would be faster. It would also be a second copy of the truth.
Such a copy can go stale, disagree with the tree or be missing on a fresh clone.
Each of those failures looks like a dead link. A scan reads the files themselves.

A family vault holds hundreds to low thousands of small markdown files.
A lookup happens when a person clicks a link or replies to a filing, and a scan is fast enough for that.
An index can be added behind `find_card` later, and neither its callers nor the link format would change.

Only frontmatter and a record's sidecar count, because they are the machine-readable half of a card.
An id that someone quoted in prose must not make that page answer to it.
`stack.frontmatter` parses the frontmatter, as it does for every writer of these files.
A file that it rejects answers to no id. A hand edit can leave such a file.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from . import CARD_ID_FIELDS, FORMER_TOPIC_IDS, card_id_from, former_card_ids, is_card_id
from .audience import readable
from ..frontmatter import FrontmatterError, parse
from ..lists import LISTS_DIR
from .tree import holds_a_file
from ..vault import TOPIC_CARD

# A record's sidecar, beside its card (ADR-018 §3).
SIDECAR_SUFFIX = ".json"
# The role of a source a card was filed from (`stack.cards.sources.ORIGINAL`,
# spelled out because that module imports this one).
_ORIGINAL = "original"


# ── The lookup ────────────────────────────────────────────────────────

_DELIMITER = "---"


def find_card(kind: str, card_id: str, *, root: Path | str) -> str | None:
    """Path of the card of `kind` with `card_id`, relative to `root`, or None.

    `root` is a copy of the family memory. The answer keeps the `.md`
    suffix.

    None for an unknown kind, an empty id or a missing `root`. An id no card
    carries gives None too. It never guesses, because a redirect to
    something else would show the person the wrong note. A 404 tells them
    the card is gone.
    """
    field = CARD_ID_FIELDS.get(kind)
    wanted = (card_id or "").strip()
    if field is None or not wanted:
        return None
    for rel, fields in _cards_in(Path(root)):
        if str(fields.get(field) or "").strip() == wanted:
            return rel
    if kind == "diary":
        return _diary_card_named(wanted, Path(root))
    return find_by_source_id(wanted, root=root) if kind == "capture" else None


# A diary card's file is named `<day>-<entry id>.md`, and its entry id is
# ten hex digits (`memory/bot/diary_card.card_path`).
_ENTRY_ID = re.compile(r"^[0-9a-f]{10}$")


def _diary_card_named(entry_id: str, root: Path) -> str | None:
    """The diary card whose file is named after `entry_id`, or None.

    A diary card keeps its entry id in its file name, not in its
    frontmatter (ADR-018 §3), and a link posted in the chat names the
    entry by it. The name is only trusted on a file that is a diary card.
    """
    if not _ENTRY_ID.match(entry_id) or not root.is_dir():
        return None
    for path in sorted(root.rglob(f"*-{entry_id}.md")):
        rel = path.relative_to(root)
        if ".git" not in rel.parts and _frontmatter_of(path).get("type") == "diary":
            return rel.as_posix()
    return None


def find_document(paperless_id: str, *, root: Path | str) -> str | None:
    """Path of the document card filed from Paperless document `paperless_id`, or None.

    A document's link in the chat names it by its Paperless number
    (`/go/docs/72`); the card filed from it carries that number in
    `paperless_id`. The answer keeps the `.md` suffix, like `find_card`'s.
    None for an empty id, a missing `root`, or a number no document card
    carries, and the link then opens the document in Paperless.

        find_document("72", root=vault)     # 'family/documents/2026/10/duff-insurance-policy-p72.md'
    """
    wanted = str(paperless_id or "").strip()
    if not wanted:
        return None
    for rel, fields in _cards_in(Path(root)):
        if fields.get("type") == "document" and str(fields.get("paperless_id") or "").strip() == wanted:
            return rel
    return None


# git can wait on a large history, and a person is waiting on the answer.
_HISTORY_TIMEOUT_SECS = 20

# The archivist commits each document card under this account. The trailer
# names the document (`stacklets/docs/bot/git_mirror.py`).
_ARCHIVIST, _DOCUMENT_TRAILER = "archivist-bot", "Paperless-Id"


def document_of(path: str, fields: dict, *, repo: Path | str) -> int | None:
    """The Paperless document that the archivist filed the card at `path` from, or None.

    `fields` is the card's frontmatter, and `repo` the memory's git repository.
    The history decides. Since the file was last created, the archivist must
    have committed it for the document that `paperless_id` names.

        document_of("family/documents/2026/10/duff-insurance-policy-p72.md",
                    {"type": "document", "paperless_id": 72}, repo=vault)      # 72
        document_of("family/documents/2026/10/by-hand-p72.md",
                    {"type": "document", "paperless_id": 72}, repo=vault)      # None

    SAFETY: a reader of Paperless asks this first. A person or the agent can
    write any card, with any number, folder and file name. `stack memory write`,
    the card editor and Forgejo's web editor do not commit as the archivist.

    Raises `OSError` or `subprocess.SubprocessError` when git cannot read the history.
    """
    number = str(fields.get("paperless_id") or "").strip()
    if fields.get("type") != "document" or not (number.isascii() and number.isdigit()):
        return None
    log = subprocess.run(
        ["git", "--literal-pathspecs", "-c", "safe.directory=*", "-C", str(repo), "log",
         "--no-renames", "--name-status",
         f"--format=%x1e%cn%x1f%(trailers:key={_DOCUMENT_TRAILER},valueonly)%x1f", "--", path],
        capture_output=True, text=True, timeout=_HISTORY_TIMEOUT_SECS, check=True).stdout
    for commit in log.split("\x1e")[1:]:
        committer, filed_from, status = commit.split("\x1f")
        if committer == _ARCHIVIST and filed_from.strip() == number:
            return int(number)
        # An older card at this path was another card.
        if status.strip().startswith("A"):
            return None
    return None


def find_list(slug: str, *, root: Path | str, shared_bucket: str,
              audience: frozenset[str] | None = None) -> str | None:
    """The vault path of the list named `slug` (`<bucket>/lists/<slug>.md`)
    that `audience` may read (None: any list, the admin's view), None when
    no such bucket has one.

    A list is named by its file, in the family's bucket or in a person's
    own. When two buckets have a list of that name, the family's
    (`shared_bucket`) wins, then the buckets in name order, so a link
    always opens the same list. A bucket the audience may not read is
    skipped (`stack.cards.audience.readable`), so Marge's link opens her
    own list of the name, never Homer's. A name with a path or a wildcard
    in it names no list: the name is matched as a glob pattern below, and
    `*` would open whichever list it matched first.

        find_list("garage", root=vault, shared_bucket="family")   # 'homer/lists/garage.md'
        find_list("garage", root=vault, shared_bucket="family",
                  audience=frozenset({"marge"}))                   # None
        find_list("*", root=vault, shared_bucket="family")        # None
    """
    if not slug or slug.startswith(".") or any(c in _NOT_IN_A_LIST_NAME for c in slug):
        return None
    base = Path(root)
    if not base.is_dir():
        return None
    candidates = [base / shared_bucket / LISTS_DIR / f"{slug}.md"]
    candidates += sorted(base.glob(f"*/{LISTS_DIR}/{slug}.md"))
    for path in candidates:
        rel = path.relative_to(base).as_posix()
        if audience is not None and not readable(rel, audience, shared_bucket=shared_bucket):
            continue
        if path.is_file() and _frontmatter_of(path).get("type") == "list":
            return rel
    return None


# A path separator leaves the lists folder; `*`, `?` and `[` are glob
# syntax for `Path.glob`, which `find_list` matches the name with.
_NOT_IN_A_LIST_NAME = "/\\*?["


def card_id_at(path: str, *, root: Path | str) -> str:
    """The card id of the card at `path` (relative to `root`), "" when the
    file has none or is not there.

    The finders above answer with a path; a link lands on the card's own
    address, its id, so it needs no second redirect from path to id.

        card_id_at("family/lists/einkaufsliste.md", root=vault)   # 'list-einkaufsliste'
    """
    return card_id_from(_frontmatter_of(Path(root) / path)) if path else ""


def find_by_source_id(source_id: str, *, root: Path | str) -> str | None:
    """Path of the card one of whose sources has `source_id`, or None.

    A record keeps where it came from in a sidecar, `<stem>.json` beside
    the card (ADR-018 §3): `sources`, each with the channel's `id` for it,
    a Matrix event id for a chat message. So the message a note was filed
    from, or a reply to it, finds the note. None for an empty or unknown
    id, or a sidecar whose card is gone.
    """
    wanted = (source_id or "").strip()
    base = Path(root)
    if not wanted or not base.is_dir():
        return None
    for sidecar in sorted(base.rglob(f"*{SIDECAR_SUFFIX}")):
        card = sidecar.with_suffix(".md")
        if ".git" in sidecar.relative_to(base).parts or not card.is_file():
            continue
        if wanted in _source_ids(sidecar):
            return card.relative_to(base).as_posix()
    return None


def find_filed_from(source_id: str, *, under: str, root: Path | str) -> str | None:
    """Path of the note filed from the message `source_id`, under the folder `under`, or None.

    A capture is found again by the messages it was filed from, never by
    its words or its link (ADR-018). A note with a sidecar answers when one
    of its sources of role `original` has the id; a reply's id finds
    nothing, because a reply corrects a card and is not what it was filed
    from. A note with no sidecar (filed before sidecars) answers when its
    frontmatter is `type: note` with this `capture_id`; so does a note whose
    sidecar does not parse. Only notes under
    `under` (`marge/notes`, `family/camping/notes`), at any depth, count:
    a capture files into one folder, whatever month it was sent in.

    Unlike `find_by_source_id`, which a `/go/capture/<id>` link reaches
    through `find_card` and which must keep matching replies.

        find_filed_from("$grill", under="marge/notes", root=vault)
        # 'marge/notes/2025/11/grill-charcoal-0c401e.md'
        find_filed_from("$fix", under="marge/notes", root=vault)   # None: a reply
    """
    wanted = (source_id or "").strip()
    folder = Path(root) / under
    if not wanted or not under or not folder.is_dir():
        return None
    base = Path(root)
    for card in sorted(folder.rglob("*.md")):
        rel = card.relative_to(base)
        if ".git" in rel.parts:
            continue
        # A sidecar that reads decides; one that does not parse (a hand
        # edit gone wrong) leaves the card to its frontmatter, as before
        # sidecars, so a damaged sidecar never makes a replay a second note.
        originals = _source_ids_in(card.with_suffix(SIDECAR_SUFFIX), role=_ORIGINAL)
        if originals is not None:
            if wanted in originals:
                return rel.as_posix()
            continue
        fields = _frontmatter_of(card)
        if fields.get("type") == "note" and str(fields.get("capture_id") or "").strip() == wanted:
            return rel.as_posix()
    return None


def _source_ids(sidecar: Path) -> set[str]:
    """The ids of a sidecar's sources; none when it does not read."""
    return _source_ids_in(sidecar) or set()


def _source_ids_in(sidecar: Path, *, role: str = "") -> set[str] | None:
    """The ids of a sidecar's sources, of `role` only when one is named;
    None when there is no sidecar or it does not parse as one."""
    try:
        loaded = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    sources = loaded.get("sources") if isinstance(loaded, dict) else None
    if not isinstance(sources, list):
        return None
    return {str(s.get("id")) for s in sources
            if isinstance(s, dict) and s.get("id") and (not role or s.get("role") == role)}


@dataclass(frozen=True)
class Found:
    """A card found by a card id: where it is, its frontmatter, and the id
    it was asked for, which is a former id of the card when it is not its
    current one.

        found = find_by_card_id("bookmark-7f3a9c21e4", root=vault)
        found.card_id, found.former      # ('note-0b6e2d91aa', True)
    """

    path: str
    fields: dict
    asked: str

    @property
    def card_id(self) -> str:
        return card_id_from(self.fields)

    @property
    def former(self) -> bool:
        return self.asked != self.card_id


def find_by_card_id(card_id: str, *, root: Path | str) -> Found | None:
    """The card in `root` that carries `card_id`, now or as a former id.

    A card that carries it as its id wins over one that lists it among
    its former ids. None for a text that is no card id, a missing `root`,
    or an id no card carries: `removal_of` says whether one did.
    """
    wanted = (card_id or "").strip()
    if not is_card_id(wanted):
        return None
    former: Found | None = None
    for rel, fields in _cards_in(Path(root)):
        if card_id_from(fields) == wanted:
            return Found(rel, fields, wanted)
        if former is None and wanted in former_card_ids(fields):
            former = Found(rel, fields, wanted)
    return former


def renamed_topic(bucket: str, topic: str, *, root: Path | str) -> tuple[str, str] | None:
    """(id, title) the topic `topic` of `bucket` has now, when a rename gave it another.

    The answer comes from the topic card in `bucket` that lists `topic`
    among its `former_topic_ids` (`stack memory topic rename` adds it).
    None while a file is under `<bucket>/<topic>/`, since a folder of that
    name is the topic itself, and when no topic card lists the id. An
    empty folder counts as gone: git has no folders. Only
    the topic cards of `bucket` are read: topic ids are unique within a
    bucket.

        renamed_topic("family", "nahprojekte", root=vault)   # ("naehprojekte", "Nähprojekte")
    """
    base = Path(root) / bucket
    if not topic or holds_a_file(base / topic) or not base.is_dir():
        return None
    for card in sorted(base.glob(f"*/{TOPIC_CARD}")):
        fields = _frontmatter_of(card)
        former = fields.get(FORMER_TOPIC_IDS) or []
        if topic in (former if isinstance(former, list) else [former]):
            return card.parent.name, str(fields.get("title") or card.parent.name)
    return None


def paths_with_card_id(card_id: str, *, root: Path | str) -> list[str]:
    """Every file in `root` that carries `card_id` as its id, by path.

    One id names one card, so a second path is a file copied with its
    frontmatter (ADR-016 §2). [] for a text that is no card id.
    """
    wanted = (card_id or "").strip()
    if not is_card_id(wanted):
        return []
    return [rel for rel, fields in _cards_in(Path(root)) if card_id_from(fields) == wanted]


@dataclass(frozen=True)
class Removal:
    """The commit that removed the last card carrying an id, and the file
    that card was, so a reader can tell who may hear of it."""

    sha: str
    day: str
    who: str
    subject: str
    path: str


def removal_of(card_id: str, *, repo: Path | str) -> Removal | None:
    """When the card with `card_id` was removed from the git repository `repo`.

    The newest commit that deleted a file whose frontmatter carried the
    id. Ask it only for an id `find_by_card_id` did not find: a card that
    was removed and written again is found, not gone. None for a text
    that is no card id, a `repo` git cannot read, or an id no file ever
    carried. The repository may belong to another user (a bind mount in
    a container), so git is told to trust it for this one command.
    """
    wanted = (card_id or "").strip()
    if not is_card_id(wanted) or not Path(repo).is_dir():
        return None
    line = "^card_id: " + wanted.replace(".", "\\.") + "$"
    try:
        out = subprocess.run(
            ["git", "-c", "safe.directory=*", "-C", str(repo), "log", "-1",
             "--diff-filter=D", f"-G{line}", "--name-only", "-z",
             "--format=%h%x1f%cs%x1f%an%x1f%s"],
            capture_output=True, text=True, timeout=_HISTORY_TIMEOUT_SECS,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    # `-z` ends the commit line and each file name with a NUL.
    head, *paths = [field.strip("\n") for field in out.split("\0") if field.strip("\n")] or [""]
    parts = head.split("\x1f")
    if len(parts) != 4 or not paths:
        return None
    sha, day, who, subject = parts
    return Removal(sha, day, who, subject, paths[0])


def _cards_in(root: Path) -> Iterator[tuple[str, dict]]:
    """Each markdown file under `root` with its frontmatter, by path."""
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        if ".git" not in rel.parts:
            yield rel.as_posix(), _frontmatter_of(path)


def _frontmatter_of(path: Path) -> dict:
    """The parsed frontmatter of a file, or {} when it has none that parses.

    Reads line by line up to the closing delimiter, so the cost of a scan
    is the size of the headers, not of the pages.
    """
    try:
        with path.open("r", encoding="utf-8") as fh:
            if fh.readline().rstrip("\r\n") != _DELIMITER:
                return {}
            block = [f"{_DELIMITER}\n"]
            for line in fh:
                if line.rstrip("\r\n") == _DELIMITER:
                    block.append(f"{_DELIMITER}\n")
                    return parse("".join(block))
                block.append(line)
    except (OSError, UnicodeDecodeError, FrontmatterError):
        return {}
    return {}
