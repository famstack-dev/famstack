"""An installed extension's `.source.toml`: origin metadata, file hashes and diffing.

Used by `stack.extensions.swap` (`install` and `replace`), `stack.extensions.update_cli`,
`stack.cli` (`list` and `add`), and `Stack.up` (origin warnings for non-catalog extensions).

Why a separate module: `.source.toml` is the contract between `add`, `list`, `stack up`
and `update`. Keeping its parsing, path validation, file hashing and kept-file discovery
here ensures every caller applies the same rules without touching git or swapping folders.

    source = read_source(folder)
    edits = edited_files(folder, source)
    kept = kept_files(folder, source)
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

SOURCE_FILE = ".source.toml"

# The file `stack up` writes into a stacklet's folder on every start. A copy
# leaves out one the repo ships: it would be overwritten on the next start,
# and its recorded hash would then refuse every update.
STACK_WRITES = ".env"

_FIELDS = ("url", "path", "branch", "commit", "tree")

# Every entry in `[files]` has a kind (`file`, `exec` or `link`) and a SHA-256 hex digest.
_RECORD_RE = re.compile(r"^(?:file|exec|link) [0-9a-f]{64}$")


class CopyFailed(Exception):
    """The copy or replacement into the extension dir did not complete."""


class FolderEdited(CopyFailed):
    """Recorded files are changed or missing; `files` names their relative paths."""

    def __init__(self, files: list[str]):
        super().__init__(f"changed since it was installed: {', '.join(files)}")
        self.files = files


@dataclass
class Source:
    """An installed extension's `.source.toml`.

    `tree` is the git tree of `path` at `commit`. It changes only when something
    under `path` changes, so a commit to another extension in the same repo is
    not an update to this one. `branch` is a record only: `update` reads the
    repo's default branch, as `list` does.

    `files` maps every recorded relative path to its `file_record` string. It is
    None when the record has no `[files]` table (or an empty or invalid one).
    `files_error` holds the reason when `[files]` was present but invalid, so
    `list` and `stack up` still know the origin while `update` refuses cleanly.
    """

    url: str
    path: str
    branch: str
    commit: str
    tree: str
    files: dict[str, str] | None = None
    files_error: str | None = None

    def text(self) -> str:
        """Serialize this record as TOML text.

        Omits `[files]` when `self.files is None`, so "files unknown" never
        turns into an empty table that would classify every file as the admin's.
        """
        lines = ["# Where this extension came from, written by `stack extensions`."]
        lines += [f"{key:<6} = {toml_string(getattr(self, key))}" for key in _FIELDS]
        if self.files is not None:
            lines += [
                "",
                "# Every file the copy wrote. An update replaces only these, while unchanged.",
                "[files]",
            ]
            lines += [
                f"{toml_string(path)} = {toml_string(record)}"
                for path, record in sorted(self.files.items())
            ]
        return "\n".join(lines) + "\n"


def toml_string(text: str) -> str:
    """Format `text` as a TOML basic string.

    `json.dumps(..., ensure_ascii=False)` matches TOML escapes without emitting
    UTF-16 surrogate pairs for non-BMP characters (such as emoji), except U+007F
    which TOML forbids unescaped.
    """
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007F")


def valid_record_path(path: str) -> bool:
    """Whether `path` is a canonical relative POSIX path inside an extension folder.

    Rejects empty strings, leading or trailing slashes, repeated slashes, `.` or
    `..` segments, backslashes, NUL bytes, and `.source.toml` itself.
    """
    if not path or "\x00" in path or "\\" in path:
        return False
    if path.startswith("/") or path.endswith("/") or "//" in path:
        return False
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return path != SOURCE_FILE


def _parse_files_table(raw: dict) -> tuple[dict[str, str] | None, str | None]:
    """Validate the optional `[files]` table from parsed TOML.

    Returns `(files, error)`. A missing `[files]` table (written by an older
    version of `add`) yields `(None, None)` so `update` can rebuild it from the
    recorded commit. An empty or malformed `[files]` table yields `(None, reason)`
    so callers still read origin fields while `update` refuses cleanly.
    """
    if "files" not in raw:
        return None, None
    listed = raw["files"]
    if not isinstance(listed, dict):
        return None, "its record has an invalid [files] table"
    if not listed:
        return None, "its record lists no files: move the folder away and add it again"
    validated: dict[str, str] = {}
    for path, record in listed.items():
        if not isinstance(path, str) or not valid_record_path(path):
            return None, f"its record has an invalid file path: {path!r}"
        if not isinstance(record, str) or not _RECORD_RE.fullmatch(record):
            return None, f"its record has an invalid entry for {path!r}"
        validated[path] = record
    return validated, None


def read_source(folder: Path) -> Source | None:
    """Read `.source.toml` in `folder`, or return None when absent or unreadable.

    Refuses to follow a symlinked `.source.toml`. A record without `[files]`
    still parses with `files=None` so `list` and `stack up` know its origin.
    """
    source_path = folder / SOURCE_FILE
    try:
        fd = os.open(source_path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            raw = tomllib.loads(handle.read())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    if not all(isinstance(raw.get(key), str) for key in _FIELDS):
        return None
    files, files_error = _parse_files_table(raw)
    return Source(
        url=raw["url"],
        path=raw["path"],
        branch=raw["branch"],
        commit=raw["commit"],
        tree=raw["tree"],
        files=files,
        files_error=files_error,
    )


def write_source(folder: Path, source: Source) -> None:
    """Atomically write `source` to `folder/.source.toml` with mode 0644."""
    tmp_path: Path | None = None
    try:
        fd, raw_tmp = tempfile.mkstemp(prefix=f"{SOURCE_FILE}.", dir=folder)
        tmp_path = Path(raw_tmp)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(source.text())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, folder / SOURCE_FILE)
    except OSError as e:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise CopyFailed(f"cannot write {folder / SOURCE_FILE}: {e.strerror}") from None


def file_record(path: Path) -> str | None:
    """Describe `path` for `[files]`: `file|exec|link <sha256>`, `other`, or None.

    Returns None when nothing exists at `path`, and `other` for a directory or
    special file. Uses `lstat` and `O_NOFOLLOW` so symlinks are hashed by target
    and never followed. Raises `CopyFailed` when `path` cannot be read.
    """
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as e:
        raise CopyFailed(f"cannot read {path}: {e.strerror}") from None
    try:
        if stat.S_ISLNK(info.st_mode):
            return f"link {hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()}"
        if not stat.S_ISREG(info.st_mode):
            return "other"
        kind = "exec" if info.st_mode & 0o111 else "file"
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        return f"{kind} {digest}"
    except OSError as e:
        if e.errno == errno.ELOOP:
            return "other"
        raise CopyFailed(f"cannot read {path}: {e.strerror}") from None


def _has_non_dir_parent(folder: Path, rel: str) -> bool:
    """Return True if any parent component of `rel` under `folder` is a symlink
    or non-directory. Raises `CopyFailed` when a parent cannot be statted."""
    current = folder
    for part in PurePosixPath(rel).parts[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError as e:
            raise CopyFailed(f"cannot read {current}: {e.strerror}") from None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            return True
    return False


def walk_strict(folder: Path):
    """`os.walk(folder)` that raises `CopyFailed` on any directory it cannot list.

    Standard `os.walk` ignores permission errors silently, which would treat an
    unreadable directory's files as missing.
    """
    def _unreadable(e: OSError) -> None:
        raise CopyFailed(f"cannot read {e.filename}: {e.strerror}")
    return os.walk(folder, onerror=_unreadable)


def record_files(folder: Path) -> dict[str, str]:
    """Hash every file and symlink under `folder` by canonical relative POSIX path.

    A symlink to a directory is recorded as one `link` entry and not followed.
    Excludes `.source.toml`. Raises `CopyFailed` on any unreadable entry.
    """
    found: dict[str, str] = {}
    for root, dirs, files in walk_strict(folder):
        here = Path(root)
        entries = [*files, *(d for d in dirs if (here / d).is_symlink())]
        for name in entries:
            rel = (here / name).relative_to(folder).as_posix()
            if rel != SOURCE_FILE and (record := file_record(here / name)):
                found[rel] = record
    return found


def edited_files(folder: Path, source: Source) -> list[str]:
    """Return sorted recorded paths that are changed, missing or behind a symlinked dir.

    Paths outside `[files]` are never edits. Raises `CopyFailed` if any recorded
    path is invalid or unreadable.
    """
    edited: list[str] = []
    for path, record in sorted((source.files or {}).items()):
        if not valid_record_path(path):
            raise CopyFailed(f"invalid path in {SOURCE_FILE}: {path!r}")
        if _has_non_dir_parent(folder, path) or file_record(folder / path) != record:
            edited.append(path)
    return edited


def kept_files(folder: Path, source: Source) -> list[str]:
    """Return sorted paths in `folder` that `add` or `update` did not write.

    Includes every unrecorded file and symlink, and any directory with no
    recorded file beneath it as a whole (skipping empty directories, which
    `git archive` writes for submodules). Excludes `.source.toml`. Raises
    `CopyFailed` on any unreadable directory.
    """
    recorded = source.files or {}
    holds_record = {
        str(parent)
        for path in recorded
        for parent in PurePosixPath(path).parents
        if str(parent) != "."
    }
    kept: list[str] = []
    for root, dirs, files in walk_strict(folder):
        here = Path(root)
        rel = {name: (here / name).relative_to(folder).as_posix() for name in [*dirs, *files]}
        whole = [d for d in dirs if (here / d).is_symlink() or rel[d] not in holds_record]
        dirs[:] = [d for d in dirs if d not in whole]
        whole = [d for d in whole if (here / d).is_symlink() or holds_files(here / d)]
        kept += [
            rel[name]
            for name in [*whole, *files]
            if rel[name] not in recorded and rel[name] != SOURCE_FILE
        ]
    return sorted(kept)


def holds_files(directory: Path) -> bool:
    """Whether `directory` contains at least one non-directory entry (file or symlink)."""
    return any(
        files or any((Path(root) / d).is_symlink() for d in dirs)
        for root, dirs, files in walk_strict(directory)
    )
