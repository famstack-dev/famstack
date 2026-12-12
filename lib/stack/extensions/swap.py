"""Staging, installing and atomically replacing extension folders on disk.

Used by `stack.cli` (`install`, `leftover_incoming`) and
`stack.extensions.update_cli` (`replace`, `leftover_incoming`).
Staging writes into `.incoming/` inside the extension dir so discovery and the
bot runner never see a partial copy. `replace` verifies `.source.toml` and
recorded hashes again right before touching the folder, moves kept admin files
into staging, swaps the two folders atomically when the OS supports directory
exchange (`renameatx_np` on macOS, `renameat2` on Linux) with a two-rename
fallback, and holds back SIGINT, SIGHUP and SIGTERM across the swap.

    install(repo, offer, extension_dir)
    replace(repo, offer, folder, installed_source)
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import shutil
import signal
import sys
import tempfile
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .repo import Fetched, Offer
from .source import (
    SOURCE_FILE,
    STACK_WRITES,
    CopyFailed,
    FolderEdited,
    Source,
    edited_files,
    holds_files,
    kept_files,
    read_source,
    record_files,
)

# Staging directory inside the extension dir, two levels down from discovery.
INCOMING = ".incoming"

# OS constants for atomic directory exchange.
_DARWIN_AT_FDCWD = -2
_DARWIN_RENAME_SWAP = 0x00000002
_LINUX_AT_FDCWD = -100
_LINUX_RENAME_EXCHANGE = 2
_UNSUPPORTED_SWAP = frozenset({errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL})
_HELD_SIGNALS = (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)


# ── Signal deferral ──────────────────────────────────────────────────────

@contextmanager
def _signals_held() -> Generator[None]:
    """Defer SIGINT, SIGHUP and SIGTERM until the block completes, then re-deliver.

    Only the main thread can install signal handlers; worker threads yield
    unchanged. Signals ignored by the caller (`SIG_IGN`) stay ignored. Hard
    stops (`SIGKILL`, power loss) cannot be caught.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    received: list[int] = []
    previous: dict[int, object] = {}
    for sig in _HELD_SIGNALS:
        if signal.getsignal(sig) != signal.SIG_IGN:
            previous[sig] = signal.signal(sig, lambda signum, _frame: received.append(signum))
    try:
        yield
    finally:
        for sig, handler in previous.items():
            default = signal.default_int_handler if sig == signal.SIGINT else signal.SIG_DFL
            signal.signal(sig, handler if handler is not None else default)  # type: ignore[arg-type]
    if received:
        signal.raise_signal(received[0])


# ── Staging, leftovers and installing ────────────────────────────────────

def _as_copy_failed(e: BaseException) -> BaseException:
    return CopyFailed(str(e)) if isinstance(e, OSError) else e


def _remove_path(path: Path) -> None:
    """Remove `path` without following symlinks."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif os.path.lexists(path):
        path.unlink()


def _drop_incoming(into: Path) -> None:
    """Remove `into/.incoming` when empty; silently keep it if another copy uses it."""
    with contextlib.suppress(OSError):
        (into / INCOMING).rmdir()


def _drop_staging(staging: Path) -> None:
    """Remove a staging directory that holds no kept admin files, and `.incoming` if empty."""
    shutil.rmtree(staging, ignore_errors=True)
    _drop_incoming(staging.parent.parent)


def leftover_incoming(folder: Path) -> list[Path]:
    """Return leftover `.incoming/<id>-*` folders next to `folder` that hold files.

    Extension ids contain no hyphens, so `<id>-` matches only this extension's
    staging and rollback folders. Unreadable folders are included conservatively.
    """
    incoming = folder.parent / INCOMING
    if not _is_real_dir(incoming):
        return []
    try:
        entries = sorted(incoming.iterdir())
    except OSError:
        return []
    prefix = f"{folder.name}-"
    found: list[Path] = []
    for entry in entries:
        if not (entry.name.startswith(prefix) and _is_real_dir(entry)):
            continue
        try:
            if holds_files(entry):
                found.append(entry)
        except CopyFailed:
            found.append(entry)
    return found


def stage(repo: Fetched, offer: Offer, into: Path) -> Path:
    """Extract `offer` into a fresh staging directory under `into/.incoming` and
    write its `.source.toml` with `[files]`. Cleans up completely on failure."""
    staging: Path | None = None
    try:
        (into / INCOMING).mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{offer.id}-", dir=into / INCOMING))
        # mkdtemp creates 0700; containers mounting the extension dir may read as another user.
        staging.chmod(0o755)
        repo.archive(offer.path, staging)
        # Defense in depth in case a custom archive helper wrote either file.
        _remove_path(staging / STACK_WRITES)
        _remove_path(staging / SOURCE_FILE)
        source = repo.source(offer, record_files(staging))
        (staging / SOURCE_FILE).write_text(source.text(), encoding="utf-8")
        return staging
    except BaseException as e:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        _drop_incoming(into)
        raise _as_copy_failed(e) from None


def install(repo: Fetched, offer: Offer, into: Path) -> Path:
    """Install `offer` flat into `into/<id>/` with its `.source.toml`.

    Stages into `.incoming/` first and renames into place while holding stop
    signals. Removes `into` on failure if this call created it.
    """
    made = not into.exists()
    try:
        staging = stage(repo, offer, into)
    except BaseException:
        if made:
            shutil.rmtree(into, ignore_errors=True)
        raise
    with _signals_held():
        try:
            staging.rename(into / offer.id)
        except OSError as e:
            shutil.rmtree(staging, ignore_errors=True)
            if made:
                shutil.rmtree(into, ignore_errors=True)
            raise CopyFailed(str(e)) from None
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            if made:
                shutil.rmtree(into, ignore_errors=True)
            raise
        finally:
            _drop_incoming(into)
    return into / offer.id


# ── Planning and moving kept files ───────────────────────────────────────

def _is_real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _is_non_dir(path: Path) -> bool:
    return os.path.lexists(path) and not _is_real_dir(path)


def plan_moves(folder: Path, staging: Path, kept: list[str]) -> list[str]:
    """Compute relative paths to move from `folder` into `staging`.

    When both versions have a directory at a kept path, descends into it so the
    admin's files merge inside. Raises `CopyFailed` naming the first collision.
    """
    moves: list[str] = []
    for path in kept:
        if any(_is_non_dir(staging / p) for p in PurePosixPath(path).parents if str(p) != "."):
            raise CopyFailed(f"the new version has a file where {path} is")
        _plan_one(folder, staging, path, moves)
    return moves


def _plan_one(folder: Path, staging: Path, path: str, moves: list[str]) -> None:
    target = staging / path
    if not os.path.lexists(target):
        moves.append(path)
        return
    if not (_is_real_dir(target) and _is_real_dir(folder / path)):
        raise CopyFailed(f"the new version has a file where {path} is")
    try:
        entries = sorted(os.listdir(folder / path))
    except OSError as e:
        raise CopyFailed(f"cannot read {folder / path}: {e.strerror}") from None
    for name in entries:
        _plan_one(folder, staging, f"{path}/{name}", moves)


def _move_all(paths: list[str], source: Path, target: Path) -> None:
    """Move each relative path from `source` to `target`.

    On failure, moves already-moved entries back to `source`. If moving back
    also fails for any path, raises `CopyFailed` naming the stranded paths and
    `target` so the caller preserves `target`.
    """
    moved: list[str] = []
    try:
        for path in paths:
            (target / path).parent.mkdir(parents=True, exist_ok=True)
            (source / path).rename(target / path)
            moved.append(path)
    except BaseException as e:
        if stranded := _move_back(moved, target, source):
            reason = str(e) or type(e).__name__
            raise CopyFailed(
                f"{reason}. These files are still in {target}: {', '.join(stranded)}"
            ) from None
        raise


def _move_back(paths: list[str], source: Path, target: Path) -> list[str]:
    """Move `paths` back from `source` to `target` in reverse order; return any that failed."""
    stranded: list[str] = []
    for path in reversed(paths):
        try:
            (target / path).parent.mkdir(parents=True, exist_ok=True)
            (source / path).rename(target / path)
        except OSError:
            stranded.append(path)
    return sorted(stranded)


# ── Directory swap and rollback ──────────────────────────────────────────

def _exchange_dirs(a: Path, b: Path) -> bool:
    """Atomically exchange two directories in one syscall.

    Returns True when exchanged, False when the OS/filesystem does not support
    atomic exchange (or libc cannot be loaded), and raises `OSError` otherwise.
    """
    if sys.platform == "darwin":
        symbol, at_fdcwd, flag = "renameatx_np", _DARWIN_AT_FDCWD, _DARWIN_RENAME_SWAP
    elif sys.platform.startswith("linux"):
        symbol, at_fdcwd, flag = "renameat2", _LINUX_AT_FDCWD, _LINUX_RENAME_EXCHANGE
    else:
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        fn = getattr(libc, symbol, None)
    except OSError:
        return False
    if fn is None:
        return False
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(at_fdcwd, os.fsencode(a), at_fdcwd, os.fsencode(b), flag) == 0:
        return True
    err = ctypes.get_errno()
    if err in _UNSUPPORTED_SWAP:
        return False
    raise OSError(err, os.strerror(err), str(a), None, str(b))


def put_back(folder: Path, old_dir: Path | None, staging: Path, kept: list[str], error: OSError) -> str:
    """Undo a failed swap: restore `folder` from `old_dir` (if moved), move `kept`
    files back from `staging`, and delete `staging` only when every file returned.

    Returns the message to surface to the admin, naming every stranded file and
    where it sits if any undo step failed.
    """
    if old_dir is not None:
        try:
            (old_dir / folder.name).rename(folder)
        except OSError:
            if kept:
                return (
                    f"{error}. Could not undo it: the old folder is in "
                    f"{old_dir / folder.name}; these files are still in {staging}: "
                    f"{', '.join(kept)}"
                )
            _drop_staging(staging)
            return f"{error}. Could not undo it: the old folder is in {old_dir / folder.name}"
        # Failing to remove the empty wrapper must never skip restoring kept files.
        with contextlib.suppress(OSError):
            old_dir.rmdir()
    if stranded := _move_back(kept, staging, folder):
        return f"{error}. Could not undo it: these files are still in {staging}: {', '.join(stranded)}"
    _drop_staging(staging)
    return str(error)


def _swap_and_cleanup(folder: Path, staging: Path, moves: list[str]) -> None:
    """Swap `staging` into `folder`, then remove the old folder."""
    try:
        exchanged = _exchange_dirs(folder, staging)
    except OSError as e:
        raise CopyFailed(put_back(folder, None, staging, moves, e)) from None

    if exchanged:
        shutil.rmtree(staging, ignore_errors=True)
        _drop_incoming(folder.parent)
        return

    _two_rename_swap(folder, staging, moves)


def _two_rename_swap(folder: Path, staging: Path, moves: list[str]) -> None:
    """Fallback swap when the OS/filesystem does not support atomic directory exchange."""
    old_dir: Path | None = None
    try:
        old_dir = Path(tempfile.mkdtemp(prefix=f"{folder.name}-old-", dir=staging.parent))
        folder.rename(old_dir / folder.name)
    except OSError as e:
        if old_dir is not None:
            with contextlib.suppress(OSError):
                old_dir.rmdir()
        raise CopyFailed(put_back(folder, None, staging, moves, e)) from None
    try:
        staging.rename(folder)
    except OSError as e:
        raise CopyFailed(put_back(folder, old_dir, staging, moves, e)) from None

    shutil.rmtree(old_dir, ignore_errors=True)
    _drop_incoming(folder.parent)


def replace(
    repo: Fetched,
    offer: Offer,
    folder: Path,
    installed: Source,
    *,
    on_disk: Source | None = None,
) -> Path:
    """Replace the installed extension in `folder` with `offer`, preserving kept files.

    Re-reads `.source.toml` and re-checks recorded file hashes after staging (catching
    any change made while a question waited). Moves kept files into staging and swaps
    directories with SIGINT, SIGHUP and SIGTERM held back. Raises `FolderEdited` or
    `CopyFailed` without losing kept files or leaving partial state behind.
    """
    staging = stage(repo, offer, folder.parent)
    try:
        current = read_source(folder)
        if current is None or current != (on_disk or installed):
            raise CopyFailed(f"{SOURCE_FILE} changed or was removed while updating")
        if edited := edited_files(folder, installed):
            raise FolderEdited(edited)
        moves = plan_moves(folder, staging, kept_files(folder, installed))
    except BaseException as e:
        _drop_staging(staging)
        raise _as_copy_failed(e) from None

    with _signals_held():
        try:
            _move_all(moves, folder, staging)
        except CopyFailed:
            raise
        except BaseException as e:
            _drop_staging(staging)
            raise _as_copy_failed(e) from None
        _swap_and_cleanup(folder, staging, moves)
    return folder
