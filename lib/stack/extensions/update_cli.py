"""CLI orchestration for `stack extensions update`.

Called from `lib/stack/cli.py`'s thin `handle_extensions` dispatcher. Keeps
extension update flow, repo grouping, run-lock claiming, running-state guards,
leftover-staging checks and status output out of `cli.py`.

    from stack.extensions.update_cli import run_update
    run_update(stck, args)
"""

from __future__ import annotations

import contextlib
import dataclasses
import sys
from pathlib import Path

from .. import docker, runs
from ..prompt import GREEN, RED, RESET, TEAL, short_path
from .consent import NEEDS_YES, foreign_consent
from .repo import FetchFailed, catalog_url, fetch, same_repo
from .source import SOURCE_FILE, CopyFailed, FolderEdited, Source, edited_files, read_source, write_source
from .swap import leftover_incoming, replace

_BY_HAND = "installed by hand: stack extensions does not change it"
_EDITS_SHOWN = 5


def run_update(stck, args) -> None:
    """Update the named extensions, or all extensions installed via `add`.

    A refusal of one extension does not stop the others; exits 1 if any was
    refused. Extensions sharing a repo share one fetch of its default branch.
    """
    installed = {
        s["id"]: (Path(s["path"]), read_source(Path(s["path"])))
        for s in stck.discover()
        if s.get("source") == "extension"
    }
    wanted, refused = _select_for_update(stck, installed, args.ids)

    catalog = catalog_url(stck.config)
    containers_up: set[str] | None = None

    def running_containers(refresh: bool = False) -> set[str]:
        nonlocal containers_up
        if refresh or containers_up is None:
            containers_up = docker.ids_with_a_container_up()
        return containers_up

    for url, members in _by_repo(installed, wanted):
        ok = _update_from(stck, url, members, same_repo(url, catalog), args.yes, running_containers)
        if not ok:
            refused = True
    if refused:
        sys.exit(1)


def _select_for_update(
    stck, installed: dict[str, tuple[Path, Source | None]], ids: list[str],
) -> tuple[list[str], bool]:
    """Partition named (or all installed) extensions into updatable ones and refusals."""
    wanted: list[str] = []
    refused = False
    targets = list(dict.fromkeys(ids)) if ids else list(installed)
    for sid in targets:
        if not ids and installed[sid][1] is None:
            _update_line(sid, "installed by hand, not updated")
        elif reason := _pre_fetch_refusal(stck, sid, installed):
            _update_refused(sid, reason)
            refused = True
        else:
            wanted.append(sid)
    if not ids and not wanted and not refused:
        print("  No extensions installed with stack extensions add")
    return wanted, refused


def _pre_fetch_refusal(
    stck, sid: str, installed: dict[str, tuple[Path, Source | None]],
) -> str | None:
    if sid not in installed:
        return "not installed"
    folder, src = installed[sid]
    if src is None:
        return _BY_HAND
    if src.files_error:
        return src.files_error
    if not runs.is_held(stck.instance_dir, sid) and (leftovers := leftover_incoming(folder)):
        where = ", ".join(short_path(p) for p in leftovers)
        return (
            f"leftover files from an earlier update in {where}: "
            "move any files you want to keep back, then remove that folder"
        )
    return None


def _by_repo(
    installed: dict[str, tuple[Path, Source | None]], wanted: list[str],
) -> list[tuple[str, list[tuple[str, Path, Source]]]]:
    """Group wanted extensions by repo URL (in order) so each repo is fetched once."""
    groups: list[tuple[str, list[tuple[str, Path, Source]]]] = []
    for sid in wanted:
        folder, src = installed[sid]
        assert src is not None
        group = next((g for g in groups if same_repo(g[0], src.url)), None)
        if group is None:
            group = (src.url, [])
            groups.append(group)
        group[1].append((sid, folder, src))
    return groups


def _update_line(sid: str, text: str, mark: str = " ") -> None:
    print(f"  {mark}  {sid:<12} {text}")


def _update_refused(sid: str, reason: str, problems: list[str] | None = None) -> None:
    """Print one extension's refusal on stderr after flushing stdout."""
    sys.stdout.flush()
    print(f"  {RED}✗{RESET}  {sid:<12} {reason}", file=sys.stderr)
    for problem in problems or []:
        print(f"      {problem}", file=sys.stderr)


def _update_from(
    stck,
    url: str,
    members: list[tuple[str, Path, Source]],
    trusted: bool,
    yes: bool,
    running_containers,
) -> bool:
    """Fetch `url` once and update each member extension; return False if any was refused."""
    sys.stdout.flush()
    print(f"  Fetching {url}...", file=sys.stderr)
    with contextlib.ExitStack() as stack_ctx:
        try:
            repo = stack_ctx.enter_context(fetch(url))
        except FetchFailed as e:
            for sid, _, src in members:
                if src.files is None:
                    _update_refused(sid, "not updated", _missing_commit_problems(sid, src, trusted, str(e)))
                else:
                    _update_refused(sid, f"could not fetch {url}", [str(e)])
            return False
        results = [
            _update_one(stck, repo, sid, folder, src, trusted, yes, running_containers)
            for sid, folder, src in members
        ]
    return all(results)


def _update_one(
    stck, repo, sid: str, folder: Path, src: Source, trusted: bool, yes: bool, running_containers,
) -> bool:
    """Run checks and replace one extension, turning folder/copy errors into a per-extension refusal."""
    try:
        return _check_and_replace(stck, repo, sid, folder, src, trusted, yes, running_containers)
    except FolderEdited as e:
        _update_refused(sid, "not updated", _edited_problems(folder, e.files))
    except FetchFailed as e:
        _update_refused(sid, "not updated", _missing_commit_problems(sid, src, trusted, str(e)))
    except CopyFailed as e:
        _update_refused(sid, "not updated", [str(e)])
    except runs.AlreadyRunning:
        _update_refused(
            sid,
            "not updated",
            [f"another stack command is in progress for {sid}. Wait for it to finish, then try again."],
        )
    return False


def _running_problem(
    stck, sid: str, folder: Path, running_containers, *, refresh: bool = False,
) -> str | None:
    """Return a refusal reason if `sid` is currently running (host `.up` stamp or container)."""
    if (stck.instance_dir / ".stack" / f"{sid}.up").exists():
        return f"{sid} is running. Stop it first with: stack down {sid}"
    if docker.find_compose_file(folder) is not None and sid in running_containers(refresh=refresh):
        return f"{sid} is running. Stop it first with: stack down {sid}"
    return None


def _check_and_replace(
    stck, repo, sid: str, folder: Path, src: Source, trusted: bool, yes: bool, running_containers,
) -> bool:
    """Validate offer, hold run lock across running check/consent/swap, then replace `folder`."""
    offer = repo.offer_at(src.path)
    if offer is None:
        where = "a stacklet at its root" if src.path == "." else src.path
        _update_refused(sid, "not updated", [f"{repo.url} no longer has {where}"])
        return False
    if offer.tree == src.tree:
        if src.files is None:
            with runs.claim(stck.instance_dir, [sid]):
                rebuilt = repo.files_at(src.commit, src.path)
                if read_source(folder) != src:
                    raise CopyFailed(f"{SOURCE_FILE} changed or was removed while updating")
                write_source(folder, dataclasses.replace(src, files=rebuilt))
        _update_line(sid, "up to date")
        return True
    if problems := _update_problems(offer, sid):
        _update_refused(sid, "not updated", problems)
        return False

    with runs.claim(stck.instance_dir, [sid]):
        if running := _running_problem(stck, sid, folder, running_containers):
            _update_refused(sid, "not updated", [running])
            return False
        effective = (
            dataclasses.replace(src, files=repo.files_at(src.commit, src.path))
            if src.files is None
            else src
        )
        # Checked before any question so edits are refused immediately; `replace` checks again after.
        if edited := edited_files(folder, effective):
            raise FolderEdited(edited)

        consent = trusted or foreign_consent(stck, repo, offer, f"Update {sid}?", yes)
        if consent is None:
            _update_refused(sid, NEEDS_YES)
            return False
        if not consent:
            _update_line(sid, "not updated")
            return True

        if not (trusted or yes):
            if running := _running_problem(stck, sid, folder, running_containers, refresh=True):
                _update_refused(sid, "not updated", [running])
                return False

        replace(repo, offer, folder, effective, on_disk=src)

    _update_line(sid, f"updated to {repo.short}", f"{GREEN}✓{RESET}")
    if stck.is_installed(sid):
        print(f"     Apply the new code with: {TEAL}stack up {sid}{RESET}")
        if (folder / "bot" / "bot.toml").is_file():
            print(f"     Reload its bot with: {TEAL}stack restart core{RESET}")
    return True


def _missing_commit_problems(sid: str, src: Source, trusted: bool, detail: str) -> list[str]:
    target = sid if trusted else (src.url if src.path == "." else f"{src.url} {sid}")
    return [
        f"could not fetch installed commit {src.commit}: {detail}",
        f"Move the folder away and add the extension again with: stack extensions add {target}",
    ]


def _update_problems(offer, sid: str) -> list[str]:
    if problems := offer.problems():
        return [f"The new version cannot be installed: {p}" for p in problems]
    if offer.id != sid:
        return [f"The new version is called {offer.id}, not {sid}. Add it as a new extension."]
    return []


def _edited_problems(folder: Path, edited: list[str]) -> list[str]:
    more = len(edited) - _EDITS_SHOWN
    names = ", ".join(edited[:_EDITS_SHOWN]) + (f" and {more} more" if more > 0 else "")
    return [
        f"{short_path(folder)} was changed since it was installed: {names}",
        "Undo the change, or move the folder away and add the extension again.",
    ]
