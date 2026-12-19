"""Documents-room vs. capture-room routing in the archivist.

The archivist treats one room as the "documents" room — uploads + URLs
there flow into Paperless. Every other room is capture mode: URLs and
pasted text become summarized notes filed under the sender's own
entity bucket (`<sender>/notes/...` or `<sender>/bookmarks/...`), no
Paperless write.

These tests cover the integration glue between the bot and the
`room_context` builder: that the configured alias survives init, and
that `_room_context()` returns a snapshot whose `is_documents_room`
flag matches the alias on the room. The pure builder is exercised in
`test_room_context.py`; the end-to-end flow (extractor → classifier →
mirror) is exercised by `test_extractors.py` and `test_git_mirror.py`.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "lib"))

from stack.bot import context_for, voice  # noqa: E402
from stacklets.docs.bot.capture_pipeline import CaptureOutcome  # noqa: E402
from stacklets.docs.bot.archivist import ArchivistBot
from stacklets.docs.bot.vault_context import VaultContext  # noqa: E402


# ── Helpers ──────────────────────────────────────────────────────────────

BOT_ID = "@archivist-bot:server"


def _build_bot(tmp_path, **overrides) -> ArchivistBot:
    """Build an ArchivistBot without touching Matrix.

    Constructor reads env + settings only; no network/IO. The instance
    is fine for testing pure methods like `_room_context`.
    """
    return ArchivistBot(
        homeserver="http://homeserver",
        user_id=BOT_ID,
        password="x",
        session_dir=tmp_path,
        **overrides,
    )


def _room(*, canonical_alias=None, members=None, room_id="!r:server", name=None):
    return SimpleNamespace(
        room_id=room_id,
        canonical_alias=canonical_alias,
        name=name,
        users={uid: object() for uid in (members or [])},
    )


# ── Tests ────────────────────────────────────────────────────────────────

class TestDefaultDocumentsAlias:
    """`documents_room_alias` defaults to "documents" so existing
    bot.toml configs need no edits — the alias matches `room =
    "documents"` already declared there. Init normalizes the setting
    once so per-event lookups can do a cheap string equality check."""

    def test_default_is_documents(self, tmp_path):
        bot = _build_bot(tmp_path)
        assert bot.documents_room_alias == "documents"

    def test_setting_overrides(self, tmp_path):
        bot = _build_bot(tmp_path, documents_room_alias="archive")
        assert bot.documents_room_alias == "archive"

    def test_setting_is_normalized(self, tmp_path):
        bot = _build_bot(tmp_path, documents_room_alias="#archive:home.local")
        assert bot.documents_room_alias == "archive"


class TestIsDocumentsRoom:
    """`_is_documents_room(ctx)` is the archivist's bot-specific routing
    flag — alias on the context matches the configured docs alias.
    Lives on the subclass because the framework's RoomContext doesn't
    know about Paperless."""

    def test_room_matching_alias_is_documents(self, tmp_path):
        bot = _build_bot(tmp_path)
        room = _room(
            canonical_alias="#documents:server",
            members=[BOT_ID, "@homer:server"],
        )
        ctx = bot._room_context(room)
        assert bot._rooms.is_documents_room(ctx) is True

    def test_room_with_other_alias_is_not_documents(self, tmp_path):
        bot = _build_bot(tmp_path)
        room = _room(
            canonical_alias="#homer-notes:server",
            members=[BOT_ID, "@homer:server"],
        )
        ctx = bot._room_context(room)
        assert bot._rooms.is_documents_room(ctx) is False

    def test_dm_with_no_alias_is_not_documents(self, tmp_path):
        bot = _build_bot(tmp_path)
        room = _room(canonical_alias=None, members=[BOT_ID, "@homer:server"])
        ctx = bot._room_context(room)
        assert bot._rooms.is_documents_room(ctx) is False
        assert ctx.is_dm is True

    def test_unset_alias_disables_documents_routing(self, tmp_path):
        """An instance without Paperless can leave `documents_room_alias`
        empty in bot.toml. Every room should fall through to capture
        mode — captures don't depend on a running Paperless."""
        bot = _build_bot(tmp_path, documents_room_alias="")
        room = _room(
            canonical_alias="#documents:server",
            members=[BOT_ID, "@homer:server"],
        )
        ctx = bot._room_context(room)
        assert bot._rooms.is_documents_room(ctx) is False


class TestRoomContextIntegration:
    """`_room_context` is now inherited from MicroBot. These tests pin
    the integration — the bot's user id flows through to DM detection."""

    def test_three_member_room_is_not_dm(self, tmp_path):
        bot = _build_bot(tmp_path)
        room = _room(members=[BOT_ID, "@homer:server", "@marge:server"])
        ctx = bot._room_context(room)
        assert ctx.is_dm is False

    def test_two_member_room_with_bot_is_dm(self, tmp_path):
        bot = _build_bot(tmp_path)
        room = _room(members=[BOT_ID, "@homer:server"])
        ctx = bot._room_context(room)
        assert ctx.is_dm is True


class TestBotMentionDetection:
    """`_is_bot_mentioned` reads two signals: the MSC3952 mentions list
    (modern clients) and a plain mxid substring (older clients, hand
    typed). Either is enough; both absent means no mention."""

    @staticmethod
    def _event(body="hi", *, mentions_user_ids=None, source_present=True):
        source = {"content": {}}
        if mentions_user_ids is not None:
            source["content"]["m.mentions"] = {"user_ids": mentions_user_ids}
        return SimpleNamespace(
            body=body,
            source=source if source_present else None,
        )

    def test_mxid_in_mentions_list_detected(self, tmp_path):
        bot = _build_bot(tmp_path)
        ev = self._event(body="please search Pollos", mentions_user_ids=[BOT_ID])
        assert bot._is_bot_mentioned(ev) is True

    def test_other_mxid_in_mentions_list_ignored(self, tmp_path):
        # A mention of someone else in the same message is not a ping
        # for the bot.
        bot = _build_bot(tmp_path)
        ev = self._event(
            body="hey @homer look at this", mentions_user_ids=["@homer:server"],
        )
        assert bot._is_bot_mentioned(ev) is False

    def test_mxid_substring_in_body_detected(self, tmp_path):
        # Clients that don't populate m.mentions still encode the mxid
        # in the plain body when the user tab-completes a mention.
        bot = _build_bot(tmp_path)
        ev = self._event(body=f"{BOT_ID}: search Pollos")
        assert bot._is_bot_mentioned(ev) is True

    def test_localpart_mention_does_not_trip(self, tmp_path):
        # Casual mention of the bot's localpart in chat must not be
        # treated as an address — only the full mxid counts.
        bot = _build_bot(tmp_path)
        ev = self._event(body="the archivist-bot did it again")
        assert bot._is_bot_mentioned(ev) is False

    def test_plain_message_is_not_mention(self, tmp_path):
        bot = _build_bot(tmp_path)
        ev = self._event(body="Pollos")
        assert bot._is_bot_mentioned(ev) is False

    def test_missing_mentions_field_falls_through(self, tmp_path):
        # An event with `m.mentions = {}` (no user_ids key) must not crash.
        bot = _build_bot(tmp_path)
        ev = SimpleNamespace(
            body="hi",
            source={"content": {"m.mentions": {}}},
        )
        assert bot._is_bot_mentioned(ev) is False


class TestShouldReact:
    """The single seam for per-room mode gating. One case is
    contractually always-on (an @-mention); everything else, DMs
    included, goes through `_room_mode_allows_react` so a deliberate
    `!config process react` is honoured wherever it is set."""

    async def test_mention_in_group_room_always_reacts(self, tmp_path):
        """An @-tag must never be ignored, regardless of room mode.
        Even if the room is configured react-only, the mention bypasses
        the mode lookup entirely."""
        bot = _build_bot(tmp_path)
        room = _room(
            canonical_alias="#family-chat:server",
            members=[BOT_ID, "@homer:server", "@marge:server", "@bart:server"],
        )
        ctx = context_for(room, bot_user_id=BOT_ID, config={})
        # Pin the contract by forcing the mode gate to deny — mention
        # must still win, never routing through the mode lookup.
        def _deny(_ctx):
            return False
        bot._room_mode_allows_react = _deny
        assert bot._should_react(ctx, mentioned=True) is True

    async def test_dm_consults_mode(self, tmp_path):
        """A 2-member room with the bot is a private chat, but a deliberate
        react mode still gates it: whether a message is *for* the bot (never
        ambiguous in a DM) and *when* the bot should act (auto vs react) are
        separate questions, and only the latter is what the mode controls.
        A DM defaults to auto (unset → react) but honours react when set."""
        bot = _build_bot(tmp_path)
        room = _room(members=[BOT_ID, "@homer:server"])
        ctx = context_for(room, bot_user_id=BOT_ID, config={})
        def _deny(_ctx):
            return False
        bot._room_mode_allows_react = _deny
        assert bot._should_react(ctx, mentioned=False) is False
        def _allow(_ctx):
            return True
        bot._room_mode_allows_react = _allow
        assert bot._should_react(ctx, mentioned=False) is True

    async def test_documents_room_with_mention_reacts(self, tmp_path):
        # Mention beats every other consideration, including docs-room
        # routing — the upstream handlers still see ctx.is_documents_room
        # and dispatch accordingly.
        bot = _build_bot(tmp_path)
        room = _room(
            canonical_alias="#documents:server",
            members=[BOT_ID, "@homer:server", "@marge:server"],
        )
        ctx = context_for(room, bot_user_id=BOT_ID, config={})
        assert bot._should_react(ctx, mentioned=True) is True

    async def test_group_room_no_mention_consults_mode(self, tmp_path):
        """The only branch that talks to the mode lookup. Pin the wiring
        so an accidental rewrite that hard-codes True in `_should_react`
        bypasses the seam."""
        bot = _build_bot(tmp_path)
        room = _room(
            canonical_alias="#family-chat:server",
            members=[BOT_ID, "@homer:server", "@marge:server", "@bart:server"],
        )
        ctx = context_for(room, bot_user_id=BOT_ID, config={})
        def _allow(_ctx):
            return True
        bot._room_mode_allows_react = _allow
        assert bot._should_react(ctx, mentioned=False) is True
        def _deny(_ctx):
            return False
        bot._room_mode_allows_react = _deny
        assert bot._should_react(ctx, mentioned=False) is False

    async def test_room_mode_reads_process_config(self, tmp_path):
        """`_room_mode_allows_react` reflects the room's `process` config:
        unset/auto → react to messages; `react` → ignore plain messages
        (reactions become the only trigger)."""
        bot = _build_bot(tmp_path)
        room = _room(
            canonical_alias="#whatever:server",
            members=[BOT_ID, "@a:server", "@b:server"],
        )
        async def _auto(_room_id):
            return {}
        bot.get_room_config = _auto
        assert bot._room_mode_allows_react(await bot._message_context(room)) is True

        async def _react(_room_id):
            return {"process": "react"}
        bot.get_room_config = _react
        assert bot._room_mode_allows_react(await bot._message_context(room)) is False


class TestReactionDispatch:
    """`_on_reaction` routes a user's emoji to a registered handler. v1
    binding: 🔖 / 📌 bookmark the reacted message (the same capture
    auto-mode makes), attributed to the message author and keyed on the
    target event id so a drain replay or a second reactor dedups."""

    def _bot(self, tmp_path, *, target):
        bot = _build_bot(tmp_path)
        cap, txt = [], []

        async def _cap(room_id, url, sender, reply_to, *, ctx=None,
                       capture_id=None, user_hint=None):
            cap.append({"url": url, "sender": sender, "reply_to": reply_to,
                        "capture_id": capture_id, "hint": user_hint})

        async def _txt(room_id, text, sender, reply_to, *, ctx=None, capture_id=None, sent_at=""):
            txt.append({"text": text, "sender": sender, "reply_to": reply_to,
                        "capture_id": capture_id})

        bot._captures.capture_url = _cap
        bot._captures.capture_text = _txt

        async def _get_event(room_id, event_id):
            return SimpleNamespace(event=target)

        bot._client = SimpleNamespace(room_get_event=_get_event)
        return bot, cap, txt

    @staticmethod
    def _reaction(key="🔖", reacts_to="$tgt", sender="@homer:server"):
        return SimpleNamespace(
            key=key, reacts_to=reacts_to, sender=sender,
            source={"content": {}},
        )

    @staticmethod
    def _target(body, sender="@marge:server"):
        return SimpleNamespace(
            sender=sender, body=body, source={"content": {"body": body}},
        )

    async def test_bookmark_url_message_captures(self, tmp_path):
        bot, cap, txt = self._bot(
            tmp_path, target=self._target("https://example.com/gear"),
        )
        await bot._on_reaction(_room(room_id="!r:server"), self._reaction())
        assert len(cap) == 1 and not txt
        assert cap[0]["url"] == "https://example.com/gear"
        assert cap[0]["sender"] == "@marge:server"   # message author, not reactor
        assert cap[0]["capture_id"] == "$tgt"         # idempotent on target id

    async def test_bookmark_text_message_captures_as_note(self, tmp_path):
        bot, cap, txt = self._bot(
            tmp_path, target=self._target("remember the boiler service in March"),
        )
        await bot._on_reaction(_room(), self._reaction())
        assert len(txt) == 1 and not cap
        assert txt[0]["text"].startswith("remember the boiler")
        assert txt[0]["capture_id"] == "$tgt"

    async def test_bookmark_embedded_url_passes_hint(self, tmp_path):
        bot, cap, txt = self._bot(
            tmp_path, target=self._target("camping gear list https://example.com/x"),
        )
        await bot._on_reaction(_room(), self._reaction())
        assert len(cap) == 1
        assert cap[0]["url"] == "https://example.com/x"
        assert cap[0]["hint"] == "camping gear list"

    async def test_variation_selector_emoji_still_dispatches(self, tmp_path):
        bot, cap, _ = self._bot(tmp_path, target=self._target("https://example.com"))
        await bot._on_reaction(_room(), self._reaction(key="🔖\uFE0F"))
        assert len(cap) == 1

    async def test_pushpin_emoji_dispatches(self, tmp_path):
        bot, cap, _ = self._bot(tmp_path, target=self._target("https://example.com"))
        await bot._on_reaction(_room(), self._reaction(key="📌"))
        assert len(cap) == 1

    async def test_unregistered_emoji_ignored(self, tmp_path):
        bot, cap, txt = self._bot(tmp_path, target=self._target("https://example.com"))
        await bot._on_reaction(_room(), self._reaction(key="👍"))
        assert not cap and not txt

    async def test_bot_reactor_ignored(self, tmp_path):
        bot, cap, txt = self._bot(tmp_path, target=self._target("https://example.com"))
        await bot._on_reaction(
            _room(), self._reaction(sender="@archivist-bot:server"),
        )
        assert not cap and not txt

    async def test_bot_authored_target_not_bookmarked(self, tmp_path):
        # 🔖 on the bot's own filing must not re-capture the filing.
        bot, cap, txt = self._bot(
            tmp_path,
            target=self._target("Filed: passport", sender="@archivist-bot:server"),
        )
        await bot._on_reaction(_room(), self._reaction())
        assert not cap and not txt


class TestPinnedNoteCapture:
    """What a person gets back for pinning a message.

    📌 is now the only way to keep a message in a room with other
    people in it: the ambient path reads a long message there as
    conversation and leaves it alone. That promotion is what makes
    both of these matter.

    A gesture that is the sole way in has to say it registered. Filing
    a note runs a classifier, which is seconds of nothing on a local
    model, and the reactor is left wondering whether the pin took. 👀
    is the same "picked this up" the bot already gives a pasted link
    and an uploaded file; a pinned note was the one path without it.

    And a note kept in a topic room belongs to that topic. The reactor
    is not necessarily the author and neither of them is the point --
    the room is. Filing it under whoever tapped the emoji buries a
    shared topic's note in a personal bucket, where the rest of the
    family's search scopes (`['family/', '<them>/']`) will never see
    it.
    """

    TOPIC_BINDING = SimpleNamespace(
        bucket="family/camping",
        seed_topics=["camping"],
        display_name="Camping",
        scope="shared",
        slug="camping",
    )

    def _bot(self, tmp_path, *, binding, target_body="remember the boiler service"):
        """A bot whose capture pipeline records instead of filing.

        `ArchivistCaptures.reply` is stubbed: the outcome-to-reply mapping
        (✅ / ❌ / the threaded card) is pinned in its own tests, and
        letting it run here would drag the presenter in for no gain.
        What this class asserts is what happens *before* the reply --
        the acknowledgement and the routing.
        """
        captures, reactions = [], []

        class _RecordingPipeline:
            async def capture_text(self, **kwargs):
                captures.append(kwargs)
                return SimpleNamespace(status="captured")

        async def _react(room_id, event_id, emoji):
            reactions.append((event_id, emoji))

        async def _binding(_room, _sender):
            return binding

        async def _reply(*_a, **_kw):
            return None

        bot = _build_bot(
            tmp_path, services=SimpleNamespace(capture=_RecordingPipeline()),
        )
        bot._react = _react
        bot._rooms.topic_binding = _binding
        bot._captures.reply = _reply

        async def _get_event(room_id, event_id):
            return SimpleNamespace(event=SimpleNamespace(
                sender="@marge:server", body=target_body,
                source={"content": {"body": target_body}},
            ))

        bot._client = SimpleNamespace(
            room_get_event=_get_event, rooms={"!r:server": _room()},
        )
        return bot, captures, reactions

    @staticmethod
    def _pin(sender="@homer:server"):
        return SimpleNamespace(
            key="📌", reacts_to="$tgt", sender=sender, source={"content": {}},
        )

    async def test_pinning_acknowledges_the_message_it_will_file(self, tmp_path):
        """👀 lands on the pinned message, so the reactor knows the pin
        took while the classifier is still working."""
        bot, _captures, reactions = self._bot(tmp_path, binding=None)
        await bot._on_reaction(_room(), self._pin())
        assert ("$tgt", "\U0001F440") in reactions, (
            "a pinned message must be acknowledged on the message itself"
        )

    async def test_a_pin_in_a_topic_room_files_under_that_topic(self, tmp_path):
        """The room decides the bucket. A note pinned in `Thema: Camping`
        is the family's camping note, not the pinner's."""
        bot, captures, _reactions = self._bot(
            tmp_path, binding=self.TOPIC_BINDING,
        )
        await bot._on_reaction(_room(), self._pin())
        assert len(captures) == 1
        assert captures[0]["bucket"] == "family/camping"
        assert captures[0]["seed_topics"] == ["camping"]

    async def test_a_pin_outside_a_topic_room_keeps_sender_routing(self, tmp_path):
        """No topic binding, no override. A plain room still files under
        the message's author, which is what the personal bucket is for."""
        bot, captures, _reactions = self._bot(tmp_path, binding=None)
        await bot._on_reaction(_room(), self._pin())
        assert len(captures) == 1
        assert captures[0]["bucket"] is None
        assert captures[0]["sender_mxid"] == "@marge:server"


class TestRetryReaction:
    """🔁 / 🔄 — the recovery gesture for a filing that failed.

    Filing can time out or hit a service that was restarting, and until
    now the work was simply lost: nothing in chat could start it again.
    Retry re-dispatches whichever handler owns that kind of message, so
    a family member fixes a failed archive the same way they started it,
    by reacting on the message the ❌ is sitting on.
    """

    def _bot(self, tmp_path, *, target):
        bot = _build_bot(tmp_path)
        calls = []

        async def _archive_source(room, event, tgt, tgt_id):
            calls.append(("source", tgt_id))

        async def _on_file(room, ev):
            calls.append(("file", getattr(ev, "event_id", None)))

        bot._reactions.archive_source = _archive_source
        bot._on_file = _on_file

        async def _get_event(room_id, event_id):
            return SimpleNamespace(event=target)

        bot._client = SimpleNamespace(room_get_event=_get_event)
        return bot, calls

    @staticmethod
    def _reaction(key="🔁"):
        return SimpleNamespace(
            key=key, reacts_to="$tgt", sender="@homer:server",
            source={"content": {}},
        )

    @staticmethod
    def _target(content):
        return SimpleNamespace(
            sender="@mail-bot:server", event_id="$tgt", source={"content": content},
        )

    async def test_retry_on_a_source_card_archives_it_again(self, tmp_path):
        bot, calls = self._bot(tmp_path, target=self._target({
            "body": "From: school",
            "dev.famstack.source": {"source": "email", "raw_content": "hi"},
        }))
        await bot._on_reaction(_room(), self._reaction())
        assert calls == [("source", "$tgt")]

    async def test_retry_on_an_upload_files_it_again(self, tmp_path):
        bot, calls = self._bot(tmp_path, target=self._target({
            "msgtype": "m.file", "url": "mxc://server/abc", "body": "scan.pdf",
        }))
        await bot._on_reaction(_room(), self._reaction())
        assert calls == [("file", "$tgt")]

    async def test_counterclockwise_variant_also_retries(self, tmp_path):
        bot, calls = self._bot(tmp_path, target=self._target({
            "msgtype": "m.image", "url": "mxc://server/abc",
        }))
        await bot._on_reaction(_room(), self._reaction(key="🔄"))
        assert calls == [("file", "$tgt")]

    async def test_retry_on_a_plain_message_does_nothing(self, tmp_path):
        # Nothing to redo: 🔁 is a recovery gesture, not a second way to
        # capture a message that was never processed in the first place.
        bot, calls = self._bot(tmp_path, target=self._target({"body": "hello"}))
        await bot._on_reaction(_room(), self._reaction())
        assert calls == []


class TestOutcomeGlyph:
    """After a capture/filing finishes, the bot marks the source message
    with a terminal glyph alongside the 👀: ✅ when something was filed,
    ❌ on a genuine failure, nothing for a silent drop. The detailed
    reply lives in a thread, so this is the at-a-glance timeline signal."""

    CHECK = "✅"
    CROSS = "❌"

    def _bot(self, tmp_path):
        bot = _build_bot(tmp_path, services=SimpleNamespace(vault=VaultContext(language="en", shared_bucket="family")))
        reacts = []

        async def _react(room_id, eid, emoji):
            reacts.append(emoji)

        async def _noop(*a, **k):
            return None

        bot._react = _react
        bot._answer = _noop
        bot._send = _noop
        return bot, reacts

    async def test_capture_success_checks(self, tmp_path, monkeypatch):
        bot, reacts = self._bot(tmp_path)
        monkeypatch.setattr("stacklets.docs.bot.archivist_captures.render_capture_reply", lambda *a, **k: "x")
        o = SimpleNamespace(
            status="captured", source_title_hint="t", classification={},
            display_link="http://x", transcript=None, envelope=None, scope=None,
            blocked_reason=None, captured_at=None, vault_path=None)
        await bot._captures.reply("!r:server", o, "$tgt")
        assert reacts == [self.CHECK]

    async def test_blocked_capture_still_checks_because_it_filed(self, tmp_path, monkeypatch):
        """A link card is a successful capture. The 🔒 line explains why
        there is no summary, but the entry exists, so the glyph is ✅ --
        ❌ would say nothing was kept, which is the old lie."""
        bot, reacts = self._bot(tmp_path)
        monkeypatch.setattr("stacklets.docs.bot.archivist_captures.render_capture_reply", lambda *a, **k: "x")
        o = SimpleNamespace(
            status="captured", source_title_hint="t", classification={},
            display_link="https://www.decathlon.de/", transcript=None,
            envelope=None, scope=None, blocked_reason="challenge", captured_at=None, vault_path=None)
        await bot._captures.reply("!r:server", o, "$tgt")
        assert reacts == [self.CHECK]

    @pytest.mark.parametrize("status,words", [
        (404, "not found (404"),
        (410, "not found (410"),
        (429, "too many requests"),
        (500, "error (500)"),
    ])
    async def test_an_http_error_link_names_the_status(self, tmp_path, status, words):
        bot, _ = self._bot(tmp_path)
        o = SimpleNamespace(
            display_link="https://example.com/x",
            blocked_reason=f"http_error:{status}")

        reply, _html = bot._captures._with_blocked_note(o, "body", None)

        assert words in reply
        assert "Saved the link." in reply

    async def test_capture_extract_failed_crosses(self, tmp_path):
        bot, reacts = self._bot(tmp_path)
        o = SimpleNamespace(status="extract_failed", failure_reason="url")
        await bot._captures.reply("!r:server", o, "$tgt")
        assert reacts == [self.CROSS]

    async def test_capture_empty_gets_no_glyph(self, tmp_path):
        bot, reacts = self._bot(tmp_path)
        await bot._captures.reply("!r:server", SimpleNamespace(status="empty"), "$tgt")
        assert reacts == []

    async def test_filing_success_checks(self, tmp_path):
        bot, reacts = self._bot(tmp_path)
        o = SimpleNamespace(status="filed_no_details", display_name="x", link="y")
        await bot._documents.reply("!r:server", o, "$tgt")
        assert reacts == [self.CHECK]

    async def test_filing_ocr_failed_crosses(self, tmp_path):
        bot, reacts = self._bot(tmp_path)
        o = SimpleNamespace(status="ocr_failed", display_name="x")
        await bot._documents.reply("!r:server", o, "$tgt")
        assert reacts == [self.CROSS]


class TestALockedPdfReply:
    """A PDF that opens only with a password gets the same line in the
    documents room and in a capture room, worded in the bot's language."""

    def _bot(self, tmp_path, language="en"):
        bot = _build_bot(tmp_path, services=SimpleNamespace(
            vault=VaultContext(language=language, shared_bucket="family")))
        bot.language = language
        answers = []

        async def _react(room_id, eid, emoji):
            return None

        async def _answer(room_id, text, reply_to, **kw):
            answers.append(text)

        bot._react = _react
        bot._answer = _answer
        return bot, answers

    async def test_the_documents_room_says_to_remove_the_password(self, tmp_path):
        from stacklets.docs.bot.document_pipeline import FilingOutcome

        bot, answers = self._bot(tmp_path)
        await bot._documents.reply(
            "!d:server", FilingOutcome(status="password_protected", display_name="tax.pdf"),
            "$up")
        assert "tax.pdf" in answers[0]
        assert "opens only with a password" in answers[0]
        assert "send it again" in answers[0]

    async def test_a_capture_room_says_to_remove_the_password(self, tmp_path):
        bot, answers = self._bot(tmp_path)
        o = CaptureOutcome(status="extract_failed", failure_reason="password_protected",
                           source_title_hint="locked.pdf")
        await bot._captures.reply("!c:server", o, "$up")
        assert "locked.pdf" in answers[0]
        assert "opens only with a password" in answers[0]

    async def test_a_capture_room_answers_in_german(self, tmp_path):
        bot, answers = self._bot(tmp_path, language="de")
        o = CaptureOutcome(status="extract_failed", failure_reason="password_protected",
                           source_title_hint="locked.pdf")
        await bot._captures.reply("!c:server", o, "$up")
        assert "Passwort" in answers[0]
        assert "locked.pdf" in answers[0]


class TestAFailedClassificationCanBeRetried:
    """The document is filed even when the AI server fails. The reply used
    to tell the family to run `stack up ai`, which is wrong on a stack
    that uses a server elsewhere, and carried no filing envelope, so a
    reply in its thread went to search. It says to reply to try again,
    and that reply finds the document."""

    def _answered(self, tmp_path, **outcome):
        from stacklets.docs.bot.matching import build_document_event
        bot = _build_bot(tmp_path)
        sent = []

        async def _answer(room_id, text, reply_to, *, metadata=None, **_):
            sent.append((text, metadata))

        async def _noop(*a, **k):
            return None

        bot._answer, bot._react = _answer, _noop
        o = SimpleNamespace(
            status="enriched", display_name="policy.pdf", doc_id=2, link="http://x/2",
            has_text=True, classify_enabled=True, classification={},
            envelope=build_document_event(2, {}), **outcome)
        return bot, o, sent

    @pytest.mark.parametrize("error", [("unavailable", "HTTP 400"),
                                       ("timeout", "60s"),
                                       ("model_missing", "qwen")])
    async def test_the_reply_says_how_to_retry_and_carries_the_filing(self, tmp_path, error):
        bot, o, sent = self._answered(tmp_path, llm_error=error)

        await bot._documents.reply("!r:server", o, "$upload")

        (text, metadata), = sent
        assert "Reply here" in text
        assert "stack up ai" not in text
        assert bot._corrections._target_doc_id(metadata["dev.famstack.event"]) == 2

    async def test_an_empty_classification_can_be_retried_too(self, tmp_path):
        bot, o, sent = self._answered(tmp_path, llm_error=None)

        await bot._documents.reply("!r:server", o, "$upload")

        (text, metadata), = sent
        assert "Reply here" in text
        assert bot._corrections._target_doc_id(metadata["dev.famstack.event"]) == 2


class TestFilingWithoutAI:
    """With no AI server configured the archivist turns classification
    off and still files every document. The family then gets the plain
    short card of the document: its title as the link to the card. It used
    to get "Something went wrong" after the filing had succeeded (#348)."""

    @pytest.mark.parametrize("language", ["en", "de"])
    async def test_the_reply_is_the_documents_card_with_its_title_as_the_link(
            self, tmp_path, monkeypatch, language):
        monkeypatch.setenv("LANGUAGE", language)
        bot = _build_bot(tmp_path)
        sent = []

        async def _answer(room_id, text, reply_to, **_):
            sent.append(text)

        async def _noop(*a, **k):
            return None

        bot._answer, bot._react = _answer, _noop
        o = SimpleNamespace(
            status="enriched", display_name="electricity-bill.pdf", doc_id=7,
            link="http://x/7", has_text=True, classify_enabled=False, classification={},
            llm_error=None, envelope=None)

        await bot._documents.reply("!r:server", o, "$upload")

        (text,) = sent
        assert text == "📄 [electricity-bill.pdf](http://x/7)"


class TestPastePredicate:
    """`_looks_like_paste` is the gate between "chat in a capture room"
    and "this is content to summarize and file." The heuristic is
    length-based: a paste is at least 100 stripped characters.

    Anything shorter is treated as conversation and ignored. This is
    a deliberate undershoot — users who want short notes captured
    will paste them with enough context to clear the threshold."""

    @pytest.mark.parametrize("text", [
        # A typical Reddit-style paste — multi-paragraph, multi-line.
        ("Came across this thread on local inference benchmarks.\n\n"
         "Top comment claims 60 tok/s on M2 Pro with 8B quantized.\n"
         "Source: https://reddit.com/r/LocalLLaMA/comments/xyz"),
        # A long single-line paste — no newline but well over 100 chars.
        "This is a long-form paste typed as one continuous line by a "
        "user who really wanted to capture this thought in full, " * 2,
    ])
    def test_recognizes_paste(self, text):
        assert ArchivistBot._looks_like_paste(text)

    @pytest.mark.parametrize("text", [
        "ok",
        "thanks!",
        "?",
        "what's the status",
        "hello bot",
        "scan",
        # Multi-line short reply — still chat-shaped.
        "yes\nno",
    ])
    def test_short_chat_not_paste(self, text):
        assert not ArchivistBot._looks_like_paste(text)

    def test_empty_not_paste(self):
        assert not ArchivistBot._looks_like_paste("")
        assert not ArchivistBot._looks_like_paste("   \n\n  ")


# ── Reply fallback stripping ──────────────────────────────────────────────

class TestStripReplyFallback:
    """Matrix injects a `>`-quoted fallback at the top of a reply body so
    clients without rich-reply support still see context. The bot wants
    only the user's actual text — what comes after the fallback."""

    def test_strips_single_line_quoted_fallback(self):
        from stack.matrix.messages import strip_reply_fallback as _strip_reply_fallback
        body = (
            "> <@bot:test.local> Filed: Duff Insurance Kfz-Versicherung (#42)\n"
            "\n"
            "this is for Marge, not Homer"
        )
        assert _strip_reply_fallback(body) == "this is for Marge, not Homer"

    def test_strips_multi_line_quoted_fallback(self):
        from stack.matrix.messages import strip_reply_fallback as _strip_reply_fallback
        body = (
            "> <@bot:test.local> Filed: Duff Insurance (#42)\n"
            "> \n"
            "> Insurance | Homer | Invoice | Duff Insurance | 2026-03-15\n"
            "\n"
            "wrong year, it's actually 2025"
        )
        assert _strip_reply_fallback(body) == "wrong year, it's actually 2025"

    def test_no_quoted_block_returns_body_as_is(self):
        # A direct message without a reply — strip should leave it alone.
        from stack.matrix.messages import strip_reply_fallback as _strip_reply_fallback
        assert _strip_reply_fallback("plain question") == "plain question"

    def test_only_quoted_block_returns_empty(self):
        # If the body has no content after the fallback, the user's reply
        # is empty. Handler upstream should ignore an empty hint.
        from stack.matrix.messages import strip_reply_fallback as _strip_reply_fallback
        assert _strip_reply_fallback("> <@bot> Filed (#42)") == ""


# ── Mention as routing signal ─────────────────────────────────────────────

@pytest.fixture
def bot_with_recorder(tmp_path):
    """Build a bot wired with stubs that record handler dispatches.

    Avoids any I/O. The handlers under test (ArchivistSearch.search,
    _handle_capture, _handle_text_capture) are replaced with
    recorders so we can assert which branch fired with which query.
    """
    bot = _build_bot(tmp_path)
    calls: list[tuple[str, str]] = []

    async def _record_search(room_id, query, reply_to=None, *, sender=None):
        calls.append(("search", query))

    async def _record_capture(room_id, url, sender, reply_to=None,
                              *, ctx=None, capture_id=None, user_hint=None):
        calls.append(("capture_url", url))

    async def _record_text_capture(room_id, text, sender, reply_to=None,
                                   *, ctx=None, capture_id=None, transcribed=False,
                                   caption="", sent_at=""):
        calls.append(("capture_text", text))

    async def _record_url(room_id, url, reply_to=None, **kw):
        calls.append(("paperless_url", url))

    async def _record_send(*a, **kw):
        calls.append(("send", a[1] if len(a) > 1 else ""))

    bot._search.search = _record_search
    bot._captures.capture_url = _record_capture
    bot._captures.capture_text = _record_text_capture
    bot._documents.file_url = _record_url
    bot._send = _record_send
    # Correction lookup needs the client; short-circuit it. What it
    # resolves is pinned in test_archivist_corrections.py.
    bot._corrections.anchor = lambda *_a, **_kw: _none_coro()
    # The per-room welcome path runs ahead of routing decisions in
    # `_on_text` / `_on_file`. These tests focus on the routing
    # dispatch, not the welcome -- stub it out so the recorded
    # calls list stays clean. The welcome itself has its own test
    # file: tests/unit/stacklets/test_archivist_welcome.py.
    bot._rooms.welcome_if_needed = lambda *_a, **_kw: _none_coro()
    return bot, calls


class TestMentionRoutesToSearch:
    """Mention promotes any free-text message to a search query, in any
    room. The mxid is stripped first so command matching and search see
    the actual content the user typed.

    These tests poke `_on_text` directly with a fake room/event and
    intercept handler calls. The dispatcher logic is the bit we're
    pinning; the handlers themselves are exercised elsewhere.
    """

    @staticmethod
    def _text_event(body, sender="@homer:server", *, mentions=None):
        content = {}
        if mentions is not None:
            content["m.mentions"] = {"user_ids": mentions}
        return SimpleNamespace(
            body=body,
            sender=sender,
            event_id="$evt:server",
            server_timestamp=1,
            source={"content": content},
        )

    @staticmethod
    def _room_obj(*, alias="#family-chat:server", members=None):
        return SimpleNamespace(
            room_id="!room:server",
            canonical_alias=alias,
            name=None,
            users={uid: object() for uid in (members or [BOT_ID, "@homer:server", "@marge:server"])},
        )


    @pytest.mark.asyncio
    async def test_mention_in_group_room_routes_to_search(self, bot_with_recorder):
        """A short free-text query in a group room is normally ignored,
        but a mention promotes it to search. The mxid is stripped so
        the search sees just "Pollos"."""
        bot, calls = bot_with_recorder
        room = self._room_obj()
        event = self._text_event(f"{BOT_ID} Pollos", mentions=[BOT_ID])
        await bot._on_text(room, event)
        assert calls == [("search", "Pollos")]

    @pytest.mark.asyncio
    async def test_paste_alone_in_a_room_still_captures(self, bot_with_recorder):
        """The mention is the gate. Without it, a long paste in a
        non-docs room continues to route to text capture — mention is
        an additive signal, not a replacement for the capture flow.

        One human, so nobody is being talked *to*: a long message here
        is material dropped for the archivist."""
        bot, calls = bot_with_recorder
        room = self._room_obj(members=[BOT_ID, "@homer:server"])
        long_text = "x" * 150
        event = self._text_event(long_text)
        await bot._on_text(room, event)
        assert calls == [("capture_text", long_text)]

    @pytest.mark.asyncio
    async def test_paste_with_other_people_present_is_left_alone(
        self, bot_with_recorder,
    ):
        """Two or more people means the room is a conversation, and
        length stops meaning anything there: people write long messages
        to each other all day and almost none of it is meant to be kept.
        Guessing produced notes titled after somebody's error message.

        The archivist keeps quiet. Keeping something is 📌, which is
        explicit and visible in the timeline."""
        bot, calls = bot_with_recorder
        room = self._room_obj(
            members=[BOT_ID, "@homer:server", "@marge:server"],
        )
        event = self._text_event("x" * 150)
        await bot._on_text(room, event)
        assert calls == []

    @pytest.mark.asyncio
    async def test_a_link_is_still_bookmarked_with_people_present(
        self, bot_with_recorder,
    ):
        """Only the guessing stops. Pasting a URL is a deliberate act
        rather than a turn in a conversation, so it is filed in any room
        exactly as before."""
        bot, calls = bot_with_recorder
        room = self._room_obj(
            members=[BOT_ID, "@homer:server", "@marge:server"],
        )
        event = self._text_event("https://example.com/tent-poles")
        await bot._on_text(room, event)
        assert calls == [("capture_url", "https://example.com/tent-poles")]

    @pytest.mark.asyncio
    async def test_pinning_keeps_it_anyway(self, bot_with_recorder):
        """The escape hatch, and the reason turning the guess off is
        safe: 📌 on the very message the ambient path ignored files it,
        at any length, in any room, under any room mode."""
        bot, calls = bot_with_recorder
        room = self._room_obj(
            members=[BOT_ID, "@homer:server", "@marge:server"],
        )
        long_text = "x" * 150
        target = self._text_event(long_text)
        await bot._on_text(room, target)
        assert calls == []

        bot._client = SimpleNamespace(
            room_get_event=lambda _r, _e: _resp(target),
        )
        await bot._on_reaction(room, SimpleNamespace(
            sender="@marge:server", key="📌", reacts_to="$evt:server",
        ))
        assert calls == [("capture_text", long_text)]

    @pytest.mark.asyncio
    async def test_mention_overrides_capture_for_long_text(self, bot_with_recorder):
        """A long pasted query *with* a mention is the user explicitly
        asking — search wins over the capture default."""
        bot, calls = bot_with_recorder
        room = self._room_obj()
        body = f"{BOT_ID} " + ("did marge mention pollos lately " * 8)
        event = self._text_event(body, mentions=[BOT_ID])
        await bot._on_text(room, event)
        assert len(calls) == 1
        kind, query = calls[0]
        assert kind == "search"
        assert BOT_ID not in query  # mxid stripped
        assert "pollos" in query.lower()

    @pytest.mark.asyncio
    async def test_bare_mention_routes_to_help(self, bot_with_recorder):
        """A ping with nothing else falls back to the welcome message
        so the user gets something useful instead of an empty search."""
        bot, calls = bot_with_recorder
        room = self._room_obj()
        event = self._text_event(f"{BOT_ID}", mentions=[BOT_ID])
        await bot._on_text(room, event)
        assert calls and calls[0][0] == "send"  # welcome text via _send

    @pytest.mark.asyncio
    async def test_mention_with_url_still_routes_url(self, bot_with_recorder):
        """URL routing isn't changed by mention — `@bot https://x` in
        a non-docs room still bookmarks the URL."""
        bot, calls = bot_with_recorder
        room = self._room_obj()
        event = self._text_event(f"{BOT_ID} https://example.com/x", mentions=[BOT_ID])
        await bot._on_text(room, event)
        assert calls == [("capture_url", "https://example.com/x")]


async def _none_coro():
    return None


async def _resp(event):
    """A `room_get_event` response wrapping one event."""
    return SimpleNamespace(event=event)


class TestSpokenMessagesAreDeliberate:
    """A voice memo is a deliberate handover, the way a link or an upload
    is. Holding the mic button for thirty seconds is not a turn in a
    conversation, so the ambient-capture gate that silences long *typed*
    messages in a shared room must not silence it.

    Routing is otherwise identical to typed text — that is the whole
    point of decoding speech in the transport. What differs is only the
    "is this material or chatter?" heuristic, which is the same judgement
    the gate already makes in favour of links and files.
    """

    @staticmethod
    def _event(body, *, transcribed, sender="@homer:server"):
        content: dict = {}
        if transcribed:
            content[voice.TRANSCRIPT_KEY] = {
                "source_msgtype": "m.audio",
                "url": "mxc://server/abc",
            }
        return SimpleNamespace(
            body=body, sender=sender, event_id="$evt:server",
            server_timestamp=1, source={"content": content},
        )

    @staticmethod
    def _shared_room():
        """A topic room with two humans in it — the shape that closes the
        ambient gate for typed text."""
        return SimpleNamespace(
            room_id="!room:server",
            canonical_alias="#topic-camping:server",
            name="Topic: Camping",
            users={uid: object() for uid in
                   (BOT_ID, "@homer:server", "@marge:server")},
        )

    # Comfortably under the 100-char paste threshold, so nothing but the
    # spoken-ness can be carrying it past the gate.
    SHORT = "Book the campsite for July."

    @pytest.mark.asyncio
    async def test_a_memo_is_captured_in_a_room_with_other_people(
        self, bot_with_recorder,
    ):
        bot, calls = bot_with_recorder
        await bot._on_text(
            self._shared_room(), self._event(self.SHORT, transcribed=True),
        )
        assert calls == [("capture_text", self.SHORT)]

    @pytest.mark.asyncio
    async def test_the_same_words_typed_stay_chatter(self, bot_with_recorder):
        """The contrast that makes the rule honest: it is the deliberate
        act being recognised, not the words."""
        bot, calls = bot_with_recorder
        await bot._on_text(
            self._shared_room(), self._event(self.SHORT, transcribed=False),
        )
        assert calls == []

    @pytest.mark.asyncio
    async def test_the_capture_is_told_the_words_were_transcribed(
        self, bot_with_recorder,
    ):
        """So the reply quotes them back — the sender's only chance to
        catch whisper mishearing them without opening the vault."""
        bot, seen = bot_with_recorder
        flags: list[bool] = []

        async def _record(room_id, text, sender, reply_to=None, *, ctx=None,
                          capture_id=None, transcribed=False, caption="", sent_at=""):
            flags.append(transcribed)

        bot._captures.capture_text = _record
        await bot._on_text(
            self._shared_room(), self._event(self.SHORT, transcribed=True),
        )
        assert flags == [True]

    @pytest.mark.asyncio
    async def test_an_audio_files_caption_reaches_the_capture(
        self, bot_with_recorder,
    ):
        """A recording posted with a caption is captured like a photo
        posted with one: the caption travels with it."""
        bot, _ = bot_with_recorder
        captions: list[str] = []

        async def _record(room_id, text, sender, reply_to=None, *, ctx=None,
                          capture_id=None, transcribed=False, caption="", sent_at=""):
            captions.append(caption)

        bot._captures.capture_text = _record
        event = self._event(self.SHORT, transcribed=True)
        event.source["content"][voice.TRANSCRIPT_KEY].update(
            filename="kurs.m4a", body="Notizen vom Töpferkurs",
        )
        await bot._on_text(self._shared_room(), event)
        assert captions == ["Notizen vom Töpferkurs"]

    @pytest.mark.asyncio
    async def test_a_mention_still_asks_rather_than_files(
        self, bot_with_recorder,
    ):
        """Speaking to the bot is asking it something, exactly as typing
        to it is. Deliberateness decides capture, never who is addressed."""
        bot, calls = bot_with_recorder
        event = self._event("Archivist, where is the campsite booking?",
                            transcribed=True)
        event.source["content"]["m.mentions"] = {"user_ids": [BOT_ID]}
        await bot._on_text(self._shared_room(), event)
        assert [c[0] for c in calls] == ["search"]


class TestAnUploadKeepsItsFile:
    """A capture entry pointed at an mxc URL and nothing else, which is
    a pointer into the homeserver's media store and no promise that the
    file is still there in ten years. An upload into a capture room now
    also lands in the media archive the wiki serves, and the pipeline
    is told where it went so the entry can name it.

    The bytes are kept here rather than in the pipeline because this is
    the layer that has the event: the room, the sender and the moment,
    which is what the archive records beside the file.
    """

    # 2026-03-14 09:30 UTC, which is the folder the file lands in.
    WHEN = int(datetime(2026, 3, 14, 9, 30, tzinfo=timezone.utc).timestamp() * 1000)

    def _bot(self, tmp_path):
        calls: list[dict] = []

        class _RecordingPipeline:
            async def capture_binary(self, **kwargs):
                calls.append(kwargs)
                return SimpleNamespace(status="captured")

        async def _binding(_room, _sender):
            return None

        async def _reply(*_a, **_kw):
            return None

        bot = _build_bot(
            tmp_path, services=SimpleNamespace(capture=_RecordingPipeline()),
        )
        bot._rooms.topic_binding = _binding
        bot._captures.reply = _reply
        bot._client = SimpleNamespace(rooms={"!r:server": _room()})
        return bot, calls

    async def _upload(self, bot, **over):
        args = dict(
            room_id="!r:server", file_data=b"%PDF-1.4 anmeldung",
            mime="application/pdf", filename="Anmeldung Schwimmkurs.pdf",
            source_uri="mxc://home.local/abcdef", sender_mxid="@marge:server",
            capture_id="$upload", captured_ts=self.WHEN,
        )
        args.update(over)
        await bot._captures.capture_binary(
            ctx=context_for(bot._client.rooms["!r:server"],
                            bot_user_id=bot.user_id, config={}), **args)

    async def test_the_file_lands_where_the_wiki_will_serve_it(
            self, tmp_path, monkeypatch):
        store = tmp_path / "media"
        monkeypatch.setenv("MEDIA_ARCHIVE_DIR", str(store))
        bot, calls = self._bot(tmp_path)

        await self._upload(bot)

        # The link is site-rooted and the bytes are not under the site:
        # the wiki container mounts the store at that same name.
        assert calls[0]["kept_media"]["original"] == "/media/2026/03/upload.pdf"
        assert (store / "2026" / "03" / "upload.pdf").read_bytes() == \
            b"%PDF-1.4 anmeldung"

    async def test_the_file_remembers_the_room_it_was_posted_in(
            self, tmp_path, monkeypatch):
        """The name in the archive is a scrubbed event id and the
        folders are a date. Everything else about the upload is in the
        record beside it or nowhere."""
        store = tmp_path / "media"
        monkeypatch.setenv("MEDIA_ARCHIVE_DIR", str(store))
        bot, _ = self._bot(tmp_path)

        await self._upload(bot)

        record = json.loads(
            (store / "2026" / "03" / "upload.json")
            .read_text(encoding="utf-8"))
        assert record["room_id"] == "!r:server"
        assert record["sender"] == "@marge:server"
        assert record["filename"] == "Anmeldung Schwimmkurs.pdf"
        assert record["source"] == "capture"

    async def test_a_capture_still_files_when_there_is_nowhere_to_keep_it(
            self, tmp_path, monkeypatch):
        """The docs stacklet runs without memory installed, so no
        archive is configured. Filing is what the user asked for; the
        copy is a bonus and never a precondition."""
        monkeypatch.delenv("MEDIA_ARCHIVE_DIR", raising=False)
        bot, calls = self._bot(tmp_path)

        await self._upload(bot)

        assert calls[0]["kept_media"] is None
        assert calls[0]["file_data"] == b"%PDF-1.4 anmeldung"


class TestTheReplyPointsAtThePage:
    """What the "saved" message links to.

    The footer used to be the source: the URL that was pasted, or a
    placeholder for typed text. That is the message directly above the
    reply in the room, so it repeated what the sender already had and
    left out the only new fact, which is where the capture was filed.
    """

    def _outcome(self, capture_id="$abc:server"):
        data = {"vault_path": "family/camping/notes/2026/09/x.md"}
        if capture_id:
            data["capture_id"] = capture_id
        return CaptureOutcome(
            status="captured",
            classification={"title": "Boiler service"},
            display_link="https://example.org/boiler",
            envelope={"type": "capture.filed", "data": data},
        )

    def test_the_link_addresses_the_capture_by_id(self, tmp_path, monkeypatch):
        """Not by vault path: a capture re-scopes when a second person
        joins the room, a topic gets renamed, a correction rewrites the
        title. The id is assigned once and never rewritten."""
        monkeypatch.setenv("LINK_BASE_URL", "https://home.example.org/go")
        bot = _build_bot(tmp_path)

        link = bot._captures.capture_link(self._outcome())

        assert link == "https://home.example.org/go/capture/%24abc%3Aserver"

    def test_a_capture_that_never_landed_has_nothing_to_link(
        self, tmp_path, monkeypatch,
    ):
        """No mirror, no page. The caller falls back to the source."""
        monkeypatch.setenv("LINK_BASE_URL", "https://home.example.org/go")
        bot = _build_bot(tmp_path)

        assert bot._captures.capture_link(self._outcome(capture_id=None)) == ""

    def test_no_home_base_means_no_link_rather_than_a_broken_one(
        self, tmp_path, monkeypatch,
    ):
        """Core renders LINK_BASE_URL; until it has, the namespace is not
        reachable and posting a URL into it would be a dead link."""
        monkeypatch.delenv("LINK_BASE_URL", raising=False)
        bot = _build_bot(tmp_path)

        assert bot._captures.capture_link(self._outcome()) == ""

