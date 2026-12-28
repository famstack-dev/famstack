"""Moving a checkout from one release to the next.

A release is a git tag. Updating is therefore four questions: which tags
exist, which one are we on, what does the jump change, and what has to be
restarted because of it. This module answers them. The CLI does the
talking, the confirming and the restarting.

The awkward part is not git, it is the admin's own edits. A tag switch
refuses to run over them, so the update sets them aside and puts them
back, and when the release touched the same lines it has to say so
clearly rather than leave someone staring at a conflict.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path


# ── Versions ─────────────────────────────────────────────────────────────

_VERSION_RE = re.compile(
    r"v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)"
    r"(?:-(?P<label>[0-9A-Za-z]+)(?:\.(?P<num>\d+))?)?$"
)


def version_key(tag: str) -> tuple:
    """Sort key for a release tag, newest last.

    The tuple has a fixed shape so any two tags compare without raising:
    a tag that is not a version sorts below every one that is, rather
    than crashing a listing because someone tagged `nightly`.

    A prerelease ranks below the release it leads to, so `v0.3.0` wins
    over `v0.3.0-beta.3`, and prerelease numbers compare as numbers, so
    beta.10 is newer than beta.9.
    """
    match = _VERSION_RE.match(tag.strip())
    if not match:
        return (0, 0, 0, 0, 0, "", 0)
    label = match.group("label") or ""
    return (
        1,
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
        0 if label else 1,
        label,
        int(match.group("num") or 0),
    )


def is_release(tag: str) -> bool:
    """Whether a tag names a version this module can order."""
    return version_key(tag)[0] == 1


def is_prerelease(tag: str) -> bool:
    """Whether a tag carries a prerelease label, as `v0.5.0-beta.1` does."""
    match = _VERSION_RE.match(tag.strip())
    return bool(match and match.group("label"))


def latest_tag(tags) -> str | None:
    """The newest release among these tags, or None if there is none."""
    releases = [t for t in tags if is_release(t)]
    return max(releases, key=version_key) if releases else None


# `git describe --tags --always --dirty` appends `-<n>-g<sha>` past a tag
# and `-dirty` for an unclean tree. A tag may itself contain hyphens
# (`v0.5.0-beta.1`), so the suffixes are taken off the end, in that order.
_DESCRIBE_SUFFIX_RE = re.compile(r"(-\d+-g[0-9a-f]+)?(-dirty)?$")


def release_at(describe: str) -> str:
    """The release a `git describe` string sits on or past, or "".

    Past a tag counts as on it: a branch 161 commits after v0.4.1 runs
    a final release, not a pre-release. A bare commit, or a tag that is
    not a version, is no release.
    """
    tag = _DESCRIBE_SUFFIX_RE.sub("", describe.strip())
    return tag if is_release(tag) else ""


def offered_tag(tags, describe: str) -> str | None:
    """The release `stack update` moves to and `stack doctor` announces.

    A final release only, unless the checkout already runs a pre-release:
    then the newest release of all, pre-releases included, so a beta
    tester moves from beta to beta and on to the final. A family on a
    final release is never offered a beta; naming one (`stack update
    v0.5.0-beta.1`) stays the way in. `describe` is the checkout's
    position as `running_version` reads it, so both commands agree on
    what "already runs a pre-release" means.
    """
    releases = [t for t in tags if is_release(t)]
    if not is_prerelease(release_at(describe)):
        releases = [t for t in releases if not is_prerelease(t)]
    return max(releases, key=version_key) if releases else None


def running_version(describe: str, constant: str) -> str:
    """What this checkout is, rather than what the source says it is.

    `VERSION` in `lib/stack/version.py` is the last number a human typed, and
    between tags it names every tree since: a checkout 102 commits past
    beta.3 still calls itself beta.3. `git describe --tags --dirty`
    answers exactly the right question, comparing the working tree
    against the commit a tag points at, so the distance, the commit and
    an unclean tree all come out in one string.

    Three cases. Sitting on the tag, the tag is the whole answer. Past
    it, git's own string is. And in the window where the release gate has
    bumped the constant but not yet tagged, the two disagree and both are
    reported, because hiding either one is a lie.
    """
    if not describe:
        return constant
    position = describe.lstrip("v")
    if position == constant:
        return constant
    if position.startswith(constant):
        return position
    return f"{constant} (checkout at {describe})"


# ── What a jump makes stale ──────────────────────────────────────────────

def _is_framework(path: str) -> bool:
    """A path every stacklet depends on, whatever it declares."""
    return path.startswith("lib/") or path == "stack"


def touches_framework(changed_paths) -> bool:
    """Whether a jump changes code every stacklet runs on."""
    return any(_is_framework(p) for p in changed_paths)


def touched_stacklets(changed_paths) -> set[str]:
    """The stacklets a jump changes files inside, running or not."""
    return {
        p.split("/")[1]
        for p in changed_paths
        if p.startswith("stacklets/") and p.count("/") >= 2
    }


def restart_targets(changed_paths, running) -> list[str]:
    """Which running stacklets a jump leaves stale.

    A stacklet is stale when the release changed a file inside it, and
    every stacklet is stale when the release changed the framework they
    all run on. Stacklets that are not running stay that way: they pick
    the release up whenever they are next started.
    """
    if touches_framework(changed_paths):
        return sorted(running)
    return sorted(touched_stacklets(changed_paths) & set(running))


def migrations_in(paths) -> list[tuple[str, str, str]]:
    """The migration files among these paths, as `(stacklet, number, name)`."""
    from .migrations import migration_file
    return [m for m in map(migration_file, paths) if m]


def migrations_left_behind(removed_paths, applied) -> list[tuple[str, str, str]]:
    """Migrations this instance's data has had that a target release lacks.

    `removed_paths` are the files the jump deletes, `applied` takes a
    stacklet id and returns the numbers recorded as applied in its data.
    Moving to a release older than one of these leaves its code reading
    data it never wrote.
    """
    return [m for m in migrations_in(removed_paths) if m[1] in applied(m[0])]


def stale_stacklets(revisions, running, changes_since) -> list[str]:
    """Running stacklets whose code the checkout has moved past.

    `revisions` maps a stacklet id to the commit its containers were
    built from, read from the OCI `org.opencontainers.image.revision`
    label. A stacklet is stale when commits since then changed files
    inside it or under `lib/`, which is the same rule a release uses:
    anything looser nags about a release that never touched it.

    A stacklet with no revision is left alone. Containers built before
    the label existed, or from an upstream image that carries someone
    else's revision, cannot answer the question, and an unknown answer
    is not a problem to report.
    """
    stale = []
    for stacklet_id in sorted(running):
        revision = revisions.get(stacklet_id)
        if not revision:
            continue
        if restart_targets(changes_since(revision), {stacklet_id}):
            stale.append(stacklet_id)
    return stale


# ── The checkout ─────────────────────────────────────────────────────────

class Checkout:
    """The git working tree the stack runs from.

    Every method reports rather than raises, because the caller is a CLI
    that has to turn a git failure into a sentence an admin can act on.
    """

    def __init__(self, root: Path):
        self.root = Path(root)

    def _run(self, *args: str) -> tuple[int, str, str]:
        result = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True, text=True, timeout=180,
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()

    # ── Where we are ──

    def is_git(self) -> bool:
        code, out, _ = self._run("rev-parse", "--is-inside-work-tree")
        return code == 0 and out == "true"

    def tags(self) -> list[str]:
        code, out, _ = self._run("tag")
        return out.splitlines() if code == 0 else []

    def current_tag(self) -> str | None:
        """The tag HEAD sits exactly on, or None when it sits past one."""
        code, out, _ = self._run("describe", "--tags", "--exact-match")
        return out if code == 0 else None

    def describe(self) -> str:
        """Human position: a tag, a tag plus commits, or a bare SHA.

        `--dirty` because uncommitted work is part of the answer: a tree
        one edit away from a tag is not that tag, and the difference is
        exactly what someone comparing an instance to a release needs.
        """
        code, out, _ = self._run("describe", "--tags", "--always", "--dirty")
        return out if code == 0 else ""

    def describe_of(self, commit: str) -> str:
        """The position of `commit`, as `describe` says it for HEAD: a
        tag, a tag plus commits, or the bare SHA. Empty when git does not
        know the commit.

            checkout.describe_of("f5834a67")   # "v0.4.0-rc.1"
        """
        code, out, _ = self._run("describe", "--tags", "--always", commit)
        return out if code == 0 else ""

    def commit_of(self, ref: str) -> str:
        """The full commit that `ref` names (a tag, a short commit,
        `HEAD`), or empty when git does not know it.

            checkout.commit_of("f5834a67")   # "f5834a67c0…"
        """
        code, out, _ = self._run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        return out if code == 0 else ""

    def short_commit(self) -> str:
        """The short commit HEAD is at, or "unknown" without git or outside
        a git tree. Every container keeps it as its `stack.commit` label."""
        try:
            code, out, _ = self._run("rev-parse", "--short", "HEAD")
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        return out if code == 0 else "unknown"

    def commits_ahead_of(self, ref: str) -> int:
        """How many commits HEAD carries that `ref` does not."""
        code, out, _ = self._run("rev-list", "--count", f"{ref}..HEAD")
        return int(out) if code == 0 and out.isdigit() else 0

    def contains(self, ref: str) -> bool:
        """Whether HEAD already includes that ref.

        True for anyone working past the newest release: on a branch, on
        main, or on a tag with commits after it. Moving them "up" to that
        release would be a move backwards.
        """
        code, _, _ = self._run("merge-base", "--is-ancestor", ref, "HEAD")
        return code == 0

    def is_dirty(self) -> bool:
        """Tracked files with uncommitted changes.

        Untracked files do not count. git carries them across a checkout
        untouched unless the target tag ships a file of the same name, in
        which case it refuses loudly and the caller relays that.
        """
        _, out, _ = self._run("status", "--porcelain", "--untracked-files=no")
        return bool(out)

    def dirty_paths(self) -> list[str]:
        """Paths of the tracked files that differ from HEAD.

        Porcelain pads each line with two status columns and a space.
        Splitting on whitespace rather than slicing a fixed offset keeps
        the first path intact, whose leading column is a space and is the
        easiest character in the output to lose.
        """
        _, out, _ = self._run("status", "--porcelain", "--untracked-files=no")
        return [line.split(maxsplit=1)[1] for line in out.splitlines() if line.strip()]

    def untracked_copies_of(self, commit: str) -> list[str]:
        """Paths of the untracked files that are copies of the file of
        `commit` at the same path. A copy is a regular file in both, with
        the same exec bit and equal content. Ignored files and files that
        git tracks are never listed. An empty list when git fails.

        Git writes the worktree before the index. A checkout that stopped
        in between leaves the target's new files untracked, and the next
        checkout refuses them as "in the way". These are those files. A
        file someone made is not listed, because it differs from the
        commit's file. A link is not listed, because it is no regular
        file.

            untracked_copies_of("v0.4.0-rc.1")   # ["stacklets/docs/NOTES.md"]
        """
        # git's -z lists keep each name as it is, a leading space too.
        # A stripped list could name a tracked file instead of the
        # untracked one.
        untracked = self._paths("ls-files", "--others", "--exclude-standard", "-z")
        tracked = set(self._paths("ls-files", "-z"))
        theirs = self._regular_files_of(commit)
        # The paths go to git on stdin, one per line. A large list would not
        # fit as arguments. That input is not plain: git unquotes
        # a line that starts with a double quote and drops a carriage
        # return at its end. A line break ends a line. Git reads each such
        # name as another file or refuses the whole input. Such a name is
        # never a copy, and git's refusal names it instead.
        candidates = [path for path in untracked
                      if path in theirs and path not in tracked
                      and not path.startswith('"') and "\n" not in path and "\r" not in path
                      and self._same_mode(path, theirs[path][0])]
        if not candidates:
            return []
        code, out, _ = self._raw("hash-object", "--stdin-paths",
                                 stdin="".join(f"{path}\n" for path in candidates))
        hashes = out.splitlines()
        if code != 0 or len(hashes) != len(candidates):
            return []
        return [path for path, sha in zip(candidates, hashes) if theirs[path][1] == sha]

    def _same_mode(self, path: str, mode: str) -> bool:
        """Whether the file at `path` is a regular file, not a link, with
        the exec bit of the git `mode` ("100755" or "100644"). A file whose
        mode someone changed is not git's own leftover."""
        on_disk = self.root / path
        if on_disk.is_symlink() or not on_disk.is_file():
            return False
        return bool(on_disk.stat().st_mode & 0o111) == (mode == "100755")

    def _regular_files_of(self, commit: str) -> dict[str, tuple[str, str]]:
        """The regular files of `commit` (mode 100644 or 100755), each
        path with its mode and blob: `{"README.md": ("100644", "9daeafb…")}`.
        Empty when git fails. A link (120000) and a submodule are left
        out."""
        code, out, _ = self._raw("ls-tree", "-r", "-z", commit)
        if code != 0:
            return {}
        files = {}
        for entry in out.split("\0"):
            if "\t" not in entry:
                continue
            meta, path = entry.split("\t", 1)
            mode, kind, sha = meta.split()
            if kind == "blob" and mode in ("100644", "100755"):
                files[path] = (mode, sha)
        return files

    def _paths(self, *args: str) -> list[str]:
        """The paths of a git command with `-z`, each as git wrote it.
        Empty when git fails."""
        code, out, _ = self._raw(*args)
        return [path for path in out.split("\0") if path] if code == 0 else []

    def _raw(self, *args: str, stdin: str = "") -> tuple[int, str, str]:
        """Like `_run`, with `stdin` as git's input and the output as git
        wrote it. `_run` strips its output, which changes the first name
        of a `-z` list that starts with a space."""
        result = subprocess.run(
            ["git", "-C", str(self.root), *args], input=stdin,
            capture_output=True, text=True, timeout=180,
        )
        return result.returncode, result.stdout, result.stderr

    # ── What changes ──

    def changed_paths(self, old: str, new: str) -> list[str]:
        code, out, _ = self._run("diff", "--name-only", old, new)
        return out.splitlines() if code == 0 else []

    def added_paths(self, old: str, new: str) -> list[str]:
        """Files `new` has and `old` does not. A rename counts as a removal
        and an addition, because a migration file is never renamed."""
        code, out, _ = self._run("diff", "--name-only", "--no-renames",
                                 "--diff-filter=A", old, new)
        return out.splitlines() if code == 0 else []

    def removed_paths(self, old: str, new: str) -> list[str]:
        """Files `old` has and `new` does not."""
        code, out, _ = self._run("diff", "--name-only", "--no-renames",
                                 "--diff-filter=D", old, new)
        return out.splitlines() if code == 0 else []

    def log_subjects(self, old: str, new: str) -> list[str]:
        code, out, _ = self._run("log", "--format=%s", f"{old}..{new}")
        return out.splitlines() if code == 0 else []

    # ── Moving ──

    def fetch_tags(self) -> tuple[bool, str]:
        """Bring in every remote's tags, not just the default remote's.

        A contributor works from a fork, where `origin` is their copy and
        the releases live on the remote they added. Fetching the default
        remote would offer them whatever their fork happens to be tagged
        with, usually nothing, and call it the newest release.
        """
        code, _, err = self._run("fetch", "--all", "--tags", "--quiet")
        return code == 0, err

    def remotes(self) -> list[str]:
        """Remote names, in the order git lists them."""
        code, out, _ = self._run("remote")
        return out.splitlines() if code == 0 else []

    def branch(self) -> str | None:
        """The branch HEAD is on, or None when detached.

        A tag checkout is detached, and a fresh clone is not. The update
        has something different to say to each: one is a developer mid
        work, the other is someone who has never left `main`.
        """
        code, out, _ = self._run("symbolic-ref", "--short", "-q", "HEAD")
        return out if code == 0 and out else None

    def position(self) -> str:
        """The ref to come back to if the update has to be wound back.

        A branch name when HEAD is on one, so restoring it moves the tree
        and not the branch pointer. A commit otherwise, which covers both
        a tag checkout and a detached HEAD past one.
        """
        return self.branch() or self._run("rev-parse", "HEAD")[1]

    def force_checkout(self, ref: str) -> tuple[bool, str]:
        """Restore `ref`, discarding whatever is in the way.

        Only ever used to undo this command's own half-applied move. The
        admin's edits are in the stash at that point, so what gets thrown
        away is a conflicted merge of two things we still have.
        """
        code, out, err = self._run("checkout", "--force", ref)
        return code == 0, (err or out)

    def checkout(self, ref: str) -> tuple[bool, str]:
        code, out, err = self._run("checkout", ref)
        return code == 0, (err or out)

    def stash(self) -> bool:
        """Set local edits aside. False when there was nothing to set."""
        code, out, _ = self._run("stash", "push", "-m", "stack update")
        return code == 0 and "No local changes" not in out

    def stash_pop(self) -> tuple[bool, str]:
        """Put them back. On conflict git keeps the entry, so the edit is
        recoverable and the message says how."""
        code, out, err = self._run("stash", "pop")
        return code == 0, "\n".join(part for part in (err, out) if part)

    def has_stash(self) -> bool:
        _, out, _ = self._run("stash", "list")
        return bool(out)
