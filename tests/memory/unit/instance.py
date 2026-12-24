"""Memory's test instance: a running memory, the one way a test reaches it.

Forgejo is a bare repository in a temporary directory, which is all Forgejo
is to git. A clone of it is the curator's; another is a person editing in
Forgejo's web editor. `curator_serving` serves the curator's HTTP API over
the curator's card store, `door_serving` is core's card door on this Mac,
and `running_memory` runs all of it, where a host command and a command in
a container find it:

    with running_memory(tmp_path, {LIST: CAMPING}) as memory:
        ...
        assert memory.text(LIST) == ...

Memory's own tests get it as the fixture `memory` (`conftest.py`); another
module's tests import `running_memory` from here.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from stack.stacklet_code import load
from tests import bot_runner
from tests.springfield import make_stack, write_instance
from tests.memory.unit.dsl import Commit, Memory, Person

_REPO = Path(__file__).resolve().parents[3]
# The card write token the curator and the host share in these tests.
TOKEN = "cards-write-token"

# How many curator cycles `wait_until_pushed` runs before it leaves a write
# waiting. One cycle pushes what waits; the others leave room for a push
# that load held past its budget once more.
PUSH_CYCLES = 5


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def version_of(text: str) -> str:
    """What Forgejo calls a file's `sha`: the git blob id of its bytes."""
    return subprocess.run(["git", "hash-object", "--stdin"], input=text, check=True,
                          capture_output=True, text=True).stdout.strip()


class Forgejo:
    """The memory repository as Forgejo holds it: a bare repository.

    Each read of it (`head`, `new_commits`, `changed`, `message`, `file`)
    first calls `before_read`. `running_memory` points that at
    `RunningMemory.wait_until_pushed`, so a test reads a write once its push
    arrived, however long load held the push."""

    def __init__(self, root: Path):
        self.repo = root / "forgejo" / "memory.git"
        self.repo.parent.mkdir(parents=True)
        git(self.repo.parent, "init", "-q", "--bare", "-b", "main", self.repo.name)
        # The commit `main` was at when the test began: what it counts as
        # new comes after it.
        self.start = ""
        self.before_read: Callable[[], None] = lambda: None

    def seed(self, by: str, subject: str, files: dict[str, str], *,
             at: str | None = None) -> None:
        """The repository's first commit, by `by`, made `at` that time when
        given; what a test then counts as new starts after it."""
        commit_as(clone_of(self, self.repo.parent / "first"), by, subject, files, at=at,
                  pull=False)
        self.began()

    def restore(self, bundle: Path) -> None:
        """The repository's history as a git bundle of it holds it, its
        `main` where the bundle's is; what a test counts as new starts
        after it."""
        git(self.repo, "fetch", "-q", str(bundle), "main:main")
        self.began()

    def began(self) -> None:
        self.start = git(self.repo, "rev-parse", "main")

    def head(self) -> str:
        """The commit `main` is at."""
        self.before_read()
        return git(self.repo, "rev-parse", "main")

    def new_commits(self) -> list[str]:
        """`author | committer | subject` of every commit since the test
        began, oldest first."""
        self.before_read()
        out = git(self.repo, "log", "--reverse", "--format=%an <%ae> | %cn <%ce> | %s",
                  f"{self.start}..main")
        return out.splitlines() if out else []

    def changed(self) -> list[str]:
        """The paths every commit since the test began touched, sorted."""
        self.before_read()
        out = git(self.repo, "diff", "--name-only", f"{self.start}..main")
        return sorted(out.splitlines()) if out else []

    def message(self, ref: str = "main") -> str:
        self.before_read()
        return git(self.repo, "log", "-1", "--format=%B", ref)

    def file(self, path: str) -> str | None:
        """The file as Forgejo holds it, its line endings as they are."""
        self.before_read()
        found = subprocess.run(["git", "-C", str(self.repo), "show", f"main:{path}"],
                               capture_output=True)
        return found.stdout.decode("utf-8") if found.returncode == 0 else None

    def goes_down(self) -> None:
        self.repo.rename(self.repo.with_name("memory.git.down"))

    def comes_back(self) -> None:
        self.repo.with_name("memory.git.down").rename(self.repo)


def clone_of(forgejo: Forgejo, at: Path) -> Path:
    git(at.parent, "clone", "-q", str(forgejo.repo), at.name)
    git(at, "config", "user.name", "nobody")
    git(at, "config", "user.email", "nobody@example")
    return at


def commit_as(clone: Path, who: str, subject: str, files: dict[str, str], *,
              at: str | None = None, pull: bool = True, committer: str | None = None) -> None:
    """One commit by `who` in a clone of their own, pushed to Forgejo; made
    `at` that time (`2026-10-02T10:00:00`) when given, now when not.
    `committer` is the account that wrote it when that is not `who` (a bot
    writing in a person's name, ADR-015). `pull=False` for a clone of a
    repository with no commit yet."""
    if pull:
        git(clone, "pull", "-q", "--ff-only")
    for path, text in files.items():
        (clone / path).parent.mkdir(parents=True, exist_ok=True)
        (clone / path).write_text(text, encoding="utf-8")
    git(clone, "add", "-A")
    when = {"GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at} if at else {}
    if committer:
        when |= {"GIT_COMMITTER_NAME": committer, "GIT_COMMITTER_EMAIL": f"{committer}@simpson"}
    subprocess.run(["git", "-C", str(clone), "-c", f"user.name={who}", "-c", f"user.email={who}@simpson",
                    "commit", "-q", "-m", subject], check=True, capture_output=True,
                   env={**os.environ, **when})
    git(clone, "push", "-q", "origin", "HEAD:main")



def stop(server) -> None:
    """Stop `server` now, and close its socket.

    `shutdown` returns once the server's loop sees it, at its next poll,
    half a second away, which every test that stops an instance would wait
    for twice. A connection wakes the loop, which checks for the shutdown
    before it takes a request; it is repeated until the shutdown is seen,
    since one made just before it would be taken as a request instead.
    """
    stopping = threading.Thread(target=server.shutdown)
    stopping.start()
    while stopping.is_alive():
        with contextlib.suppress(OSError):
            socket.create_connection(server.server_address[:2], timeout=1).close()
        stopping.join(0.02)
    server.server_close()

@contextlib.contextmanager
def curator_serving(store, token: str, *,
                    on_write: Callable[[str], bool] | None = None,
                    sync: Callable | None = None,
                    media: Path | None = None, language: str = "en") -> Iterator[str]:
    """The curator's HTTP API over `store` on a free port, as the curator
    serves it. It has the cards, the card editor and the card store's routes.
    Yields its address.

    `sync` is what `POST /sync` runs, the store's own by default. `media` is
    the media store it serves files from. `language` is the household's, for
    the labels of tags."""
    from stacklets.memory.card_edit import CardEditor
    from stacklets.memory.cards import StoreAPI
    from stacklets.memory.cards_api import CardsAPI, serve

    server = serve(CardsAPI(vault=store.repo, media=media, language=language), host="127.0.0.1", port=0,
                   editor=CardEditor(store=store, token=token),
                   store_api=StoreAPI(store, token=token, on_write=on_write, sync=sync))
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        stop(server)


# A card's history at the curator: `cards/<card id>/versions`.
_HISTORY = re.compile(r"^cards/[^/]+/versions$")


@contextlib.contextmanager
def door_serving(curator: str, faults: set[str] | None = None) -> Iterator[int]:
    """Core's card door on this Mac: `/cards/api/<path>` passed on to the
    curator's API at `curator` by core's own rules (`cards_page`: which
    paths go through and which headers go with them). Its port.

    `faults` names the curator's answers that are a server fault while the
    name is in it: `"versions"` for a card's history
    (`RunningMemory.history_fails`)."""
    faults = set() if faults is None else faults
    cards_page = load(_REPO / "stacklets" / "core",
                      _REPO / "stacklets" / "core" / "tools-server" / "cards_page.py")

    class Door(BaseHTTPRequestHandler):
        def _pass_on(self) -> None:
            parts = urlsplit(self.path)
            path = parts.path.removeprefix("/cards/api/")
            if "versions" in faults and self.command == "GET" and _HISTORY.match(path):
                return self._answer(500, {"content-type": "application/json"},
                                    b'{"reason": "unknown", "detail": "the history could not be read"}')
            url = (cards_page.upstream(path, dict(parse_qsl(parts.query)), curator,
                                       routes=cards_page.MAC_ROUTES)
                   if self.command == "GET" else
                   cards_page.write_upstream(self.command, path, curator))
            if url is None:
                return self._answer(404, {}, b'{"detail": "Not Found"}')
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
            passed = urllib.request.Request(url, data=body, method=self.command,
                                            headers=cards_page.forwarded(
                                                {k.lower(): v for k, v in self.headers.items()}))
            try:
                with urllib.request.urlopen(passed) as r:
                    self._answer(r.status, r.headers, r.read())
            except urllib.error.HTTPError as e:
                self._answer(e.code, e.headers, e.read())

        def _answer(self, status: int, headers, body: bytes) -> None:
            self.send_response(status)
            for name, value in headers.items():
                if name.lower() in ("content-type", "etag"):
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_PATCH = do_POST = _pass_on

        def log_message(self, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        stop(server)


class RunningMemory:
    """The memory as its commands reach it, and as a test reads it back.

    People act through it: `memory.person("marge")` runs `./stack` commands
    as Marge, on an instance whose memory this is (`stack`). What they see
    is read back from Forgejo, where every write lands: the commits since
    the test began (`new_commits`, `authors`, `committers`, `trailers`), a
    page (`page`, or `text` for one that may not be there). Each of these
    reads first waits until the curator pushed what waits in its clone
    (`wait_until_pushed`), so it sees a write whose push load held past
    its budget. The states a test starts from are set through it too:
    `edited_in_forgejo`, and
    `forgejo_down()` and `history_fails()` for the time a block runs.

    `config` is what `./stack` hands a host command (the data dir, stack.toml's
    `[core] cards_port` at core's door, the card write token); `environ` is
    what a command in the curator's or the bot runner's container has in its
    environment (the curator's address, the token, the clone, the server
    name); `vault` is the curator's clone, where the host reads people and
    lists; `curator` the address of the curator's API.
    """

    def __init__(self, root: Path, forgejo: Forgejo, vault: Path, store, *,
                 server_name: str | None, mirrored: bool):
        self.root, self.forgejo, self.vault, self.store = root, forgejo, vault, store
        self.server_name = server_name
        # What the curator's mirror answers for each write: whether the wiki
        # and the agent's mount show it yet.
        self.mirrored = mirrored
        self.history = Memory(forgejo.repo)
        self.curator = ""
        # The answers core's door turns into a server fault (`history_fails`).
        self.door_faults: set[str] = set()
        self.config: dict = {}
        self.environ: dict = {}
        # The model the curator's commands ask, and the day they read, if set.
        self.model = NOWHERE
        self.today = ""

    @property
    def media(self) -> Path:
        """The memory's media store (`MEDIA_ARCHIVE_DIR`), whose files the
        curator's API serves."""
        return self.root / "memory" / "media"

    def keeps_file(self, path: str, data: bytes, **record: object) -> None:
        """The media store keeps `data` at `path` (`2026/11/<event id>.pdf`),
        with the `.json` beside it the capture writes (`record`: its
        `filename`, `mime`, `size`, docs/memory-format.md § Media)."""
        file = self.media / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        file.with_suffix(".json").write_text(json.dumps(record), encoding="utf-8")

    @property
    def calls_log(self) -> Path:
        """Where the compile records what each model call cost
        (`WIKI_CALLS_LOG`): the file core renders for the bot runner and the
        curator names for its own compiles, in the curator's state dir."""
        return self.root / "memory" / "curator" / "wiki-calls.jsonl"

    def calls(self) -> list[dict]:
        """The compile's records of its model calls, oldest first."""
        if not self.calls_log.exists():
            return []
        return [json.loads(ln) for ln in self.calls_log.read_text(encoding="utf-8").splitlines()]

    @property
    def api(self):
        """The curator's API as memory's own code reaches it (`MemoryAPI`):
        what a migration and the memory bot's commands write through."""
        from stack.memory import MemoryAPI
        return MemoryAPI(self.curator, token=TOKEN, where="the curator")

    # ── People ──

    @functools.cached_property
    def stack(self):
        """The Stack `./stack` builds for this instance: its stack.toml names
        core's card door and the Matrix server, its secrets the card write
        token, as `stack up memory` leaves them."""
        return self.stack_with()

    def stack_with(self, core: str = ""):
        """The Stack of `stack`, with `core` (TOML lines) added to its
        stack.toml's `[core]`, such as `shared_bucket = "home"`. It writes
        the same instance files, so a test uses this one or `stack`."""
        port = self.config["stack"]["core"]["cards_port"]
        instance = write_instance(self.root, server_name=self.server_name, data_dir=self.root,
                                  core=f"cards_port = {port}\n{core}",
                                  secrets={"memory__CARDS_WRITE_TOKEN": TOKEN})
        return make_stack(instance)

    def person(self, name: str) -> Person:
        """`name`, running `./stack` commands on this instance as themselves."""
        return Person(name, self.stack, self.root)

    # ── What Forgejo holds ──

    def text(self, path: str) -> str:
        """The file as Forgejo has it now, "" when it is not there."""
        return self.forgejo.file(path) or ""

    def wait_until_pushed(self) -> None:
        """Wait until the curator pushed every commit waiting in its clone to
        Forgejo, by running its next cycle as the curator does; called
        before each read of Forgejo.

        A write is pushed before the curator answers, within the store's
        network budget. A push that load holds past it leaves the write
        waiting in the clone, answered as pending, and the curator's next
        cycle sends it. So every reader of Forgejo here calls this first,
        and a test reads what a write made, not how fast its push was.

        Each try is one cycle (`POST /sync`), at most PUSH_CYCLES. A
        Forgejo a test keeps down or refusing on purpose is still without
        the write after them; this returns, and the test reads what Forgejo
        has. Nothing waiting costs one `GET /pending` and no cycle.
        """
        if not self.api.pending().waiting:
            return
        for _ in range(PUSH_CYCLES):
            if (synced := self.api.sync()).state == "ok" and not synced.waiting:
                return

    def page(self, path: str) -> str:
        """The page as Forgejo has it now; reading one that is not there fails the test."""
        self.wait_until_pushed()
        return self.history.page(path)

    def pages(self, under: str) -> dict[str, str]:
        """Every page Forgejo holds below the folder `under`, by its path."""
        self.wait_until_pushed()
        listed = git(self.forgejo.repo, "ls-tree", "-r", "--name-only", "main", "--", under)
        return {path: self.forgejo.file(path) or "" for path in listed.splitlines()
                if path.endswith(".md")}

    def new_commits(self) -> list[Commit]:
        """Every commit since the test began, oldest first, by its author."""
        self.wait_until_pushed()
        return self.history.new_commits()

    def authors(self) -> list[str]:
        """Who each commit since the test began is by: `marge <marge@simpson>`."""
        self.wait_until_pushed()
        return self.history.authors()

    def committers(self) -> list[str]:
        """The account that wrote each commit since the test began."""
        self.wait_until_pushed()
        return self.history.committers()

    def trailers(self, key: str) -> list[str]:
        """The `key:` trailer of each commit since the test began, "" for none."""
        self.wait_until_pushed()
        return self.history.trailers(key)

    # ── States a test starts from ──

    def edited_in_forgejo(self, files: dict[str, str], *, removed: tuple[str, ...] = (),
                          by: str = "marge", subject: str = "an edit in Forgejo",
                          at: str | None = None, pulled: bool = True,
                          committer: str | None = None) -> str:
        """`files` written and `removed` taken out by `by` in Forgejo's web
        editor, or pushed from a clone of theirs, in one commit made `at`
        that time when given; then pulled by the curator, as Forgejo's push
        notice has it do, unless `pulled=False`. `committer` names the
        account that wrote it, when that is not `by` (a bot's rebuild in a
        person's name). The commit `main` is at."""
        person = self.forgejo.repo.parent / f"{by}-in-forgejo"
        if not person.exists():
            clone_of(self.forgejo, person)
        for path in removed:
            git(person, "pull", "-q", "--ff-only")
            git(person, "rm", "-q", "--", path)
        commit_as(person, by, subject, files, at=at, committer=committer)
        if pulled:
            self.store.sync()
        return self.forgejo.head()

    @property
    def brain(self) -> Path:
        """The wiki's working copy, as the curator and the bot runner find it."""
        return self.root / "memory" / "brain"

    def for_the_curators_loop(self) -> None:
        """What the curator's loop needs beside its API: the wiki's repository
        in Forgejo (a bare repository) with the curator's clone of it at
        `brain`, and the curator's remote on both clones, named as the
        curator names it. Each part is made when it is missing, so a setup
        that stopped halfway is finished by the next call."""
        from stacklets.memory.bot.curator import CURATOR_REMOTE

        bare = self.forgejo.repo.parent / "brain.git"
        if not (bare / "HEAD").exists():
            git(bare.parent, "init", "-q", "--bare", "-b", "main", bare.name)
        if not (self.brain / ".git").exists():
            self.brain.mkdir(parents=True, exist_ok=True)
            git(self.brain, "init", "-q", "-b", "main")
        if not git(self.brain, "rev-list", "-n1", "--all"):
            git(self.brain, "-c", "user.name=memory-curator", "-c", "user.email=curator@local",
                "commit", "-q", "--allow-empty", "-m", "brain")
        for clone, remote in ((self.brain, bare), (self.vault, self.forgejo.repo)):
            if CURATOR_REMOTE not in git(clone, "remote").split():
                git(clone, "remote", "add", CURATOR_REMOTE, str(remote))
        if subprocess.run(["git", "-C", str(bare), "rev-parse", "--verify", "--quiet", "main"],
                          capture_output=True).returncode != 0:
            git(self.brain, "push", "-q", CURATOR_REMOTE, "main")

    def curators_loop(self, step: str, *, timeout: float = 600, quiet_secs: str = "0") -> str:
        """The curator's loop (`curator.Cycle`) taking `step` in a process of
        its own, with the environment its container has; what it logged.

        `boot` is its start; `turns` is turn after turn until it is quiet:
        the memory mirrored, its views compiled to the head with the model,
        nothing running; `forced` is `turns` where the turns taken while boxes are written ask for
        a compile at once; `night` asks for the nightly sweep, as `stack
        memory wiki update --all` does, then turns until quiet, and fails
        unless the night worked. The quiet window is set to nothing, as
        `[memory]` can set it, and the nightly sweep runs only when asked.
        A step that takes longer than `timeout` seconds fails; a real model
        takes minutes per page."""
        self.for_the_curators_loop()
        environ = {**_curator_environ(self.root, self, model=self.model),
                   "WIKI_REBUILD_QUIET_SECS": quiet_secs, "WIKI_NIGHTLY": "",
                   **({"STACK_TODAY": self.today} if self.today else {})}
        done = subprocess.run([sys.executable, "-s", str(_CURATORS_LOOP), str(_REPO), step],
                              env=environ, capture_output=True, text=True, timeout=timeout)
        if done.returncode != 0:
            raise AssertionError(f"the curator's {step} failed:\n{done.stdout}{done.stderr}")
        return done.stdout + done.stderr

    def on_day(self, day: str) -> None:
        """The curator and the bot runner's commands read today as `day`
        (`2026-10-01`) from now on: the clock is the one stand-in for time
        (`STACK_TODAY`, `stack.clock`)."""
        settings = self.root / "bot-runner" / "settings.json"
        values = json.loads(settings.read_text(encoding="utf-8"))
        values["environ"]["STACK_TODAY"] = day
        settings.write_text(json.dumps(values), encoding="utf-8")
        self.today = day

    @contextlib.contextmanager
    def history_fails(self) -> Iterator[None]:
        """A card's history, asked on this Mac through core's door, is a
        server fault (500) while the block runs; every other answer is as
        the curator gives it."""
        self.door_faults.add("versions")
        try:
            yield
        finally:
            self.door_faults.discard("versions")

    @contextlib.contextmanager
    def forgejo_down(self) -> Iterator[None]:
        """Forgejo does not answer while the block runs; it is back after."""
        self.forgejo.goes_down()
        try:
            yield
        finally:
            self.forgejo.comes_back()

    # ── What the bots wrote ──

    @property
    def written(self) -> list[list[str]]:
        """The paths of each commit a bot wrote since the test began, oldest
        first, each commit's sorted as git lists them: what reached the
        memory through the curator, without what people edited in Forgejo."""
        out = git(self.forgejo.repo, "log", "--reverse", "--no-renames", "--format=%x01%cn",
                  "--name-only", f"{self.forgejo.start}..main")
        found = []
        for record in out.split("\x01")[1:]:
            committer, *paths = record.split()
            if committer.endswith("-bot"):
                found.append(paths)
        return found

    @property
    def commits(self) -> list[tuple[str, str, str]]:
        """(path, author, message) of each commit since the test began,
        oldest first; the path is the first file it changed."""
        # \x01 and \x02 mark records and fields: `git` strips its output, and
        # Python counts \x1c to \x1f as whitespace.
        out = git(self.forgejo.repo, "log", "--reverse", "--format=%x01%an%x02%B%x02",
                  "--name-only", f"{self.forgejo.start}..main")
        found = []
        for record in out.split("\x01")[1:]:
            author, message, files = record.split("\x02")
            found.append((files.split()[0] if files.split() else "", author, message.strip()))
        return found


# ── The bot runner ───────────────────────────────────────────────────────

# Where nothing answers: the default for a service a test stands no one in for.
NOWHERE = "http://127.0.0.1:9"
_CURATORS_LOOP = Path(__file__).with_name("curators_loop.py")


def _curator_environ(root: Path, host: RunningMemory, *, model: str) -> dict[str, str]:
    """What memory's compose file gives the curator's container, under the
    data dir `root`; every service a test does not stand in for at an
    address where nothing answers. `PYTHONPATH` is the framework, which
    the container mounts at `/app`; the curator starts its commands with
    its own interpreter, as here."""
    home = root / "curator-home"
    home.mkdir(parents=True, exist_ok=True)
    data = root / "memory"
    return {**{k: v for k, v in host.environ.items() if v},
            "PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "LANG": "C.UTF-8",
            "PYTHONPATH": str(_REPO / "lib"),
            "BRAIN_REPO_DIR": str(data / "brain"), "MEDIA_ARCHIVE_DIR": str(data / "media"),
            "CURATOR_STATE_DIR": str(data / "curator"), "DIARY_STATE_DIR": str(data / "diary"),
            "AIBOX_STATE_DIR": str(data / "aibox"),
            "TRANSCRIPT_DIR": str(root / "core" / "transcripts"),
            "MATRIX_HOMESERVER": NOWHERE, "WHISPER_URL": NOWHERE, "TIMEZONE": "UTC", "TZ": "UTC",
            "CODE_URL": NOWHERE, "OPENAI_URL": model, "OPENAI_KEY": "k",
            "AI_DEFAULT_MODEL": "stand-in", "LANGUAGE": "en", "SHARED_BUCKET": "family",
            "WIKI_AUTO_REBUILD": "true", "STACK_COMMIT": "9a5bdc9"}


def _bot_runner_environ(root: Path, host: RunningMemory, *, model: str,
                        paperless: str) -> dict[str, str]:
    """What core renders into the bot runner's environment for the
    archivist and memory, every service a test does not stand in for at
    an address where nothing answers; `PYTHONPATH` is the framework, which
    core mounts at `/app`; `BRAIN_REPO_DIR` the wiki's working copy under
    the data dir, where the curator mirrors the memory (`RunningMemory.brain`);
    `WIKI_CALLS_LOG` the compile's record of its model calls
    (`RunningMemory.calls_log`)."""
    home = root / "bot-runner" / "home"
    home.mkdir(parents=True)
    return {**{k: v for k, v in host.environ.items() if v},
            "PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "LANG": "C.UTF-8",
            "PYTHONPATH": str(_REPO / "lib"),
            "OPENAI_URL": model, "OPENAI_KEY": "k", "AI_DEFAULT_MODEL": "stand-in",
            "LANGUAGE": "en", "SHARED_BUCKET": "family", "TIMEZONE": "UTC",
            "PAPERLESS_URL": paperless, "PAPERLESS_TOKEN": "t",
            "MATRIX_HOMESERVER": NOWHERE, "STACK_COMMIT": "9a5bdc9",
            "BRAIN_REPO_DIR": str(host.brain),
            "WIKI_CALLS_LOG": str(host.calls_log)}


# ── The brain ────────────────────────────────────────────────────────────

def views(brain: Path) -> dict[str, str]:
    """Every view the wiki compile wrote into `brain`, by path, as written."""
    return {p.relative_to(brain).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(brain.rglob("*.md"))
            if p.read_text(encoding="utf-8").startswith("---\nview:")}


# ── The instance ─────────────────────────────────────────────────────────

@contextlib.contextmanager
def running_memory(root: Path, files: dict[str, str], *, server_name: str | None = "simpson",
                   mirrored: bool = True, seeded_by: str = "homer",
                   seeded_as: str = "the Simpsons", model: str = NOWHERE,
                   paperless: str = NOWHERE, seeded_at: str | None = None,
                   history: Path | None = None) -> Iterator[RunningMemory]:
    """Forgejo holding `files`, committed by `seeded_by` as `seeded_as` (at
    `seeded_at`, when given), or the history of a git bundle (`history`) in
    place of them; the curator's
    clone under `root` as the data dir has it (`<root>/memory/vault`), the
    curator's API over its card store, core's door to it on this Mac, and
    the bot runner.

    `server_name` is the Matrix server's name, None for an instance whose
    stack.toml names none; `mirrored` is what the curator's mirror answers
    for each write. `model` is the chat completions API the bot runner's
    commands ask (its `/v1` address), `paperless` Paperless's address."""
    from stacklets.memory.card_check import CardCheck
    from stacklets.memory.cards import CardStore

    forgejo = Forgejo(root)
    if history:
        forgejo.restore(history)
    else:
        forgejo.seed(seeded_by, seeded_as, files, at=seeded_at)
    (root / "memory").mkdir(parents=True, exist_ok=True)
    vault = clone_of(forgejo, root / "memory" / "vault")
    store = CardStore(vault, remote="origin", server_name=server_name or "", check=CardCheck())
    host = RunningMemory(root, forgejo, vault, store, server_name=server_name, mirrored=mirrored)
    with curator_serving(store, TOKEN, on_write=lambda commit: host.mirrored,
                         media=host.media) as curator, \
            door_serving(curator, host.door_faults) as port:
        host.curator = curator
        forgejo.before_read = host.wait_until_pushed
        host.config = {
            "data_dir": str(root),
            "stack": {"core": {"cards_port": port},
                      **({"messages": {"server_name": server_name}} if server_name else {})},
            "secrets": {"memory__CARDS_WRITE_TOKEN": TOKEN}}
        host.environ = {"MEMORY_API_URL": curator, "CARDS_WRITE_TOKEN": TOKEN,
                        "MEMORY_VAULT_DIR": str(vault), "MATRIX_SERVER_NAME": server_name or ""}
        host.model = model
        runner = bot_runner.install(root, _bot_runner_environ(root, host, model=model,
                                                              paperless=paperless),
                                    extensions=root / "extensions")
        # The household's zone is UTC here, as it is in the curator and the
        # bot runner: a command run in this process counts days as they do,
        # and the commits it makes (git reads `TZ`) carry UTC, whatever zone
        # the Mac running the tests is in.
        with pytest.MonkeyPatch.context() as zone, bot_runner.on_path(runner):
            zone.setenv("TIMEZONE", "UTC")
            zone.setenv("TZ", "UTC")
            yield host
