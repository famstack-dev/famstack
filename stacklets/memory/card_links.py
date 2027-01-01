"""What the text of a card links to: other cards, and files of the media store.

    pages_in(text, path)       # each link to a card
    media_in(text, path)       # every file that the card embeds or links
    pictures_in(text, path)    # its pictures, in the order in which a reader sees them
    media_file(root, rel)      # one of these files on disk, or None

A media file is named by its path in the store (`2026/10/x.png`).

SAFETY: a person can write any path into a card.
A reader of the store takes the file from `media_file` only, which never leaves the store.
Who may read the card is for the caller to check first.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path

__all__ = ["PICTURE_TYPES", "media_file", "media_in", "pages_in", "pictures_in"]

# The pictures a card can show, by suffix. An SVG is none, because it can hold a script.
PICTURE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".heic": "image/heic",
}

_LINK = re.compile(r"\]\(([^)\s#:]+\.md|/[^)\s#:]+)\)")
# A media embed (`![[/media/2026/10/<event id>.png]]`, ADR-017 §3), and a
# link to a file of the media archive (the record's `**File**` line).
_EMBED = re.compile(r"!\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
_FILE_LINK = re.compile(r"\]\(([^)\s#]+)\)")
_MEDIA = "media/"


def pages_in(text: str, path: str) -> list[tuple[str, str]]:
    """(the link as written, the vault path it points at) for each link in the
    card `text` at `path` to another card. Links to media and to the web are not."""
    found = []
    for link in _LINK.findall(text):
        if target := _page(link, path):
            found.append((link, target))
    return found


def media_in(text: str, path: str) -> set[str]:
    """The files of the media archive the card `text` at `path` embeds or
    links, as paths inside the archive.

        >>> media_in("![[/media/2026/10/x.png]]", "family/notes/n.md")
        {'2026/10/x.png'}
    """
    return {*_targets(_EMBED, text, path), *_targets(_FILE_LINK, text, path)}


def pictures_in(text: str, path: str) -> list[str]:
    """The pictures of the card `text` at `path`, each once.

    The embedded ones come first, in the order of the text. The ones it only
    links follow, by path. A photo and its small copy have one name with two
    suffixes, and they are one picture: the one the card embeds.

        >>> pictures_in("[File](/media/2026/10/a.png) ![[/media/2026/10/b.jpg]] ![[/media/2026/10/a.jpg]]", "n.md")
        ['2026/10/b.jpg', '2026/10/a.jpg']
    """
    shown: dict[str, str] = {}
    for rel in [*_targets(_EMBED, text, path), *sorted(_targets(_FILE_LINK, text, path))]:
        name, suffix = posixpath.splitext(rel)
        if suffix.lower() in PICTURE_TYPES:
            shown.setdefault(name, rel)
    return list(shown.values())


def media_file(root: Path, rel: str) -> Path | None:
    """The file `rel` of the media store at `root`, or None when it has no such file.

    None also for a path that leaves the store, by `..` or through a link on disk.
    """
    parts = rel.split("/")
    if "" in parts or ".." in parts:
        return None
    root = root.resolve()
    file = (root / rel).resolve()
    return file if file.is_relative_to(root) and file.is_file() else None


def _targets(link: re.Pattern[str], text: str, path: str) -> list[str]:
    """The store's files that `link` finds in the card, in the order of the text."""
    found = []
    for said in link.findall(text):
        said = said.strip()
        target = said.lstrip("/") if said.startswith("/") else \
            posixpath.normpath(posixpath.join(posixpath.dirname(path), said))
        if target.startswith(_MEDIA) and ".." not in target.split("/"):
            found.append(target.removeprefix(_MEDIA))
    return found


def _page(link: str, here: str) -> str:
    """The card path a link points to: site paths (`/family/lists/dates.md`)
    and paths relative to the linking card (`../../people/lisa.md`). ""
    for a file that is no card (`/media/2026/10/photo.png`)."""
    if link.startswith("/"):
        path = link.lstrip("/")
    else:
        path = posixpath.normpath(posixpath.join(posixpath.dirname(here), link))
    if posixpath.splitext(path)[1] not in ("", ".md"):
        return ""
    return path if path.endswith(".md") else f"{path}.md"
