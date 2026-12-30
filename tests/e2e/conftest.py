"""Integration test fixtures.

The rig runs against the *repo root* as a test instance. The layout is
that of a real famstack (`stack.toml`, `users.toml`, `.stack/` at the
repo root). A sentinel file `.stack/.test-instance` marks the repo as
test-owned. Without it, `_seed_secrets.seed()` refuses to overwrite the
setup it finds and prints a cleanup hint.

The fixtures below bring up stacklets on demand. `paperless` brings up
`docs`, `matrix` brings up `messages`, and `code` brings up Forgejo.
They stay running across pytest invocations. Tear them down between
coding sessions with `tests/e2e/stacktests cleanup`. The `agent`
fixture stops its stacklet itself, because only its own tests need it.

Per-test isolation is by prefix: every entity a test creates in a
backend carries its scope uid, and teardown deletes only what matches.
Tests run in parallel as long as they each ask for the same scope.

External services exercised for real: Paperless, Postgres, Redis,
Synapse, Forgejo. Only OpenAI is mocked (determinism trumps realism
for classification output).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from nio import AsyncClient

    from tests.e2e.openai_stub import OpenAIStub

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
# The test instance IS the repo root. Kept as a distinct name so
# `.stack/` / `stack.toml` / `users.toml` references stay readable.
INSTANCE_DIR = REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "lib"))

from tests.e2e.paperless import PaperlessAPI, cleanup_prefix
from tests.e2e.matrix import MatrixCreds, login, matrix_call, mxid, wait_for_room_event
from tests.e2e.forgejo import ForgejoAPI, cleanup_mirror_files
from tests.e2e.phone import Phone, paired_phone
from tests.e2e.bdd import BDDLog
from tests.failure_logs import pytest_runtest_makereport, pytest_runtest_setup  # noqa: E402, F401
from tests.e2e._seed_secrets import (
    seed as _seed_test_instance_secrets,
    TestInstanceConflict,
)


# ── Pin the OpenAI mock to the port baked into stack.toml ────────────────

@pytest.fixture(scope="session")
def httpserver_listen_address():
    """pytest-httpserver binds to 127.0.0.1:42199 — the `openai_url` in
    tests/e2e/instance/stack.toml points here."""
    return ("127.0.0.1", 42199)


def pytest_collection_modifyitems(config, items):
    """Skip every test that queues stubbed model answers unless the
    instance is in `mock` AI mode.

    In `local` or `external` mode the bots ask a real model and never
    reach the stub, so such a test would wait out its timeouts (two
    minutes and more each) and fail. Skipped at collection, it costs
    nothing and names the mode that runs it.
    """
    stubbed = [item for item in items if "openai" in getattr(item, "fixturenames", ())]
    for item in stubbed:
        item.add_marker(pytest.mark.stub_model)  # `stacktests e2e` runs these in a step of their own
    if not stubbed:
        return
    from tests.e2e._ai_mode import current

    mode, _ = current()
    if mode == "mock":
        return
    skip = pytest.mark.skip(reason=f"queues stubbed model answers; the instance is in `{mode}` "
                                   "AI mode (`tests/e2e/stacktests ai mock` runs it)")
    for item in stubbed:
        item.add_marker(skip)


@pytest.fixture
def openai(httpserver):
    """Content-routed OpenAI stub backed by pytest-httpserver.

    Queue responses before the bot action that triggers them:

        stub_classify(openai, {"title": "...", "tags": [...], ...})
        stub_reformat(openai, "# clean markdown")
        openai.rewrite(["keyword"])
        openai.agent_says("Hallo Homer.")

    Responses are routed by prompt content. A pipeline that gains a call
    cannot take another call's response, and fails loudly instead.
    Teardown asserts that no unexpected call arrived and that every queued
    stub was consumed. Polling helpers call `openai.raise_if_unexpected()`
    per tick. A wrong call count then fails at once and names the call.

    The stub answers only in the instance's `mock` AI mode. In another mode
    such a test is skipped when the tests are collected
    (`pytest_collection_modifyitems` above).
    """
    from tests.e2e.openai_stub import OpenAIStub

    stub = OpenAIStub(httpserver)
    yield stub
    stub.assert_done()


# ── Test stack handle ────────────────────────────────────────────────────

@dataclass
class TestStack:
    """Thin wrapper around the CLI pointed at the test instance.

    The test instance IS the repo root, so we don't set STACK_DIR.
    `_seed_test_instance_secrets()` installs the test-owned stack.toml
    and sentinel marker up front.
    """

    instance_dir: Path = INSTANCE_DIR

    def _env(self) -> dict:
        return {
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT / "lib"),
        }

    def run(self, *args: str, timeout: int = 240) -> dict:
        cmd = [sys.executable, "-m", "stack", *args]
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, cwd=str(REPO_ROOT), env=self._env(),
        )
        for stream in (result.stdout, result.stderr):
            try:
                data = json.loads(stream)
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, ValueError):
                continue
        return {
            "ok": result.returncode == 0,
            "_stdout": result.stdout,
            "_stderr": result.stderr,
            "_code": result.returncode,
        }

    def run_ok(self, *args: str, **kwargs) -> dict:
        """The answer of `run`, for a command that must work. Fails the test
        with the answer when it did not.

        A JSON answer names its failure in `error` and can leave out `ok`.
        For any other output, `ok` comes from the exit code."""
        answer = self.run(*args, **kwargs)
        assert "error" not in answer and answer.get("ok", True), answer
        return answer


@pytest.fixture(scope="session")
def test_stack() -> TestStack:
    return TestStack()


@pytest.fixture(scope="session")
def stack():
    """A Stack instance pointed at the test instance — for tests that
    need to exercise the framework API directly (is_healthy, etc.).
    Repo root and instance dir are the same in the repo-root rig."""
    from stack.cli import create_stack
    return create_stack(REPO_ROOT, REPO_ROOT)


@contextmanager
def core_setting(line: str) -> Iterator[None]:
    """The instance's `stack.toml` with `line` in its `[core]` table. The
    original file comes back when the block ends, also when the test fails.

        with core_setting('profile = "large"'):
            ...
    """
    settings = INSTANCE_DIR / "stack.toml"
    original = settings.read_text(encoding="utf-8")
    settings.write_text(original.replace("[core]\n", f"[core]\n{line}\n", 1), encoding="utf-8")
    try:
        yield
    finally:
        settings.write_text(original, encoding="utf-8")


# ── Per-test prefix + cleanup ────────────────────────────────────────────

@dataclass
class Scope:
    uid: str
    on_cleanup: list = field(default_factory=list)

    def tag(self, base: str) -> str:
        return f"{self.uid}-{base}"

    def cleanup(self) -> None:
        for fn in self.on_cleanup:
            try:
                fn(self.uid)
            except Exception as e:
                print(f"[scope {self.uid}] cleanup error: {e}", file=sys.stderr)


@pytest.fixture
def scope() -> Scope:
    s = Scope(uid=f"t-{uuid.uuid4().hex[:8]}")
    yield s
    s.cleanup()


# ── BDD logger ───────────────────────────────────────────────────────────

@pytest.fixture
def bdd() -> BDDLog:
    """A narrator for the test. Call bdd.given/when/then/and_ to emit
    timestamped protocol lines. Run pytest with `-s` to stream live."""
    return BDDLog()


# ── Sample files for upload ──────────────────────────────────────────────

@pytest.fixture
def sample_invoice_pdf(scope) -> bytes:
    """A minimal single-page PDF with extractable text — enough for
    Paperless OCR to produce recognizable content the LLM can classify.

    Function-scoped with the test's scope uid baked into the rendered
    text. Different bytes per run → Paperless's content-hash duplicate
    check doesn't fire on re-runs against a retained instance (where
    the prior doc is sitting in the trash)."""
    from PIL import Image, ImageDraw
    import io as _io

    img = Image.new("RGB", (1200, 1600), "white")
    draw = ImageDraw.Draw(img)
    draw.text((80, 80),
              "Duff Insurance Autoversicherung\n\n"
              "Kfz-Versicherung 2026\n"
              "Jahresbeitrag: EUR 340,00\n"
              "Versicherungsnehmer: Homer Simpson\n"
              "Vertragsnummer: KFZ-2026-000123\n"
              "Zahlungsziel: 15.03.2026\n\n"
              f"Ref: {scope.uid}",
              fill="black")
    buf = _io.BytesIO()
    img.save(buf, format="PDF")
    return buf.getvalue()


# ── Paperless (shared, session-scoped) ───────────────────────────────────

@pytest.fixture(scope="session")
def paperless(test_stack) -> PaperlessAPI:
    """Brings up the docs stacklet and returns an API client.

    First call per coding session: ~30s (container boot + Celery warmup).
    Subsequent: no-op. Not torn down at session end — stop the test stack
    manually with tests/e2e/test-env-down.sh.
    """
    try:
        _seed_test_instance_secrets()
    except TestInstanceConflict as e:
        pytest.fail(str(e))
    result = test_stack.run("up", "docs", timeout=240)
    if "_stderr" in result and not result.get("ok"):
        pytest.fail(
            f"`stack up docs` failed (code {result.get('_code')}):\n"
            f"{result.get('_stderr', '')}\n{result.get('_stdout', '')}"
        )

    from stack.secrets import TomlSecretStore
    store = TomlSecretStore(INSTANCE_DIR / ".stack" / "secrets.toml")
    token = store.get("docs", "API_TOKEN")
    if not token:
        pytest.fail(
            "No API_TOKEN in test instance secrets after `stack up docs`."
        )

    return PaperlessAPI(url="http://localhost:42020", token=token)


@pytest.fixture
def paperless_scope(paperless, scope) -> Scope:
    """Scope bound to Paperless cleanup — on teardown, every tag, doc
    type, correspondent, and document whose name starts with scope.uid
    is deleted."""
    scope.on_cleanup.append(lambda uid: cleanup_prefix(paperless, uid))
    return scope


# ── Matrix (shared, session-scoped) ──────────────────────────────────────

@pytest.fixture(scope="session")
def matrix(test_stack) -> dict:
    """Brings up the messages stacklet and logs in the Simpsons family.

    Returns a dict of MatrixCreds keyed by username. Session-scoped so
    the first test pays the ~40s Synapse boot and the rest pay nothing.
    Not torn down — stop with tests/e2e/test-env-down.sh.
    """
    try:
        _seed_test_instance_secrets()
    except TestInstanceConflict as e:
        pytest.fail(str(e))
    result = test_stack.run("up", "messages", timeout=240)
    if "_stderr" in result and not result.get("ok"):
        pytest.fail(
            f"`stack up messages` failed (code {result.get('_code')}):\n"
            f"{result.get('_stderr', '')}\n{result.get('_stdout', '')}"
        )

    # The messages stacklet's setup CLI creates family accounts using
    # the seeded USER_<NAME>_PASSWORD values. Log them in once to capture
    # access tokens for use by tests.
    # Read the realm only now: seeding above is what puts stack.toml in
    # place, so this cannot be a fixture parameter.
    realm = _server_name()
    creds = {}
    for username in ("homer", "marge", "bart", "lisa"):
        creds[username] = login(
            server_name=realm,
            username=username,
            password=username,  # seeded in _seed_test_instance_secrets
        )
    return creds


@asynccontextmanager
async def matrix_client(creds: MatrixCreds) -> AsyncIterator[AsyncClient]:
    """A new nio client logged in as `creds`, closed when the block ends."""
    from nio import AsyncClient

    client = AsyncClient(creds.homeserver, creds.user_id)
    client.access_token = creds.access_token
    client.device_id = creds.device_id
    client.user_id = creds.user_id
    try:
        yield client
    finally:
        await client.close()


@pytest.fixture
async def homer(matrix):
    """An nio AsyncClient logged in as Homer. Function-scoped so every
    test gets a fresh client with clean sync state."""
    async with matrix_client(matrix["homer"]) as client:
        yield client


# ── Forgejo / code stacklet (shared, session-scoped) ─────────────────────

# The archivist writes into the shared `family/memory` vault repo —
# documents at `<shared_bucket>/documents/...`, captures at
# `<sender>/<kind>s/...`. Org name is configurable via `mirror_org`
# in `stacklets/docs/bot/bot.toml` (default "family"); shared-bucket
# slug via `stack.toml [core] shared_bucket` (default "family"). The
# bot keeps its own Forgejo user identity for commit authorship, but
# the repo owner is the org so admins see it in their dashboards.
FORGEJO_DOCS_OWNER = "family"
FORGEJO_DOCS_REPO = "memory"


def _instance_config() -> dict:
    with open(INSTANCE_DIR / "stack.toml", "rb") as fh:
        return tomllib.load(fh)


def _server_name() -> str:
    """The instance's Matrix realm, read from the live stack.toml.

    One base setup serves both lanes — the managed rig and the demo rig are
    the same Simpsons instance, so neither may hardcode this. Synapse bakes
    server_name into every user ID permanently at first start, so a literal
    that drifts from the running homeserver produces 403s on every login
    with no hint as to why. That exact drift took the dev instance's bots
    down: a container carrying a stale realm, logging in against accounts
    that only existed in another one.

    A plain function, not a fixture, because the managed rig seeds
    stack.toml on the way up — callers must read it after seeding, and a
    fixture parameter would resolve too early.
    """
    name = _instance_config().get("messages", {}).get("server_name")
    if not name:
        pytest.fail("No [messages].server_name in stack.toml — cannot log in.")
    return name


@pytest.fixture(scope="session")
def server_name() -> str:
    """Session-wide Matrix realm for tests that only read it."""
    return _server_name()


@pytest.fixture(scope="session")
def demo_matrix(server_name) -> dict:
    """Log in to the running Simpson demo instance without seeding or up."""
    from stack.secrets import TomlSecretStore

    store = TomlSecretStore(INSTANCE_DIR / ".stack" / "secrets.toml")
    creds = {}
    for username in ("homer", "marge", "bart", "lisa"):
        password = store.get("_", f"USER_{username.upper()}_PASSWORD")
        if not password:
            pytest.fail(
                f"No USER_{username.upper()}_PASSWORD in .stack/secrets.toml "
                "for demo rig login."
            )
        creds[username] = login(
            server_name=server_name,
            username=username,
            password=password,
        )
    return creds


@pytest.fixture
async def demo_homer(demo_matrix):
    """Homer client for tests that target the already-running demo rig."""
    from nio import AsyncClient
    c = demo_matrix["homer"]
    client = AsyncClient(c.homeserver, c.user_id)
    client.access_token = c.access_token
    client.device_id = c.device_id
    client.user_id = c.user_id
    try:
        yield client
    finally:
        await client.close()


@pytest.fixture(scope="session")
def demo_paperless() -> PaperlessAPI:
    from stack.secrets import TomlSecretStore

    store = TomlSecretStore(INSTANCE_DIR / ".stack" / "secrets.toml")
    token = store.get("docs", "API_TOKEN")
    if not token:
        pytest.fail("No docs API_TOKEN in .stack/secrets.toml for demo rig.")
    api = PaperlessAPI(url="http://localhost:42020", token=token)
    try:
        api.list_documents()
    except Exception as e:
        pytest.fail(f"Paperless is not reachable for demo rig: {e}")
    return api


@pytest.fixture(scope="session")
def demo_code() -> ForgejoAPI:
    from stack.secrets import TomlSecretStore

    store = TomlSecretStore(INSTANCE_DIR / ".stack" / "secrets.toml")
    admin_password = store.get("_", "ADMIN_PASSWORD") or store.get("global", "ADMIN_PASSWORD")
    if not admin_password:
        pytest.fail("No ADMIN_PASSWORD in .stack/secrets.toml for demo rig Forgejo.")
    api = ForgejoAPI(
        url="http://localhost:42040",
        admin_user="stackadmin",
        admin_password=admin_password,
    )
    if not api.ping():
        pytest.fail("Forgejo is not reachable for demo rig at http://localhost:42040.")
    return api


@pytest.fixture(scope="session")
def code(test_stack) -> ForgejoAPI:
    """Brings up the code stacklet (Forgejo) and returns an admin API client.

    `up core` first so any new core env (e.g. CODE_URL for the bot
    runner) is rendered into the .env file and the bot-runner restarts
    with it. `up code` then boots Forgejo itself.

    First call per coding session: ~40s. Subsequent: no-op.
    """
    try:
        _seed_test_instance_secrets()
    except TestInstanceConflict as e:
        pytest.fail(str(e))
    for target, timeout in (("core", 60), ("code", 240)):
        result = test_stack.run("up", target, timeout=timeout)
        if "_stderr" in result and not result.get("ok"):
            pytest.fail(
                f"`stack up {target}` failed (code {result.get('_code')}):\n"
                f"{result.get('_stderr', '')}\n{result.get('_stdout', '')}"
            )

    from stack.secrets import TomlSecretStore
    store = TomlSecretStore(INSTANCE_DIR / ".stack" / "secrets.toml")
    admin_password = store.get("_", "ADMIN_PASSWORD") or store.get("global", "ADMIN_PASSWORD")
    if not admin_password:
        pytest.fail("No ADMIN_PASSWORD in test instance secrets for Forgejo.")

    return ForgejoAPI(
        url="http://localhost:42040",
        admin_user="stackadmin",
        admin_password=admin_password,
    )


@pytest.fixture(scope="session")
def memory_repo(code, test_stack) -> None:
    """The memory stacklet, up, as an instance has it: its install creates
    family/memory in Forgejo, and its curator clones it, gives it its seed
    and takes every filing the archivist makes (ADR-019): memory creates and
    writes, the archivist asks."""
    result = test_stack.run("up", "memory", timeout=300)
    if "_stderr" in result and not result.get("ok"):
        pytest.fail(
            f"`stack up memory` failed (code {result.get('_code')}):\n"
            f"{result.get('_stderr', '')}\n{result.get('_stdout', '')}"
        )


@pytest.fixture
def mirror_scope(code, memory_repo, scope) -> Scope:
    """Scope bound to mirror cleanup — on teardown, every file in the
    `memory` repo whose frontmatter title starts with scope.uid is
    deleted. The repo + bot user + seeds survive between tests."""
    scope.on_cleanup.append(
        lambda uid: cleanup_mirror_files(code, FORGEJO_DOCS_OWNER, FORGEJO_DOCS_REPO, uid)
    )
    return scope


# ── A paired phone ───────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def phone(test_stack) -> Iterator[Phone]:
    """Homer's phone, because a card's link opens only for a paired device."""
    with paired_phone(test_stack, "homer") as paired:
        yield paired


# ── The family agent (shared, session-scoped) ────────────────────────────

@pytest.fixture(scope="session")
def agent(matrix, memory_repo, test_stack) -> Iterator[str]:
    """Brings up the agent stacklet and yields the Matrix id of its account.

    Memory comes first, because the agent's commands read it. On a 16 GB
    Mac the first start asks whether to start the agent at all. Any other
    Mac ignores the answer given here. The image build makes the first
    start slow.

    Stopped at the end of the session, because left running it would ask a
    stub that is gone. After a run that was killed, `stacktests down` stops it.
    """
    test_stack.run_ok("up", "agent", "--answer", "start_anyway=yes", timeout=600)
    yield mxid("stacky-bot")
    test_stack.run_ok("down", "agent")


# What the scripted model says when the agent joins a room.
GREETING = "Hallo, ich bin Stacky."


@dataclass
class AgentRoom:
    """A person's direct room with the agent, Homer's in `agent_room`.

        await agent_room.homer_writes("Stacky, hallo")
        await agent_room.agent_answers("Hallo Homer.")
    """

    person: AsyncClient
    room_id: str
    agent: str
    openai: OpenAIStub

    async def homer_writes(self, text: str) -> None:
        await matrix_call("send to the agent", self.person.room_send(
            self.room_id, "m.room.message", {"msgtype": "m.text", "body": text}))

    async def agent_answers(self, text: str, *, timeout: float = 60.0) -> None:
        """Wait until the agent posts exactly `text`."""
        await self._message("m.text", lambda body: body == text, repr(text), timeout)

    async def agent_notes(self, text: str, *, timeout: float = 60.0) -> None:
        """Wait until the agent posts the notice `text`, a line of its own and
        not the model's."""
        await self._message("m.notice", lambda body: body == text, repr(text), timeout)

    async def agent_answers_with(self, *parts: str) -> str:
        """Wait for an answer of the agent that holds each of `parts`, and return it whole."""
        return await self._message("m.text", lambda body: all(part in body for part in parts),
                                   f"with {parts}")

    async def posted(self) -> list[str]:
        """Every message and notice of the agent in the room, the oldest first."""
        page = await matrix_call("read the room", self.person.room_messages(self.room_id, limit=50))
        return [event.body for event in reversed(page.chunk)
                if event.sender == self.agent and hasattr(event, "body")]

    async def _message(self, msgtype: str, fits: Callable[[str], bool], wanted: str,
                       timeout: float = 60.0) -> str:
        """The agent's first message of `msgtype` that `fits`. Fails at the
        agent's next message when it made a model call the stub could not serve.

        An answer is an `m.text`. The agent posts its status lines as
        `m.notice`, and they can name the same list and items."""
        def is_answer(event) -> bool:
            if getattr(event, "sender", None) != self.agent:
                return False
            self.openai.raise_if_unexpected()
            content = event.source.get("content", {})
            return content.get("msgtype") == msgtype and fits(content.get("body", ""))

        answer = await wait_for_room_event(self.person, self.room_id, is_answer, timeout=timeout)
        self.openai.raise_if_unexpected()
        assert answer, f"the agent did not post {wanted} within {timeout:g}s"
        return answer.body


async def open_agent_room(person: AsyncClient, agent: str, openai: OpenAIStub) -> AgentRoom:
    """A new direct room of `person` and the agent, with the greeting done.

    The agent greets each room it joins with a model call of its own. This
    queues that answer and waits for it. A test then queues only its own
    answers, and `openai.agent_requests` holds only its own requests.
    """
    openai.agent_says(GREETING)
    created = await matrix_call("create the direct room", person.room_create(
        is_direct=True, invite=[agent]))
    room = AgentRoom(person, created.room_id, agent, openai)
    # After `stack up`, the agent still logs in and syncs before it joins.
    await room.agent_answers(GREETING, timeout=130)
    openai.agent_requests.clear()
    return room


@pytest.fixture
async def agent_room(agent, openai, homer) -> AgentRoom:
    """Homer's new direct room with the agent."""
    return await open_agent_room(homer, agent, openai)
