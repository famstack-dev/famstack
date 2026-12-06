"""ArchivistRooms.topic_binding: lazy bootstrap on first capture.

The orchestration glue between the pure topic_rooms helpers and the
capture pipeline. Reads `dev.famstack.capture` state from the room,
parses the room name if there's no state yet, and writes the state
before returning a TopicBinding for routing.

These tests use a light fake client that records state reads and
writes so we can pin the bootstrap without standing up matrix-nio.
The full ingest path is exercised by the e2e rig.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "lib"))

from stacklets.docs.bot.archivist import ArchivistBot  # noqa: E402


BOT_ID = "@archivist-bot:server"


# ── Fakes ────────────────────────────────────────────────────────────────


class FakeStateClient:
    """Minimal nio-shaped client for the timeline-based topic binding.

    The binding is the bot's own `dev.famstack.capture` TIMELINE event
    (message events send at PL 0; state events need PL 50 the bot never
    has in user-created rooms). `room_messages` returns the latest
    binding event or an empty chunk; `room_send` records the write so
    tests can assert against it. Constructor knobs mirror the old
    state-event fake so the tests read the same.
    """

    def __init__(self, *, initial_state: dict | None = None,
                 read_raises: bool = False, write_raises: bool = False):
        self._content = initial_state
        self._read_raises = read_raises
        self._write_raises = write_raises
        self.reads: list[tuple] = []
        self.writes: list[tuple] = []
        # nio's AsyncClient exposes `.rooms` as a dict; the room's
        # display name and member list ride on the Room object.
        self.rooms: dict = {}

    async def room_messages(self, room_id, start=None, end=None,
                            direction=None, limit=10, message_filter=None):
        types = tuple((message_filter or {}).get("types", ()))
        self.reads.append((room_id, types))
        if self._read_raises:
            raise RuntimeError("network burp")
        chunk = []
        if self._content is not None:
            chunk = [SimpleNamespace(sender=BOT_ID, source={
                "type": "dev.famstack.capture",
                "sender": BOT_ID,
                "content": self._content,
            })]
        return SimpleNamespace(chunk=chunk)

    async def room_send(self, room_id, message_type, content, **kwargs):
        if self._write_raises:
            raise RuntimeError("send burp")
        self.writes.append((room_id, message_type, content, ""))


def _bot(tmp_path, *, client: FakeStateClient | None = None) -> ArchivistBot:
    bot = ArchivistBot(
        homeserver="http://h", user_id=BOT_ID, password="x",
        session_dir=tmp_path,
    )
    if client is not None:
        bot._client = client  # bypass the framework's connect step
    return bot


def _room(*, room_id="!camping:server", name=None, members=()) -> SimpleNamespace:
    return SimpleNamespace(
        room_id=room_id,
        name=name,
        display_name=name,
        users={uid: object() for uid in members},
    )


# ── No state, no matching name ──────────────────────────────────────────


class TestNonTopicRoom:
    """A room with neither topic state nor a matching name returns
    None. Routing falls back to the sender's personal bucket; the
    capture proceeds with no seed and no bucket override."""

    @pytest.mark.asyncio
    async def test_plain_room_returns_none(self, tmp_path):
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Family Chat", members=[BOT_ID, "@homer:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is None
        # No state was written -- nothing to bootstrap.
        assert client.writes == []

    @pytest.mark.asyncio
    async def test_empty_name_returns_none(self, tmp_path):
        client = FakeStateClient()
        bot = _bot(tmp_path, client=client)
        room = _room(name=None, members=[BOT_ID, "@homer:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is None


# ── Existing state ──────────────────────────────────────────────────────


class TestExistingTopicState:
    """When `dev.famstack.capture` state already carries kind=topic the
    archivist short-circuits the parse + write path and just returns
    the binding. Idempotent: re-bootstrap is a no-op."""

    SHARED_STATE = {
        "kind": "topic",
        "bucket": "family/camping",
        "slug": "camping",
        "display_name": "Camping",
        "default_topics": ["camping"],
        "scope": "shared",
        "extract_knowledge": True,
    }

    @pytest.mark.asyncio
    async def test_returns_binding_without_writing(self, tmp_path):
        client = FakeStateClient(initial_state=self.SHARED_STATE)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Camping",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is not None
        assert binding.bucket == "family/camping"
        assert binding.seed_topics == ["camping"]
        assert binding.scope == "shared"
        # Read once (to find existing state); no write.
        assert len(client.reads) == 1
        assert client.writes == []

    @pytest.mark.asyncio
    async def test_state_for_a_non_topic_kind_returns_none(self, tmp_path):
        """The room state event ID is shared with the existing
        capture-room and document-drop config; non-topic kinds must
        not match here."""
        client = FakeStateClient(initial_state={
            "kind": "capture", "extract_knowledge": True,
        })
        bot = _bot(tmp_path, client=client)
        room = _room(name="Family Chat", members=[BOT_ID, "@homer:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is None


# ── Bootstrap path ──────────────────────────────────────────────────────


class TestBootstrap:
    """No state yet + matching room name → archivist parses the name,
    counts humans, picks a scope, writes the state, and returns the
    binding. The next capture in the room reads the freshly written
    state and short-circuits."""

    @pytest.mark.asyncio
    async def test_shared_topic_bootstrap(self, tmp_path):
        """Two humans in the room → shared topic, bucket nested under
        the household's shared bucket."""
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(
            name="Thema: Camping",
            members=[BOT_ID, "@homer:server", "@marge:server"],
        )
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is not None
        assert binding.bucket == "family/camping"
        assert binding.scope == "shared"
        assert binding.seed_topics == ["camping"]
        # State was written with the schema fields.
        assert len(client.writes) == 1
        room_id, event_type, content, _ = client.writes[0]
        assert event_type == "dev.famstack.capture"
        assert content["kind"] == "topic"
        assert content["bucket"] == "family/camping"
        assert content["scope"] == "shared"
        assert content["bootstrapped_by"] == "@homer:server"

    @pytest.mark.asyncio
    async def test_personal_topic_bootstrap(self, tmp_path):
        """Solo room with the sender → personal topic nested under
        the sender's personal bucket."""
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(
            name="Thema: Gravel",
            members=[BOT_ID, "@homer:server"],
        )
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is not None
        assert binding.bucket == "homer/gravel"
        assert binding.scope == "personal"
        content = client.writes[0][2]
        assert content["bucket"] == "homer/gravel"
        assert content["scope"] == "personal"

    @pytest.mark.asyncio
    async def test_english_prefix_works_in_de_household(self, tmp_path):
        """`Topic:` is accepted regardless of `[core] language`."""
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client, )
        room = _room(name="Topic: Photography",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is not None
        assert binding.slug == "photography"

    @pytest.mark.asyncio
    async def test_bootstrap_records_sender_provenance(self, tmp_path):
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Camping",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        await bot._rooms.topic_binding(room, "@homer:server")
        content = client.writes[0][2]
        assert content["bootstrapped_by"] == "@homer:server"
        # bootstrapped_at is an ISO timestamp ending in Z.
        assert content["bootstrapped_at"].endswith("Z")


# ── Reserved-slug refusal ──────────────────────────────────────────────


class TestReservedSlugRefusal:
    """A topic name whose slug collides with a within-bucket reserved
    directory (notes, bookmarks, documents, correspondents, _unfiled,
    about) is refused at bootstrap. The archivist logs and returns
    None; routing falls back to sender-based. Top-level vault names
    (`family`, `homer`, ...) no longer need to be reserved because
    topics never live at the top level."""

    @pytest.mark.asyncio
    async def test_notes_slug_refused(self, tmp_path):
        """`Thema: Notes` would collide with `family/notes/` inside
        the shared bucket. Refuse."""
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Notes",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is None
        assert client.writes == []

    @pytest.mark.asyncio
    async def test_correspondents_slug_refused(self, tmp_path):
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Correspondents",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is None
        assert client.writes == []

    @pytest.mark.asyncio
    async def test_about_slug_refused(self, tmp_path):
        """`about` is the derived per-bucket landing page (the wiki
        command's job). A topic can't shadow it."""
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: About",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is None

    @pytest.mark.asyncio
    async def test_shared_bucket_name_now_allowed_as_topic(self, tmp_path):
        """The new nested layout means `Thema: Family` would create
        `family/family/` -- ugly, but not a collision. We accept it
        rather than refuse; the user can rename if they regret it.
        This is the inverse of the old top-level shape, where it WAS
        a refusal."""
        client = FakeStateClient(initial_state=None)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Family",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is not None
        assert binding.bucket == "family/family"


# ── Resilience ─────────────────────────────────────────────────────────


class TestResilience:
    """The archivist must keep filing captures even when room state I/O
    misbehaves. State read failure is treated as no-state; state write
    failure leaves the binding live in memory for the current capture."""

    @pytest.mark.asyncio
    async def test_state_read_error_treats_as_no_state(self, tmp_path):
        """nio sometimes hands back errors instead of a clean 404. The
        bootstrap path must still kick in -- otherwise a transient
        read failure looks like a non-topic room and the first capture
        loses its seed."""
        client = FakeStateClient(initial_state=None, read_raises=True)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Camping",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        # Read failed, so we treated it as no-state and bootstrapped.
        assert binding is not None
        assert binding.bucket == "family/camping"

    @pytest.mark.asyncio
    async def test_state_write_failure_still_returns_binding(self, tmp_path):
        """Forgejo/Synapse hiccups can fail the state write. The
        current capture still wants the bucket override + seed; the
        next capture will retry the write."""
        client = FakeStateClient(initial_state=None, write_raises=True)
        bot = _bot(tmp_path, client=client)
        room = _room(name="Thema: Camping",
                     members=[BOT_ID, "@homer:server", "@marge:server"])
        binding = await bot._rooms.topic_binding(room, "@homer:server")
        assert binding is not None
        assert binding.bucket == "family/camping"


# ── Human counting ─────────────────────────────────────────────────────


class TestHumanCounting:
    """Scope detection depends on filtering the bot out of the member
    list. The bot's own mxid never counts toward 'humans'."""

    def test_excludes_self(self, tmp_path):
        bot = _bot(tmp_path)
        room = _room(members=[BOT_ID, "@homer:server"])
        assert bot._rooms.count_humans(room) == 1

    def test_no_members_is_zero(self, tmp_path):
        bot = _bot(tmp_path)
        room = _room(members=[])
        assert bot._rooms.count_humans(room) == 0

    def test_three_human_room(self, tmp_path):
        bot = _bot(tmp_path)
        room = _room(members=[BOT_ID, "@a:s", "@b:s", "@c:s"])
        assert bot._rooms.count_humans(room) == 3


# ── A renamed topic ─────────────────────────────────────────────────────


class TestRenamedTopic:
    """`stack memory topic rename nahprojekte naehprojekte "Nähprojekte"`
    moved the family's sewing topic and listed the old id on its card. The
    room keeps its name, "Thema: Nähprojekte", which still derives the old
    id, and may hold a binding to it, cached or posted. Every capture in
    the room files into the new folder, and the archivist posts the new
    binding itself."""

    BOUND = {
        "kind": "topic", "bucket": "family/nahprojekte", "slug": "nahprojekte",
        "display_name": "Nähprojekte", "default_topics": ["nahprojekte"],
        "scope": "shared", "extract_knowledge": True,
    }
    MEMBERS = [BOT_ID, "@homer:server", "@marge:server"]

    @staticmethod
    def _bot_over_vault(tmp_path, client, *, renamed: bool = True) -> ArchivistBot:
        from stacklets.docs.bot.vault_context import VaultContext

        vault = tmp_path / "vault"
        folder = "naehprojekte" if renamed else "nahprojekte"
        card = vault / "family" / folder / "topic.md"
        card.parent.mkdir(parents=True)
        former = "former_topic_ids:\n  - nahprojekte\n" if renamed else ""
        if renamed:
            # The empty folders an older release's rename left behind:
            # a folder without a file is no topic.
            (vault / "family" / "nahprojekte" / "notes" / "2026" / "10").mkdir(parents=True)
        card.write_text(f"---\ntype: topic\ncard_id: topic-nahprojekte\ntitle: Nähprojekte\n"
                        f"{former}---\n\n# Nähprojekte\n", encoding="utf-8")
        services = SimpleNamespace(vault=VaultContext(language="de", shared_bucket="family"), mirror=None)
        bot = ArchivistBot(homeserver="http://h", user_id=BOT_ID, password="x",
                           session_dir=tmp_path / "session", services=services)
        bot._client = client
        return bot

    @pytest.fixture(autouse=True)
    def _vault_dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(tmp_path / "vault"))

    @pytest.mark.asyncio
    async def test_a_posted_binding_to_the_old_id_files_into_the_new_folder(self, tmp_path):
        client = FakeStateClient(initial_state=self.BOUND)
        bot = self._bot_over_vault(tmp_path, client)
        room = _room(name="Thema: Nähprojekte", members=self.MEMBERS)

        binding = await bot._rooms.topic_binding(room, "@marge:server")

        assert (binding.bucket, binding.seed_topics) == ("family/naehprojekte", ["naehprojekte"])
        [(_, event_type, content, _)] = client.writes
        assert (event_type, content["bucket"], content["slug"]) == \
            ("dev.famstack.capture", "family/naehprojekte", "naehprojekte")

    @pytest.mark.asyncio
    async def test_a_binding_cached_before_the_rename_does_not_file_into_the_old_folder(
            self, tmp_path):
        client = FakeStateClient(initial_state=self.BOUND)
        bot = self._bot_over_vault(tmp_path, client)
        room = _room(name="Thema: Nähprojekte", members=self.MEMBERS)
        from stacklets.docs.bot.topic_rooms import binding_from_state
        bot._rooms._topic_bindings[room.room_id] = binding_from_state(self.BOUND)

        first = await bot._rooms.topic_binding(room, "@marge:server")
        second = await bot._rooms.topic_binding(room, "@homer:server")

        assert first.bucket == second.bucket == "family/naehprojekte"
        assert len(client.writes) == 1   # the new binding, posted once

    @pytest.mark.asyncio
    async def test_a_room_never_bound_finds_the_topic_by_its_old_id(self, tmp_path):
        client = FakeStateClient(initial_state=None)
        bot = self._bot_over_vault(tmp_path, client)
        room = _room(name="Thema: Nähprojekte", members=self.MEMBERS)

        binding = await bot._rooms.topic_binding(room, "@marge:server")

        assert binding.bucket == "family/naehprojekte"

    @pytest.mark.asyncio
    async def test_a_topic_not_renamed_keeps_its_binding(self, tmp_path):
        """Resting state: the bound folder is there, nothing is posted."""
        client = FakeStateClient(initial_state=self.BOUND)
        bot = self._bot_over_vault(tmp_path, client, renamed=False)
        room = _room(name="Thema: Nähprojekte", members=self.MEMBERS)

        binding = await bot._rooms.topic_binding(room, "@marge:server")

        assert binding.bucket == "family/nahprojekte"
        assert client.writes == []
