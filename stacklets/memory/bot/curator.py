"""Curator: keeps the family's memory in step with Forgejo, and does its nightly work.

Runs as the container `stack-memory-curator` (own slim image, see
`curator.Dockerfile`). It holds the memory's clone and is the memory's one
writer (ADR-019). It serves the cards API, and its loop has four jobs:

1. **Pull and push.** Forgejo tells the curator of a push (`POST /push`), and
   the poll finds a push whose notice never came.
2. **Card ids, on every push.** A file pushed without a `card_id` gets its id
   from the memory bot in one commit (`give_ids_since`). A file with an id
   that another file carries (a note copied by hand) gets a new one the same
   way.
3. **AI boxes, after the quiet period.** The short texts the AI writes on the
   memory pages (`curator_boxes`) wait until the memory stood still for
   WIKI_REBUILD_QUIET_SECS. A burst of filings costs one writing.
4. **The night.** At WIKI_NIGHTLY local time it archives ticked list items,
   compiles the diary and writes the due boxes.

Lists and diary run as a child process, because a wedged AI call must end
with the child and not inside this loop. A failure is logged, and the next
night tries again.

Settings (rendered from stack.toml):

    WIKI_REBUILD_QUIET_SECS  the quiet period, [memory] wiki_rebuild_quiet_secs
    WIKI_NIGHTLY             "HH:MM" local, "" disables, [memory] wiki_nightly
    AI_OFF                   "true" while [ai] provider = "none"
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

# The framework is in `/app` (the image mounts `lib/stack` there). The
# curator is the container's main script, so it says once where the
# stacklets are, and imports memory's modules as the package
# `stacklets.memory` (`stack.stacklet_code`).
sys.path.insert(0, "/app")  # stack.* framework
from stack.stacklet_code import import_stacklets  # noqa: E402

import_stacklets([Path(__file__).resolve().parents[2]])

from loguru import logger  # noqa: E402
from stack import clock  # noqa: E402
from stack.memory import MEMORY_BOT  # noqa: E402
from stack.migrations import Migrations, unmigrated, until_migrated  # noqa: E402
from stack.vault import DEFAULT_SHARED_BUCKET  # noqa: E402
from stacklets.memory.bot.call_costs import CALLS_LOG  # noqa: E402
from stacklets.memory.bot.curator_boxes import Boxes  # noqa: E402
from stacklets.memory.card_check import CardCheck  # noqa: E402
from stacklets.memory.cards import CardStore, Put, StoreAPI, StoreError, Sync  # noqa: E402
from stacklets.memory.lib import (  # noqa: E402
    SEED_TITLE,
    authenticated_remote,
    card_ids_for,
    ensure_vault_cloned,
    is_auth_failure,
    seed_files,
    vault_remote_url,
)

POLL_SECS = int(os.environ.get("CURATOR_POLL_SECS", "30"))
# How often a curator held for memory's migrations looks again.
MIGRATIONS_POLL_SECS = 5
# The memory stacklet's files.
MEMORY_STACKLET = Path(__file__).resolve().parents[1]
QUIET_SECS = int(os.environ.get("WIKI_REBUILD_QUIET_SECS", "180"))
NIGHTLY = os.environ.get("WIKI_NIGHTLY", "03:30").strip()

# Memory's commands, which the curator runs in a process of their own:
# `/stacklets/memory/bot/cli_entrypoint.py` in its container, beside this file.
ENTRYPOINT = str(MEMORY_STACKLET / "bot" / "cli_entrypoint.py")
# The record of what each AI call cost, in the state dir (`calls_log`).
CALLS_FILE = "wiki-calls.jsonl"

# The memory commit up to which every pushed card has its id.
CARD_IDS_SHA_NAME = "last-card-ids-sha"

# Hard ceiling on one nightly command. The diary of a large room on a slow
# local model stays well under this. Anything longer is a wedged AI call.
COMMAND_TIMEOUT_SECS = 3600

# Left by Forgejo's notice of a push to the memory repo (`POST /push` on
# the cards API): the next turn starts at once.
PUSH_TRIGGER_NAME = "pushed"

# The curator's own git remote. `origin` belongs to the host plane
# (hooks and the host CLI reach Forgejo on a localhost/LAN port); this
# container reaches it on the stack network. One working copy serves
# two network planes, so each plane gets its own remote instead of
# fighting over origin's URL.
CURATOR_REMOTE = "curator"


# ── When to work ─────────────────────────────────────────────────────────

class Debounce:
    """The quiet period: `observe(head, now)` is True once the same head has
    been seen unchanged for `quiet_secs`.

        quiet = Debounce(180)
        quiet.observe("a1b2", now=0)      # False: a new head
        quiet.observe("a1b2", now=180)    # True
    """

    def __init__(self, quiet_secs: float):
        self.quiet_secs = quiet_secs
        self._head: str | None = None
        self._since = 0.0

    def observe(self, head: str, now: float) -> bool:
        if head != self._head:
            self._head, self._since = head, now
            return False
        return (now - self._since) >= self.quiet_secs


def request_push(state_dir: Path) -> None:
    """Leave the push trigger: Forgejo says the memory repo moved."""
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / PUSH_TRIGGER_NAME).write_text(str(time.time()), encoding="utf-8")


def _pushed(state_dir: Path) -> bool:
    """Take a pending push trigger; True when one was there."""
    try:
        (state_dir / PUSH_TRIGGER_NAME).unlink()
        return True
    except OSError:
        return False


async def sleep_until_tick(secs: float, state_dir: Path, slice_secs: float = 1.0) -> None:
    """Sleep up to `secs`, and end early when a push trigger lands. The sleep
    is sliced, because a push must be seen within about a second."""
    deadline = time.monotonic() + secs
    while time.monotonic() < deadline and not _pushed(state_dir):
        await asyncio.sleep(min(slice_secs, max(deadline - time.monotonic(), 0.0)))


def nightly_due(nightly: str, last_run_date: str, now_local: time.struct_time) -> bool:
    """True when the night's work should run: a valid HH:MM is
    configured, we're past it, and it has not run today."""
    if not nightly or ":" not in nightly:
        return False
    try:
        hour, minute = (int(x) for x in nightly.split(":", 1))
    except ValueError:
        return False
    today = time.strftime("%Y-%m-%d", now_local)
    if last_run_date == today:
        return False
    return (now_local.tm_hour, now_local.tm_min) >= (hour, minute)


# ── Remotes and sync reporting ───────────────────────────────────────────


def curator_remote() -> str | None:
    """The memory's remote URL on the container plane, from the environment, or None.

    Read fresh on every call rather than captured at boot. This is also the
    recovery path for a credential Forgejo has since rejected. A value
    cached at startup would only hand back the rejected one. The service
    name in `CODE_URL` keeps the container independent of the Mac's address,
    which a DHCP lease can change.
    """
    code_url = os.environ.get("CODE_URL", "")
    admin_user = os.environ.get("MATRIX_ADMIN_USER", "")
    admin_password = os.environ.get("MATRIX_ADMIN_PASSWORD", "")
    if not (code_url and admin_user and admin_password):
        return None
    return authenticated_remote(vault_remote_url(code_url), admin_user, admin_password)


def report_vault_sync(result: Sync, *, waited: int) -> Sync:
    """Log how the memory's clone stands against Forgejo after a cycle.

    Quiet while all is well. `waited` is how many commits waited before
    the cycle, so a delivery is said once, when it happens.
    """
    count = len(result.pending)
    waiting = f"{count} change{'s' if count != 1 else ''} wait in the clone"
    if result.state == "ok":
        if waited:
            logger.info("[curator] vault: pushed {} change(s) that waited for Forgejo", waited)
    elif result.state == "unreachable" and is_auth_failure(result.detail):
        logger.error("[curator] vault: Forgejo rejected the credentials, {} until they are "
                     "refreshed ({})", waiting, result.detail)
    elif result.state == "unreachable":
        logger.warning("[curator] vault: Forgejo unreachable, {} ({})", waiting, result.detail)
    elif result.state == "refused":
        logger.warning("[curator] vault: Forgejo refused the push, {} ({})", waiting, result.detail)
    elif result.state == "diverged":
        logger.error("[curator] vault: the clone and Forgejo diverged and {} for a person to "
                     "decide; nothing is pushed or reset until then ({})", waiting, result.detail)
    else:
        logger.warning("[curator] vault: {}", result.detail)
    return result


# ── The clone ────────────────────────────────────────────────────────────

class Vault:
    """The curator's clone of the memory, and the card store that writes it.

    The store is the clone's one writer (ADR-019 §3). Every change to the
    memory becomes a commit here, pushed to Forgejo before the writer is
    answered. `sync` is the cycle's half. It makes the clone when there is
    none and gives a new memory its seed. Then it pulls what Forgejo has and
    pushes what waited.

    The bind-mounted repo belongs to the host user. A private
    GIT_CONFIG_GLOBAL satisfies git's dubious-ownership check, and no shared
    config is touched.
    """

    def __init__(self, path: Path, *, server_name: str = "",
                 shared_bucket: str = DEFAULT_SHARED_BUCKET, seeds: Path | None = None):
        self.path = path
        # What a new memory is given as its first commit (`seed_files`).
        self.shared_bucket, self.seeds = shared_bucket, seeds
        self._env = {**os.environ, "GIT_CONFIG_GLOBAL": "/tmp/curator-gitconfig"}
        # `quotePath = false`: by default git writes a path that is not
        # ASCII ("Einkauf für Oma.md") as a quoted escape in `ls-files` and
        # `diff`. No reader finds a card under that name.
        Path("/tmp/curator-gitconfig").write_text(
            "[safe]\n\tdirectory = *\n[core]\n\tquotePath = false\n", encoding="utf-8",
        )
        self.store = CardStore(path, remote=CURATOR_REMOTE, server_name=server_name,
                               git_env={"GIT_CONFIG_GLOBAL": "/tmp/curator-gitconfig"},
                               check=CardCheck(shared_bucket=shared_bucket))

    def _run(self, *args: str) -> str | None:
        result = subprocess.run(
            ["git", "-C", str(self.path), *args],
            capture_output=True, text=True, env=self._env,
        )
        if result.returncode != 0:
            logger.debug("[curator] git {} failed: {}", args[0], result.stderr.strip())
            return None
        return result.stdout

    async def head(self) -> str | None:
        out = await asyncio.to_thread(self._run, "rev-parse", "HEAD")
        return out.strip() if out else None

    async def sync(self) -> Sync:
        """Pull what Forgejo has and push what waited, through the store.

        Never fatal. Forgejo briefly unreachable means the tick is
        skipped and everything keeps serving what is on disk, and the
        writes of the meantime wait in the clone. Anything short of
        progress is logged where an operator sees it.
        """
        return await asyncio.to_thread(self.sync_now)

    def sync_now(self) -> Sync:
        """`sync`, in the calling thread: what the API's `POST /sync` runs."""
        if not (self.path / ".git").exists() and (missing := self._clone()):
            return report_vault_sync(missing, waited=0)
        self._seed_if_new()
        waited = len(self.store.pending())
        result = self.store.sync()
        if (result.state == "unreachable" and is_auth_failure(result.detail)
                and self._refresh_remote()):
            # The rejected credential may simply be the one we cached at
            # boot. Re-derive from the current environment and try once
            # more, then stop: a second failure is a real one.
            result = self.store.sync()
        return report_vault_sync(result, waited=waited)

    def _clone(self) -> Sync | None:
        """Clone the memory from Forgejo; a `Sync` saying why not, None once it is there."""
        url = curator_remote()
        if not url:
            return Sync("missing", detail="no Forgejo address or admin credentials here to clone "
                                          "the memory with: `stack up memory` renders them")
        if not ensure_vault_cloned(self.path, url):
            return Sync("missing", detail="the memory's repository is not in Forgejo yet, or "
                                          "cannot be cloned from it: `stack up memory` makes it")
        self.ensure_remote(CURATOR_REMOTE, url)
        logger.info("[curator] vault: cloned the memory to {}", self.path)
        return None

    def _seed_if_new(self) -> None:
        """Give a memory with no commit yet its seed, as its first commit."""
        try:
            if not self.store.is_new():
                return
            seeds = seed_files(self.seeds, shared_bucket=self.shared_bucket)
            written = self.store.commit([Put(path, text, base="") for path, text in seeds.items()],
                                        by=MEMORY_BOT, kind="seed", title=SEED_TITLE)
        except StoreError as e:
            logger.error("[curator] vault: the new memory was not given its seed: {}", e)
            return
        logger.info("[curator] vault: gave the new memory its seed, {} file(s){}", len(seeds),
                    ", waiting for Forgejo" if written.pending else "")

    def _refresh_remote(self) -> bool:
        url = curator_remote()
        if not url:
            return False
        self.ensure_remote(CURATOR_REMOTE, url)
        return True

    def ensure_remote(self, name: str, url: str) -> None:
        """Idempotently point the named remote at `url` (add on first boot)."""
        if self._run("remote", "set-url", name, url) is None:
            self._run("remote", "add", name, url)


# ── The night's commands ─────────────────────────────────────────────────

async def compile_diary() -> bool:
    """One diary pass over the memories room.

    The compiler re-reads the whole room every time, because a reply or an
    edit arriving tonight can belong to an entry from years back. A reader
    that walked forward from a watermark would never attach it. Re-reading
    is affordable because what each message cost is on file. The nightly
    pays for recordings and readings that are new and reuses the rest.
    """
    return await _run_command("diary", "compiling the diary")


async def archive_lists() -> bool:
    """Move yesterday's ticked list items into each list's archive."""
    return await _run_command("lists", "archiving ticked list items")


async def _run_command(command: str, what: str) -> bool:
    """Run one entrypoint command in a child process; True when it succeeded.
    The child's lines go to the log as they come."""
    logger.info("[curator] {}", what)
    # Starting the child and waiting on it are separate failure modes, and
    # only the second one has a child to kill.
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, ENTRYPOINT, command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env={**os.environ, CALLS_LOG: calls_log()},
        )
    except Exception as e:
        logger.warning("[curator] {} failed to start: {}", command, e)
        return False

    async def follow() -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            if line := raw.decode(errors="replace").strip():
                logger.info("[curator] {}", line[:200])
        await proc.wait()

    try:
        await asyncio.wait_for(follow(), timeout=COMMAND_TIMEOUT_SECS)
    except TimeoutError:
        proc.kill()
        logger.warning("[curator] {} timed out after {}s", command, COMMAND_TIMEOUT_SECS)
        return False
    except Exception as e:
        logger.warning("[curator] {} failed: {}", command, e)
        return False
    if proc.returncode != 0:
        logger.warning("[curator] {} ended with exit code {}", command, proc.returncode)
        return False
    logger.info("[curator] {} done", command)
    return True


def curator_state_dir() -> Path:
    """The curator's own data dir: what it remembers between turns."""
    return Path(os.environ.get("CURATOR_STATE_DIR", "/data/memory/curator"))


def calls_log() -> str:
    """Where a command it runs records what each AI call cost (`call_costs`).

    `WIKI_CALLS_LOG` when the curator's environment sets it, otherwise a
    file in the curator's state dir. Every instance therefore keeps the
    record. Core renders the same file for the bot runner's compiles.
    """
    return os.environ.get(CALLS_LOG) or str(curator_state_dir() / CALLS_FILE)


# ── Card ids ─────────────────────────────────────────────────────────────

def give_ids_since(store: CardStore, since: str | None) -> bool:
    """Give the cards pushed after `since` an id of their own; True when done.

    `since` None looks at every file, for a curator with no commit on record.
    The ids are one commit by the memory bot, through the card store.

    False when the store did not write it (a card changed meanwhile, git
    failed), so the next cycle tries again from the same commit. A file the
    rule cannot place is logged once and counts as done: it waits for a
    person, not a retry.
    """
    try:
        found = card_ids_for(store.repo, since=since)
    except OSError as e:
        logger.warning("[curator] card ids not given yet: {}", e)
        return False
    for line in found.left:
        logger.warning("[curator] no card id for {}; left as it is", line)
    if not found.changes:
        return True
    changes = [Put(path, text, base=_version(store, path)) for path, text in sorted(found.changes.items())]
    try:
        store.commit(changes, by=MEMORY_BOT, kind="cards",
                     title=f"give {len(changes)} card(s) an id of their own")
    except StoreError as e:
        logger.warning("[curator] card ids not given yet: {}", e)
        return False
    logger.info("[curator] gave {} card(s) an id: {}", len(changes), ", ".join(sorted(found.changes)))
    return True


def _version(store: CardStore, path: str) -> str:
    current = store.read(path)
    return current.version if current else ""


# ── Main loop ────────────────────────────────────────────────────────────

def _serve_cards(vault: Vault, state_dir: Path) -> None:
    """Start the cards API on the stack network (`memory/cards_api.py`).

    It serves the vault's cards and the media files they embed, and takes
    the memory's writes (`memory.cards.StoreAPI`, `memory/card_edit.py`)
    with the card write token. Without the token a write is refused. The
    lists API (`memory/lists/`) also takes the agent's own token.
    Forgejo's notice of a push wakes the loop below. A failure to start is
    logged and never fatal, because the loop still syncs the memory.
    """
    from stacklets.memory.card_edit import CardEditor
    from stacklets.memory.cards_api import PORT, CardsAPI, serve
    from stacklets.memory.lists import Lists
    from stacklets.memory.lists.routes import ListsAPI
    language = os.environ.get("LANGUAGE", "en")
    token = os.environ.get("CARDS_WRITE_TOKEN", "")
    media = Path(os.environ.get("MEDIA_ARCHIVE_DIR", "/data/memory/media"))
    try:
        serve(CardsAPI(vault=vault.path, fonts=MEMORY_STACKLET / "fonts", media=media,
                       shared_bucket=vault.shared_bucket, language=language),
              on_push=lambda: request_push(state_dir),
              editor=CardEditor(store=vault.store, token=token,
                                shared_bucket=vault.shared_bucket, language=language),
              store_api=StoreAPI(vault.store, token=token, sync=vault.sync_now),
              lists_api=ListsAPI(Lists(vault.store, shared_bucket=vault.shared_bucket, sync=vault.sync_now),
                                 write_token=token, agent_token=os.environ.get("LISTS_AGENT_TOKEN", ""),
                                 unmigrated=lambda: unmigrated([_migrations()])))
        logger.info("[curator] cards API on :{}", PORT)
    except OSError as e:
        logger.warning("[curator] cards API not started: {}", e)


async def hold_until_migrated() -> None:
    """Return once memory's data has had every migration this release ships.

    `stack up memory` starts this container before it runs memory's
    migrations. The curator touches nothing in between, because it writes
    the memory too (card ids, card edits). Read from the files and the
    record, without the code host.
    """
    def say(keys: list[str]) -> None:
        logger.info("[curator] waiting for the migrations: {}", ", ".join(keys))

    await until_migrated([_migrations()], say, MIGRATIONS_POLL_SECS)


def _migrations() -> Migrations:
    """Memory's migrations, as this release ships them and the data records them."""
    return Migrations("memory", MEMORY_STACKLET, Path(os.environ.get("MEMORY_DATA", "/data/memory")))


class Cycle:
    """The curator's loop, one turn at a time. `start` is its work before the
    first turn.

        cycle = Cycle.from_environment()
        await cycle.start()
        while True:
            await sleep_until_tick(POLL_SECS, cycle.state_dir)
            await cycle.turn()

    What a turn has to remember across a restart is in the state files:
    `card_ids_sha`, and the date of the last night.

    Without an AI the night archives the lists and leaves the diary's pass
    over the room for later. `with_model` is then False: the stack renders
    `AI_OFF=true` while `[ai] provider = "none"`. `start` says this once.
    """

    def __init__(self, vault: Vault, *, state_dir: Path, with_model: bool = True):
        self.vault, self.state_dir, self.with_model = vault, state_dir, with_model
        self.card_ids_file = state_dir / CARD_IDS_SHA_NAME
        self.nightly_file = state_dir / "last-nightly-date"
        self.quiet = Debounce(QUIET_SECS)
        self.boxes = Boxes(vault, vault.shared_bucket, with_model=with_model)
        self.card_ids_sha = ""

    @classmethod
    def from_environment(cls) -> "Cycle":
        """The curator as its container's environment configures it."""
        vault = Vault(Path(os.environ.get("MEMORY_VAULT_DIR", "/data/memory/vault")),
                      server_name=os.environ.get("MATRIX_SERVER_NAME", ""),
                      shared_bucket=os.environ.get("SHARED_BUCKET", DEFAULT_SHARED_BUCKET))
        return cls(vault, state_dir=curator_state_dir(),
                   with_model=os.environ.get("AI_OFF") != "true")

    def _write(self, path: Path, value: str) -> str:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return value

    def _read(self, path: Path) -> str:
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""

    async def start(self) -> None:
        """What the curator does once, before its first turn."""
        if not self.with_model:
            logger.info("[curator] no AI is set up: the diary and the AI boxes wait for the AI")
        # With no recorded date, any boot after the configured time would
        # start the night's work at once. The first boot counts as done
        # today, and the first real night is tomorrow's.
        if not self._read(self.nightly_file):
            self._write(self.nightly_file, clock.today().isoformat())
        # The cards already there are migration 0002's. The curator looks
        # at what is pushed after it.
        self.card_ids_sha = self._read(self.card_ids_file)
        if not self.card_ids_sha and (head := await self.vault.head()):
            self.card_ids_sha = self._write(self.card_ids_file, head)

    async def turn(self) -> None:
        """One turn of the loop, after its sleep. It syncs and gives card ids.
        Then it does the night's work when it is due, else the AI boxes after the
        quiet period."""
        await self.vault.sync()
        head = await self.vault.head()
        if not head:
            return
        if self.card_ids_sha != head and await asyncio.to_thread(
                give_ids_since, self.vault.store, self.card_ids_sha or None):
            self.card_ids_sha = self._write(self.card_ids_file, head)

        # The night waits while the boxes are written: one use of the AI at a time.
        if not self.boxes.busy and nightly_due(NIGHTLY, self._read(self.nightly_file),
                                               clock.now().timetuple()):
            # Recorded before the work: a night that fails is one attempt.
            self._write(self.nightly_file, clock.today().isoformat())
            await self._night(head)
        elif self.quiet.observe(head, time.monotonic()):
            await self.boxes.when_quiet(head)

    async def _night(self, head: str) -> None:
        """Archive the lists, compile the diary, then write the due boxes from
        the entries the diary just filed."""
        await archive_lists()
        if self.with_model:
            await compile_diary()
        await self.boxes.at_night(await self.vault.head() or head)


async def main() -> None:
    cycle = Cycle.from_environment()
    vault, state_dir = cycle.vault, cycle.state_dir
    # The API answers from the curator's first moment, before its clone and
    # before the migrations: `stack up memory` is ready once it answers, the
    # install asks it to clone and seed a new memory (`POST /sync`), and the
    # migrations write through it.
    _serve_cards(vault, state_dir)
    await hold_until_migrated()
    while (await vault.sync()).state == "missing":
        await asyncio.sleep(POLL_SECS)

    # The clone's `origin` can carry a host-plane URL, which is unreachable
    # from inside this container. Auth: the stack admin is Forgejo's admin.
    if url := curator_remote():
        vault.ensure_remote(CURATOR_REMOTE, url)
    else:
        logger.warning("[curator] no CODE_URL/admin creds: remote sync disabled, serving local state")

    await cycle.start()
    logger.info("[curator] keeping {} in sync (poll {}s, quiet {}s, nightly {})",
                vault.path, POLL_SECS, QUIET_SECS, NIGHTLY or "off")
    while True:
        await sleep_until_tick(POLL_SECS, state_dir)
        await cycle.turn()


if __name__ == "__main__":
    asyncio.run(main())
