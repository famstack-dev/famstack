"""Fetching extension git repositories, reading offers and safely extracting archives.

Used by `stack.extensions.swap`, `stack.extensions.update_cli`, `stack.cli` and
`Stack.up`. Handles URL normalization, catalog caching, blob-less shallow git
fetches, manifest/brings inspection without following symlinks, and validated
tar extraction that strips shipped `.env` / `.source.toml` and blocks symlink
escapes and case-insensitive collisions.

    with fetch(url) as repo:
        offer = repo.offer("hue")
        repo.archive(offer.path, staging)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import tomllib
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath

from .source import SOURCE_FILE, STACK_WRITES, CopyFailed, Source, record_files, valid_record_path

# The catalog: extensions the project reviewed, one per root folder.
# `[core] extension_catalog` points elsewhere, for a fork or a test.
DEFAULT_CATALOG = "https://github.com/famstack-dev/famstack-extensions"

# What `stack extensions list` last read from the catalog, in the instance's
# `.stack/`. Never in the extension dir: listing must not create one.
CATALOG_CACHE = "catalog.json"

# Manifest fields a stacklet needs to be listed and installed.
REQUIRED = ("id", "name", "description")

# The id names a folder, a container, an env prefix and a secret prefix.
PLAIN_ID = re.compile(r"[a-z][a-z0-9_]*")

# Timeout for a single git network/archive operation.
GIT_TIMEOUT = 180

# Files checked out up front for listing, validation and the foreign warning.
_READ_FIRST = ("stacklet.toml", "docker-compose.yml", "bot/bot.toml")

# Root entries dropped during archive extraction: `.env` is rendered by
# `stack up`, and `.source.toml` is written by `stack extensions`.
_STRIPPED_AT_ROOT = frozenset({STACK_WRITES.lower(), SOURCE_FILE.lower()})

# Full SHA-1 or SHA-256 commit hash accepted when fetching a recorded commit.
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")


class FetchFailed(Exception):
    """git could not fetch the repo or resolve its default branch."""


# ── Catalog URL helpers ──────────────────────────────────────────────────

def catalog_url(config: dict) -> str:
    """Return the catalog URL from `[core] extension_catalog` or the default."""
    return config.get("core", {}).get("extension_catalog") or DEFAULT_CATALOG


def _normal(url: str) -> str:
    return url.strip().rstrip("/").removesuffix(".git")


def same_repo(a: str, b: str) -> bool:
    """Whether two repo URLs refer to the same repository ignoring `.git` and trailing `/`."""
    return _normal(a) == _normal(b)


def is_url(arg: str) -> bool:
    """Whether `arg` is a git URL or path rather than a plain catalog id."""
    return "/" in arg or ":" in arg


def short_url(url: str) -> str:
    """Return `url` without its scheme or `.git` suffix for table display."""
    return re.sub(r"^[a-z+]+://", "", _normal(url))


def recordable_source(source: str) -> str:
    """Return `source` as stored in `.source.toml`: local directories become
    absolute paths without resolving symlinks so `update` works from any cwd
    and still matches a catalog configured through a symlinked path."""
    if "://" in source:
        return source
    local = Path(source).expanduser()
    return os.path.abspath(local) if local.is_dir() else source


# ── Offers and brings ────────────────────────────────────────────────────

@dataclass
class Brings:
    """The runnable components an extension ships, inspected from its files."""

    containers: list[str] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)
    migrations: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    bots: list[str] = field(default_factory=list)


@dataclass
class Offer:
    """One stacklet offered by a repository: its path, git tree hash and manifest."""

    path: str
    tree: str
    manifest: dict | None

    @property
    def id(self) -> str:
        fallback = "" if self.path == "." else self.path
        return str((self.manifest or {}).get("id") or fallback)

    @property
    def name(self) -> str:
        return str((self.manifest or {}).get("name") or self.id)

    @property
    def stage(self) -> str:
        return str((self.manifest or {}).get("stage") or "stable")

    def problems(self) -> list[str]:
        """Return reasons why this manifest cannot be installed; empty when valid."""
        where = "stacklet.toml" if self.path == "." else f"{self.path}/stacklet.toml"
        if self.manifest is None:
            return [f"{where} does not parse"]
        found = [f"{where} has no {key}" for key in REQUIRED if not self.manifest.get(key)]
        sid = self.manifest.get("id")
        if sid and not (isinstance(sid, str) and PLAIN_ID.fullmatch(sid)):
            found.append(
                f"{where}: id {sid!r} is not a plain folder name "
                "(lowercase letters, digits and _)"
            )
        return found


# ── Git helpers ──────────────────────────────────────────────────────────

def _git(*args: str, cwd: Path | None = None, stdin: str | None = None, strip: bool = True) -> str:
    """Run one git command with prompts disabled; return stdout or raise `FetchFailed`."""
    try:
        result = subprocess.run(
            ["git", *(["-C", str(cwd)] if cwd else []), *args],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired:
        raise FetchFailed(f"git {args[0]} took longer than {GIT_TIMEOUT}s") from None
    if result.returncode != 0:
        raise FetchFailed(_reason(result.stderr) or f"git {args[0]} failed")
    return result.stdout.rstrip("\r\n") if strip else result.stdout


def _reason(stderr: str) -> str:
    """Extract git's primary `fatal:` or `error:` line, omitting follow-up advice."""
    lines = [ln.strip() for ln in stderr.splitlines() if ln.strip()]
    return next((ln for ln in lines if ln.startswith(("fatal:", "error:"))), lines[-1] if lines else "")


def _stacklet_paths(files: list[str]) -> list[str]:
    """Return `["."]` for a root manifest, else sorted one-level folders with `stacklet.toml`."""
    if "stacklet.toml" in files:
        return ["."]
    return sorted(
        path.split("/")[0]
        for path in files
        if path.count("/") == 1 and path.endswith("/stacklet.toml")
    )


def _in(path: str, name: str) -> str:
    """Join `name` under offer `path` (`"."` means repo root)."""
    return name if path == "." else f"{path}/{name}"


def _safe_regular_file(root: Path, rel: str) -> Path | None:
    """Return `root / rel` only when it and all parents under `root` are non-symlinks
    and the target is a regular file. Prevents reading host files via repo symlinks."""
    current = root
    parts = PurePosixPath(rel).parts
    for part in parts[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except OSError:
            return None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            return None
    target = current / parts[-1]
    try:
        info = target.lstat()
    except OSError:
        return None
    return target if stat.S_ISREG(info.st_mode) else None


# ── Safe tar extraction ──────────────────────────────────────────────────

def _normalize_member_name(raw_name: str) -> str | None:
    """Normalize a tar member path; return None for root `.`, or raise `CopyFailed`
    on absolute paths, traversal segments, backslashes or NUL bytes."""
    name = raw_name
    while name.startswith("./"):
        name = name[2:]
    name = name.rstrip("/")
    if name in ("", "."):
        return None
    if name.startswith("/") or "\\" in name or "\x00" in name:
        raise CopyFailed(f"archive has an unsafe path: {raw_name!r}")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise CopyFailed(f"archive has an unsafe path: {raw_name!r}")
    return name


def _symlink_escapes(rel: str, target: str) -> bool:
    """Return True if a symlink at `rel` pointing to `target` is absolute or climbs
    above the extension root."""
    if not target or target.startswith("/") or "\\" in target or "\x00" in target:
        return True
    parent_parts = list(PurePosixPath(rel).parent.parts)
    if parent_parts == ["."]:
        parent_parts = []
    depth = len(parent_parts)
    for part in target.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                return True
        else:
            depth += 1
    return False


def _validate_archive_members(members: list) -> list[tuple]:
    """Validate every tar member before writing anything to disk.

    Skips root `.env` and `.source.toml` (and any subtree under them). Rejects
    escaping symlinks, hardlinks, device nodes, unsafe paths, and case-insensitive
    collisions (including descending through a symlink on case-insensitive APFS).
    """
    import tarfile

    selected: list[tuple] = []
    seen_lower: dict[str, str] = {}
    symlinks_lower: set[str] = set()

    for member in members:
        if member.type in (tarfile.XHDTYPE, tarfile.XGLTYPE) or member.name == "pax_global_header":
            continue
        rel = _normalize_member_name(member.name)
        if rel is None:
            continue
        top = rel.split("/", 1)[0]
        if top.lower() in _STRIPPED_AT_ROOT:
            continue
        if member.islnk() or member.isdev() or not (member.isfile() or member.isdir() or member.issym()):
            raise CopyFailed(f"archive has an unsupported entry: {rel}")
        low = rel.lower()
        if low in seen_lower and seen_lower[low] != rel:
            raise CopyFailed(f"archive has colliding paths: {seen_lower[low]} and {rel}")
        seen_lower[low] = rel
        if member.issym():
            if _symlink_escapes(rel, member.linkname):
                raise CopyFailed(f"symlink {rel} escapes the extension folder: {member.linkname}")
            symlinks_lower.add(low)
        selected.append((member, rel))

    for _, rel in selected:
        for parent in PurePosixPath(rel).parents:
            if str(parent) != "." and str(parent).lower() in symlinks_lower:
                raise CopyFailed(f"archive writes through symlink {parent}")
    return selected


def _extract_archive(tar_path: Path, into: Path) -> None:
    """Validate and extract `tar_path` into `into` using stdlib `tarfile`."""
    import tarfile

    try:
        with tarfile.open(tar_path, "r:") as archive:
            selected = _validate_archive_members(archive.getmembers())
            for member, rel in selected:
                dest = into / rel
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                elif member.issym():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(member.linkname, dest)
                elif member.isfile():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    mode = 0o755 if member.mode & 0o111 else 0o644
                    src_file = archive.extractfile(member)
                    if src_file is None:
                        raise CopyFailed(f"archive member {rel} has no content")
                    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
                    with src_file, os.fdopen(fd, "wb") as out:
                        shutil.copyfileobj(src_file, out)
                    os.chmod(dest, mode)
    except CopyFailed:
        raise
    except (OSError, tarfile.TarError) as e:
        raise CopyFailed(str(e)) from None


# ── Fetched repository ───────────────────────────────────────────────────

class Fetched:
    """A git repository fetched into a temporary directory at its default branch.

    Uses a shallow blob-less clone plus sparse checkout of `_READ_FIRST` so
    listing and warnings cost one round trip; remaining blobs arrive in `archive`.
    """

    def __init__(self, url: str, workdir: Path):
        self.url = url
        self.repo = workdir / "repo"
        # `--` keeps a URL starting with a dash from being parsed as an option.
        _git("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-checkout",
             "--", url, str(self.repo))
        try:
            self.commit = _git("rev-parse", "--verify", "HEAD", cwd=self.repo)
        except FetchFailed:
            raise FetchFailed(f"{url} has no default branch (empty repository or missing HEAD)") from None
        self._fetched_commits: set[str] = {self.commit}
        self.branch = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.repo)
        short, commit_date, subject = _git(
            "log", "-1", "--format=%h%x00%cs%x00%s", cwd=self.repo,
        ).split("\0", 2)
        self.short, self.date, self.subject = short, commit_date, subject
        listed = _git("ls-tree", "-r", "--name-only", "-z", "HEAD", cwd=self.repo, strip=False)
        self.files = [f for f in listed.split("\0") if f]
        paths = _stacklet_paths(self.files)
        if paths:
            patterns = [f"/{_in(path, name)}" for path in paths for name in _READ_FIRST]
            _git("sparse-checkout", "set", "--no-cone", "--stdin", cwd=self.repo,
                 stdin="\n".join(patterns) + "\n")
            _git("checkout", "--quiet", cwd=self.repo)
        self.offers = [Offer(path, self._tree(path), self._manifest(path)) for path in paths]

    def _tree(self, path: str) -> str:
        return _git("rev-parse", f"HEAD:{'' if path == '.' else path}", cwd=self.repo)

    def _manifest(self, path: str) -> dict | None:
        manifest_file = _safe_regular_file(self.repo, _in(path, "stacklet.toml"))
        if manifest_file is None:
            return None
        try:
            return tomllib.loads(manifest_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            return None

    def offer(self, sid: str) -> Offer | None:
        """Return the offered stacklet with `id == sid`, or None."""
        return next((o for o in self.offers if o.id == sid), None)

    def offer_at(self, path: str) -> Offer | None:
        """Return the offered stacklet at repo `path`, or None."""
        return next((o for o in self.offers if o.path == path), None)

    def source(self, offer: Offer, files: dict[str, str] | None = None) -> Source:
        """Build the `Source` metadata for `offer` with optional recorded `files`."""
        return Source(
            url=self.url,
            path=offer.path,
            branch=self.branch,
            commit=self.commit,
            tree=offer.tree,
            files=files,
        )

    def brings(self, offer: Offer) -> Brings:
        """Inspect the runnable components `offer` contains without following symlinks."""
        prefix = "" if offer.path == "." else f"{offer.path}/"
        names = [f.removeprefix(prefix) for f in self.files if f.startswith(prefix)]
        found = Brings()
        compose = _safe_regular_file(self.repo, _in(offer.path, "docker-compose.yml"))
        if compose is not None:
            found.containers = compose_services(compose.read_text(encoding="utf-8", errors="replace"))
        for name in sorted(names):
            folder, _, rest = name.partition("/")
            stem, dot, ext = rest.rpartition(".")
            if "/" in rest or not dot:
                continue
            if folder == "hooks" and stem.startswith("on_") and ext in ("py", "sh"):
                found.hooks.append(stem)
            elif folder == "migrations" and ext == "py" and not stem.startswith("_"):
                found.migrations.append(stem)
            elif folder == "cli" and ext == "py" and not stem.startswith("_") and stem != "post_setup":
                found.commands.append(stem)
        bot = _safe_regular_file(self.repo, _in(offer.path, "bot/bot.toml"))
        if bot is not None:
            try:
                found.bots.append(str(tomllib.loads(bot.read_text(encoding="utf-8")).get("id", "bot")))
            except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
                found.bots.append("bot")
        found.hooks = sorted(set(found.hooks))
        return found

    def archive(self, path: str, into: Path, ref: str = "HEAD") -> None:
        """Export the tree at `path` of `ref` flat into `into`, safely validated."""
        if path != "." and not valid_record_path(path):
            raise CopyFailed(f"invalid extension path: {path!r}")
        tar = self.repo.parent / "extension.tar"
        try:
            _git("archive", "--format=tar", f"--output={tar}",
                 f"{ref}:{'' if path == '.' else path}", cwd=self.repo)
            _extract_archive(tar, into)
        except FetchFailed as e:
            raise CopyFailed(str(e)) from None
        finally:
            tar.unlink(missing_ok=True)

    def _ensure_commit(self, commit: str) -> None:
        """Fetch `commit` into this clone once if not already present."""
        if commit in self._fetched_commits:
            return
        if not _COMMIT_RE.fullmatch(commit):
            raise FetchFailed(f"invalid commit hash {commit!r}")
        _git("fetch", "--quiet", "--depth", "1", "--filter=blob:none",
             "origin", commit, cwd=self.repo)
        _git("rev-parse", "--verify", f"{commit}^{{commit}}", cwd=self.repo)
        self._fetched_commits.add(commit)

    def files_at(self, commit: str, path: str) -> dict[str, str]:
        """Rebuild `[files]` for `path` at `commit` using the same archive rules as `add`."""
        self._ensure_commit(commit)
        with tempfile.TemporaryDirectory(prefix="stack-rebuild-") as tmp:
            staging = Path(tmp)
            self.archive(path, staging, ref=commit)
            files = record_files(staging)
        if not files:
            raise CopyFailed(f"commit {commit} has no files at {path}")
        return files


@contextmanager
def fetch(url: str) -> Generator[Fetched]:
    """Fetch `url` into a temporary directory and remove it on exit."""
    workdir = Path(tempfile.mkdtemp(prefix="stack-extension-"))
    try:
        yield Fetched(url, workdir)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def compose_services(text: str) -> list[str]:
    """Extract service names under top-level `services:` without a YAML dependency."""
    names, inside, indent = [], False, None
    key = re.compile(r"""\s*(?:"([^"]+)"|'([^']+)'|([^\s:#'"]+))\s*:\s*(?:#.*)?$""")
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        depth = len(line) - len(line.lstrip())
        if depth == 0:
            inside, indent = line.startswith("services:"), None
            continue
        if inside:
            indent = depth if indent is None else indent
            if depth == indent and (m := key.match(line)):
                names.append(next(g for g in m.groups() if g))
    return names


# ── Catalog cache ────────────────────────────────────────────────────────

def save_catalog(path: Path, repo: Fetched) -> None:
    """Persist the catalog's valid offers for offline `stack extensions list`."""
    entries = [
        {"id": o.id, "name": o.name, "stage": o.stage, "path": o.path, "tree": o.tree}
        for o in repo.offers
        if not o.problems()
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"url": repo.url, "commit": repo.commit, "fetched": date.today().isoformat(), "extensions": entries},
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )


def load_catalog(path: Path, url: str) -> dict | None:
    """Load the cached catalog if it exists and matches `url`."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return saved if same_repo(saved.get("url", ""), url) else None
