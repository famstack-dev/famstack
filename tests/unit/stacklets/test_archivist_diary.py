"""The archivist in the memories room: quiet, except about the diary.

The memories room is the family's own. The archivist posts each diary
card as a notice in a thread on the entry's first message, once a day.
The first time it adds one notice that says how to correct a card, and
after two weeks without a new memory one notice that invites the next. A reply in a card's
thread corrects the card. Anything else the family posts there is theirs
and gets no answer: no filing, no search, no welcome, no reaction.

Routing is driven from the outside with Matrix shapes taken from the
spec (the same fixtures as `test_archivist_corrections.py`). The daily
job calls `stack memory diary` in a subprocess; here that boundary is
stood in by a report in the shape the CLI prints, and the rig runs the
real one.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "lib"))

from stacklets.docs.bot import diary_room  # noqa: E402
from stacklets.docs.bot.archivist import ArchivistBot  # noqa: E402
from stacklets.docs.bot.archivist_texts import t as _t  # noqa: E402
from test_archivist_corrections import FakeMatrix, _message, _thread_relation  # noqa: E402

BOT_ID = "@archivist-bot:server"
MARGE = "@marge:server"
ROOM_ID = "!memories:server"


def _t_en(key, **kw):
    return _t("en", key, **kw)


def _card(entry_id="e1", *, posted=False, at=1_800_000_000_000, **kw):
    card = {"entry_id": entry_id, "path": f"family/diary/entries/2026/09/2026-09-20-{entry_id}.md",
            "root": f"${entry_id}", "room_id": ROOM_ID, "date": "2026-09-20",
            "date_label": "Sunday, 20 September 2026", "date_basis": "spoken",
            "title": "Sandcastle at the lake", "summary": "Lisa and Bart built a sandcastle.",
            "facts": ["Place: lake"], "persons": ["Lisa", "Bart"], "tags": ["Family Life"],
            "state": "new", "posted": posted, "at": at}
    card.update(kw)
    return card


# ── When the job runs ─────────────────────────────────────────────────


class TestTheDailyJob:

    def _at(self, hour, minute=0, day=24):
        return datetime(2026, 9, day, hour, minute).astimezone()

    def test_not_before_its_time(self):
        assert not diary_room.job_due("07:30", "2026-09-23", self._at(7, 29))

    def test_at_its_time(self):
        assert diary_room.job_due("07:30", "2026-09-23", self._at(7, 30))

    def test_once_a_day(self):
        assert not diary_room.job_due("07:30", "2026-09-24", self._at(20))

    def test_a_mac_that_slept_through_the_morning_catches_up_when_it_wakes(self):
        assert diary_room.job_due("07:30", "2026-09-22", self._at(14))

    def test_a_malformed_time_never_runs(self):
        assert not diary_room.job_due("half past seven", "", self._at(14))

    def test_the_time_is_the_households_not_the_containers(self, monkeypatch):
        """The bot runner's clock is UTC. 07:30 means 07:30 where the family
        lives, and a day is their day."""
        monkeypatch.setenv("TIMEZONE", "Europe/Berlin")
        now = diary_room.household_now(datetime(2026, 9, 24, 5, 30, tzinfo=timezone.utc))
        assert (now.hour, now.minute) == (7, 30)
        assert now.date().isoformat() == "2026-09-24"
        late = diary_room.household_now(datetime(2026, 9, 24, 22, 30, tzinfo=timezone.utc))
        assert late.date().isoformat() == "2026-09-25"

    def test_without_a_household_timezone_it_uses_utc(self, monkeypatch):
        monkeypatch.delenv("TIMEZONE", raising=False)
        now = diary_room.household_now(datetime(2026, 9, 24, 5, 30, tzinfo=timezone.utc))
        assert now.hour == 5


# ── What gets announced ───────────────────────────────────────────────


class TestWhatIsAnnounced:

    def test_the_report_is_the_last_line_the_cli_prints(self):
        out = 'published family/diary/2026/09.md\n{"cards": [], "new": 0}\n'
        assert diary_room.read_report(out) == {"cards": [], "new": 0}
        assert diary_room.read_report("no report here") is None

    def test_a_card_whose_thread_has_its_notice_is_not_posted_again(self):
        fresh, older = diary_room.to_announce(
            {"cards": [_card("a", posted=True), _card("b")]}, since_ms=0)
        assert [c["entry_id"] for c in fresh] == ["b"] and older == 0

    def test_on_the_first_run_the_backlog_is_counted_not_posted(self):
        """A room with years of memories would otherwise get hundreds of
        threads in one morning."""
        fresh, older = diary_room.to_announce(
            {"cards": [_card("old", at=1_000), _card("new", at=5_000)]}, since_ms=2_000)
        assert [c["entry_id"] for c in fresh] == ["new"] and older == 1

    def test_the_card_reads_like_the_archivists_other_filings(self):
        """The same shape as a document's filing reply: the title and the
        day, then the diary card as the card browser shows it: the people,
        the summary, the facts. No hashtags: a topic with a space in it
        breaks one."""
        text = diary_room.card_text(_card(), _t_en)

        assert text == ("📔 **Sandcastle at the lake** · Sunday, 20 September 2026\n\n"
                        "Lisa, Bart\n\nLisa and Bart built a sandcastle.\n\n- Place: lake")

    def test_a_card_shows_at_most_five_facts(self):
        text = diary_room.card_text(_card(facts=[f"Fact: {i}" for i in range(8)]), _t_en)
        assert "Fact: 4" in text and "Fact: 5" not in text

    def test_the_first_cards_say_how_to_correct_them(self):
        assert "Reply here" in diary_room.card_text(_card(), _t_en, hint=True)
        assert "Reply here" not in diary_room.card_text(_card(), _t_en)

    def test_the_introduction_says_how_to_correct_a_card(self):
        text = diary_room.summary_text(3, link="http://h/go/topic/diary", t=_t_en)

        assert text.startswith("❤️ 3 new memories are in the family diary. Each has a card")
        assert text.endswith("[Open the diary](http://h/go/topic/diary)")


# ── The room ──────────────────────────────────────────────────────────


def _memories_room():
    return SimpleNamespace(room_id=ROOM_ID, canonical_alias="#memories:server", name=None,
                           users={uid: object() for uid in (BOT_ID, MARGE, "@homer:server")})


@pytest.fixture
def bot(tmp_path):
    bot = ArchivistBot(homeserver="http://homeserver", user_id=BOT_ID, password="x",
                       session_dir=tmp_path)
    bot._client = FakeMatrix()
    bot.sent: list[tuple] = []
    bot.routed: list[tuple] = []

    async def _send(room_id, text, reply_to=None, **kw):
        bot.sent.append((room_id, text, reply_to, kw))

    async def _react(room_id, event_id, emoji):
        bot.sent.append(("react", event_id, emoji))

    async def _record(*a, **kw):
        bot.routed.append(a)

    bot._send = _send
    bot._react = _react
    bot._search.search = _record
    bot._captures.capture_text = _record
    bot._corrections.reprocess_document = _record
    bot._corrections.reprocess_capture = _record
    # A family could switch the room to react to everything. The memories
    # room must stay quiet anyway, so the tests grant it.
    bot._room_mode_allows_react = lambda _ctx: True
    return bot



def _card_thread(bot):
    """Marge's memo and the archivist's card notice in its thread."""
    client = bot._client
    client.add(_message("$memo", MARGE, "voice-message.ogg"))
    client.add(_message("$card", BOT_ID, "📔 Sandcastle",
                        content={"msgtype": "m.notice", **_thread_relation("$memo")},
                        envelope=diary_room.envelope(_card(root="$memo"),
                                                     diary_room.CARD_FILED, actor=BOT_ID)),
               thread_root="$memo")


class TestTheMemoriesRoomIsTheFamilys:

    @pytest.mark.asyncio
    async def test_a_memo_with_a_link_is_not_filed(self, bot):
        """Elsewhere a link is saved as a bookmark. Here it is part of a
        memory, and the diary keeps it with the rest."""
        memo = _message("$m", MARGE, "Photos from the zoo: https://photos.example.org/zoo")
        await bot._on_text(_memories_room(), memo)
        assert bot.sent == [] and bot.routed == []

    @pytest.mark.asyncio
    async def test_a_photo_is_not_filed(self, bot):
        event = _message("$p", MARGE, "IMG_1.jpg", content={
            "msgtype": "m.image", "url": "mxc://server/abc"})
        await bot._on_file(_memories_room(), event)
        assert bot.sent == [] and bot.routed == []

    @pytest.mark.asyncio
    async def test_no_welcome_is_posted(self, bot):
        room = _memories_room()
        await bot._rooms.welcome_if_needed(room, bot._room_context(room))
        assert bot.sent == []

    def test_a_voice_memo_is_left_to_the_diary(self, bot):
        """Decoding it would show the archivist typing under every memo."""
        memo = _message("$v", MARGE, "voice-message.ogg", content={"msgtype": "m.audio"})
        in_thread = _message("$w", MARGE, "voice-message.ogg",
                             content={"msgtype": "m.audio", **_thread_relation("$memo")})
        assert bot._wants_voice(_memories_room(), memo) is False
        assert bot._wants_voice(_memories_room(), in_thread) is True

    @pytest.mark.asyncio
    async def test_a_reply_in_a_card_thread_corrects_the_card(self, bot):
        _card_thread(bot)
        seen = []

        async def correct(room_id, event, found, words):
            seen.append((room_id, event.event_id, found["data"]["entry_id"], words))

        bot._diary.correct = correct
        event = _message("$fix", MARGE, "That was the 20th, and Bart built the tower.",
                         content=_thread_relation("$memo", falls_back_to="$card"))
        await bot._on_text(_memories_room(), event)

        assert seen == [(ROOM_ID, "$fix", "e1", "That was the 20th, and Bart built the tower.")]
        assert bot.routed == []

    @pytest.mark.asyncio
    async def test_a_thread_without_our_card_is_the_familys_conversation(self, bot):
        bot._client.add(_message("$memo", MARGE, "voice-message.ogg"))
        seen = []

        async def correct(*a):
            seen.append(a)

        bot._diary.correct = correct
        event = _message("$chat", "@homer:server", "So proud of her!",
                         content=_thread_relation("$memo"))
        await bot._on_text(_memories_room(), event)
        assert seen == [] and bot.sent == []


class TestTheDailyJobPostsWhatIsNew:

    @pytest.mark.asyncio
    async def test_the_how_to_is_shown_once_then_only_the_cards(self, bot, monkeypatch):
        """The first announcement introduces the feature and how to correct
        a card. After that each card in its thread is announcement enough:
        a daily count in the room repeats it."""
        import json as _json
        days = iter([
            {"room_id": ROOM_ID, "cards": [_card("a", at=2_000_000_000_000)]},
            {"room_id": ROOM_ID, "cards": [_card("b", at=2_000_000_000_000)]},
        ])

        async def cli(*args, timeout):
            return 0, _json.dumps(next(days)) + "\n", ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))
        await bot._diary.run_job(datetime(2026, 9, 25, 7, 30, tzinfo=timezone.utc))

        first_card, first_summary, second_card = [s[1] for s in bot.sent]
        assert "Reply here" in first_card and "card in the thread" in first_summary
        assert "Reply here" not in second_card

    @pytest.mark.asyncio
    async def test_cards_go_to_their_threads_and_one_summary_to_the_room(self, bot, monkeypatch):
        report = {"room_id": ROOM_ID, "new": 2, "kept_as_edited": [],
                  "cards": [_card("a", at=2_000_000_000_000),
                            _card("b", at=2_000_000_000_000),
                            _card("c", posted=True)]}

        async def cli(*args, timeout):
            import json
            return 0, json.dumps(report) + "\n", ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)
        bot.link_base_url = "http://h/go"
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))

        threads = [(s[2], s[3]["thread_root_event_id"], s[3]["msgtype"],
                    s[3]["metadata"]["dev.famstack.event"]["type"]) for s in bot.sent[:2]]
        assert threads == [("$a", "$a", "m.notice", "diary.filed"),
                           ("$b", "$b", "m.notice", "diary.filed")]
        room_id, summary, reply_to, kw = bot.sent[2]
        assert summary.startswith("❤️ 2 new memories are in the family diary.")
        assert reply_to is None and kw["msgtype"] == "m.notice"
        assert len(bot.sent) == 3

    @pytest.mark.asyncio
    async def test_a_failed_run_waits_before_it_tries_again(self, bot, monkeypatch):
        """The AI server being down at 07:30 must not start a compile every
        minute until it is back."""
        calls = []

        async def cli(*args, timeout):
            calls.append(args)
            return 1, "", "LLM unreachable"

        monkeypatch.setattr(diary_room, "_diary_cli", cli)
        start = datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc)
        await bot._diary.run_job(start)
        assert bot._diary.may_run(start + timedelta(minutes=10)) is False
        assert bot._diary.may_run(start + timedelta(minutes=31)) is True
        assert bot.sent == [] and len(calls) == 1

    @pytest.mark.asyncio
    async def test_a_day_with_nothing_new_is_silent(self, bot, monkeypatch):
        async def cli(*args, timeout):
            return 0, '{"room_id": "%s", "cards": [], "new": 0}\n' % ROOM_ID, ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))
        assert bot.sent == []

    @pytest.mark.asyncio
    async def test_the_backlog_is_counted_in_the_introduction_and_never_again(
            self, bot, monkeypatch):
        """Cards older than the first run are counted, not posted, so their
        threads never get a card notice. They must not be counted again
        every morning as if they were new."""
        import json as _json
        old = int(datetime(2026, 1, 10, tzinfo=timezone.utc).timestamp() * 1000)
        report = {"room_id": ROOM_ID, "cards": [_card("old", at=old)]}

        async def cli(*args, timeout):
            return 0, _json.dumps(report) + "\n", ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))
        await bot._diary.run_job(datetime(2026, 9, 25, 7, 30, tzinfo=timezone.utc))
        await bot._diary.run_job(datetime(2026, 9, 26, 7, 30, tzinfo=timezone.utc))

        summaries = [s[1] for s in bot.sent if "family diary" in s[1]]
        assert len(summaries) == 1 and summaries[0].startswith("❤️ 1 new memory is")


def _ms(day: datetime) -> int:
    return int(day.timestamp() * 1000)


def _day(month: int, day: int) -> datetime:
    return datetime(2026, month, day, 7, 30, tzinfo=timezone.utc)


class TestAQuietDiaryGetsOneNudge:
    """Two weeks without a new memory get one notice that invites the
    next. One per quiet stretch: the next memory starts a new one."""

    @pytest.fixture
    def diary(self, bot, monkeypatch):
        """Runs the daily job on a day, with the room holding these cards."""
        import json as _json
        held: list[dict] = []

        async def cli(*args, timeout):
            return 0, _json.dumps({"room_id": ROOM_ID, "cards": held}) + "\n", ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)

        async def run(day, cards):
            held[:] = cards
            await bot._diary.run_job(day)
            return [s[1] for s in bot.sent if "two weeks" in s[1]]

        return run

    @pytest.mark.asyncio
    async def test_two_quiet_weeks_get_one_nudge(self, diary):
        last = _card("a", posted=True, at=_ms(_day(9, 1)))
        assert await diary(_day(9, 14), [last]) == []
        nudges = await diary(_day(9, 15), [last])
        assert nudges == ["📝 No new memory in the family diary for two weeks. "
                          "What have you been up to? A photo, a voice message "
                          "or one sentence is enough."]

    @pytest.mark.asyncio
    async def test_a_longer_silence_is_not_nudged_again(self, diary):
        last = _card("a", posted=True, at=_ms(_day(9, 1)))
        await diary(_day(9, 15), [last])
        await diary(_day(9, 16), [last])
        assert len(await diary(_day(10, 20), [last])) == 1

    @pytest.mark.asyncio
    async def test_the_next_memory_starts_a_new_quiet_stretch(self, diary):
        first = _card("a", posted=True, at=_ms(_day(9, 1)))
        await diary(_day(9, 15), [first])
        later = _card("b", posted=True, at=_ms(_day(9, 20)))
        assert len(await diary(_day(10, 3), [first, later])) == 1
        assert len(await diary(_day(10, 4), [first, later])) == 2

    @pytest.mark.asyncio
    async def test_the_introduction_stands_in_for_the_nudge(self, diary):
        """A first run over a quiet room introduces the diary. A nudge in
        the same breath, or the next morning, says the same thing again."""
        backlog = _card("a", at=_ms(_day(8, 1)))
        assert await diary(_day(9, 15), [backlog]) == []
        assert await diary(_day(9, 16), [{**backlog, "posted": False}]) == []

    @pytest.mark.asyncio
    async def test_an_empty_diary_is_not_nudged(self, diary):
        assert await diary(_day(9, 15), []) == []


# ── The card's title links to its page ────────────────────────────────


class TestTheCardsTitleLinksToItsPage:
    """Every filing reply links its title to the card's page in the
    memory. A diary card's notice does the same, new or corrected."""

    @staticmethod
    def _report_cli(monkeypatch, card):
        import json as _json

        async def cli(*args, timeout):
            return 0, _json.dumps({"room_id": ROOM_ID, "cards": [card]}) + "\n", ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)

    @pytest.mark.asyncio
    async def test_a_new_card_links_its_title(self, bot, monkeypatch):
        self._report_cli(monkeypatch, _card("a", at=2_000_000_000_000,
                                            card_id="diary-1a2b3c4d5e"))
        bot.link_base_url = "https://home.example/go"
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))

        first_line = bot.sent[0][1].split("\n\n")[0]
        assert first_line == ("📔 [Sandcastle at the lake](https://home.example/go/card/"
                              "diary-1a2b3c4d5e) · Sunday, 20 September 2026")

    @pytest.mark.asyncio
    async def test_a_card_without_its_own_id_links_by_its_entry(self, bot, monkeypatch):
        self._report_cli(monkeypatch, _card("a", at=2_000_000_000_000))
        bot.link_base_url = "https://home.example/go"
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))

        assert bot.sent[0][1].startswith(
            "📔 [Sandcastle at the lake](https://home.example/go/diary/a) · ")

    @pytest.mark.asyncio
    async def test_a_corrected_card_links_its_title(self, bot, monkeypatch):
        import json as _json

        async def cli(*args, timeout):
            return 0, _json.dumps(_card(card_id="diary-1a2b3c4d5e")) + "\n", ""

        monkeypatch.setattr(diary_room, "_diary_cli", cli)
        bot.link_base_url = "https://home.example/go"
        fix = _message("$fix", MARGE, "It was the 21st.",
                       content=_thread_relation("$memo", falls_back_to="$card"))
        await bot._diary.correct(ROOM_ID, fix, {"data": {"entry_id": "e1", "root": "$memo"}},
                                 "It was the 21st.")

        notice = next(s[1] for s in bot.sent if s[0] == ROOM_ID)
        assert notice.startswith(
            "✏️ [Sandcastle at the lake](https://home.example/go/card/diary-1a2b3c4d5e)"
            " · Sunday, 20 September 2026 (corrected)")

    @pytest.mark.asyncio
    async def test_without_a_home_address_the_title_stays_bold(self, bot, monkeypatch):
        self._report_cli(monkeypatch, _card("a", at=2_000_000_000_000,
                                            card_id="diary-1a2b3c4d5e"))
        bot.link_base_url = ""
        await bot._diary.run_job(datetime(2026, 9, 24, 7, 30, tzinfo=timezone.utc))

        assert bot.sent[0][1].startswith("📔 **Sandcastle at the lake** · ")

    def test_a_card_with_no_id_keeps_its_bold_title(self):
        assert diary_room.card_link({"title": "Sandcastle at the lake"}, "https://h/go") == ""
        assert diary_room.card_text(_card(), _t_en, link="").startswith(
            "📔 **Sandcastle at the lake** · ")

    @pytest.mark.parametrize("corrected", [False, True])
    def test_german_reads_the_same(self, corrected):
        text = diary_room.card_text(_card(), lambda key, **kw: _t("de", key, **kw),
                                    link="https://h/go/diary/e1", corrected=corrected)
        assert "[Sandcastle at the lake](https://h/go/diary/e1) · Sunday" in text.split("\n")[0]
        assert "**" not in text.split("\n")[0]

    @pytest.mark.parametrize("title", [
        "Plan B] done", "Bart (age 7) [sic", "Ordner C:\\",
        "Look](http://evil.example) here"])
    def test_brackets_in_a_title_neither_break_nor_replace_its_link(self, title):
        """The title is the model's words, so it can hold any bracket.
        As Element shows it, the whole title is the one link, to the card."""
        import re
        from stack.matrix.html import matrix_html

        line = diary_room.card_text(_card(title=title), _t_en,
                                    link="https://h/go/diary/e1").split("\n\n")[0]
        links = re.findall(r'<a href="([^"]*)">(.*?)</a>', matrix_html(line))
        assert links == [("https://h/go/diary/e1", title)]


# ── A "--" files the entry now ────────────────────────────────────────


@pytest.fixture
def compile_cli(monkeypatch):
    """`stack memory diary` at its boundary, for a run on "--".

    Records the arguments of each call and answers with a report that
    holds `cards`. While `hold` is an unset event, a run waits on it, so
    a test can send a second "--" during the first run.
    """
    import json as _json
    cli = SimpleNamespace(calls=[], cards=[], hold=None)

    async def run(*args, timeout):
        cli.calls.append(args)
        if cli.hold is not None:
            await cli.hold.wait()
        return 0, _json.dumps({"room_id": ROOM_ID, "cards": cli.cards,
                               "new": len(cli.cards),
                               "read": {"after": "$filed", "messages": 2}}) + "\n", ""

    monkeypatch.setattr(diary_room, "_diary_cli", run)
    return cli


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _close(event_id="$end", sender=MARGE, **kw):
    return _message(event_id, sender, "--", **kw)


class TestADoubleDashFilesTheEntryNow:
    """A family member ends a memory with "--". The archivist files the
    entries that closed since the newest one on file and posts their
    cards in their threads within minutes, not the next morning."""

    @pytest.mark.asyncio
    async def test_the_entry_is_filed_and_its_card_posted_in_its_thread(
            self, bot, compile_cli):
        compile_cli.cards = [_card("a", at=_now_ms(), root="$end")]

        await bot._on_text(_memories_room(), _close())
        await bot._diary.filing

        assert compile_cli.calls == [("--json", "--since-filed")]
        room_id, text, reply_to, kw = bot.sent[0]
        assert (room_id, reply_to, kw["thread_root_event_id"]) == (ROOM_ID, "$end", "$end")
        assert kw["metadata"]["dev.famstack.event"]["type"] == "diary.filed"
        assert text.startswith("📔 **Sandcastle at the lake**")

    @pytest.mark.asyncio
    async def test_the_morning_job_still_runs_after_a_run_on_double_dash(
            self, bot, compile_cli):
        import json as _json
        compile_cli.cards = [_card("a", at=_now_ms(), root="$end")]

        await bot._on_text(_memories_room(), _close())
        await bot._diary.filing

        state = _json.loads(bot._diary.state_path.read_text(encoding="utf-8"))
        assert "last_run" not in state

    @pytest.mark.asyncio
    async def test_a_double_dash_during_the_run_gets_one_catch_up_run(
            self, bot, compile_cli):
        """Two "--" during one run start one run after it, not two, and
        that run waits for the gap between runs."""
        import asyncio
        bot._diary.file_now_gap = timedelta(milliseconds=50)
        compile_cli.hold = asyncio.Event()

        await bot._on_text(_memories_room(), _close("$end1"))
        await asyncio.sleep(0)
        await bot._on_text(_memories_room(), _close("$end2"))
        await bot._on_text(_memories_room(), _close("$end3"))
        assert len(compile_cli.calls) == 1
        compile_cli.hold.set()
        await bot._diary.catching_up
        await bot._diary.filing

        assert compile_cli.calls == [("--json", "--since-filed")] * 2

    @pytest.mark.asyncio
    async def test_a_double_dash_soon_after_a_run_gets_a_catch_up_run(
            self, bot, compile_cli):
        """The second memory's card comes when the gap is over, not the
        next morning."""
        # A gap far longer than the test: the second "--" falls inside it on
        # any machine. A gap of milliseconds ran out on a slow runner first.
        bot._diary.file_now_gap = timedelta(minutes=10)
        await bot._on_text(_memories_room(), _close("$end1"))
        await bot._diary.filing
        first = bot._diary.filing
        await bot._on_text(_memories_room(), _close("$end2"))
        assert len(compile_cli.calls) == 1

        # The catch-up run has not started yet, because nothing awaited since
        # it was scheduled. Without a gap, it starts at once.
        bot._diary.file_now_gap = timedelta(0)
        await bot._diary.catching_up
        await bot._diary.filing

        assert bot._diary.filing is not first and len(compile_cli.calls) == 2

    def test_runs_on_double_dash_are_two_minutes_apart(self):
        now = datetime(2026, 9, 24, 20, 0, tzinfo=timezone.utc)
        assert diary_room.may_file_now(None, now)
        assert not diary_room.may_file_now(now - timedelta(seconds=30), now)
        assert diary_room.may_file_now(now - timedelta(minutes=2), now)

    @pytest.mark.asyncio
    async def test_after_a_failed_compile_a_double_dash_waits(self, bot, compile_cli):
        """The AI server is likely away; the retry wait of the daily job
        holds for a run on "--" too."""
        import json as _json
        bot._diary.state_path.write_text(_json.dumps(
            {"failed_at": diary_room.household_now().isoformat()}), encoding="utf-8")

        await bot._on_text(_memories_room(), _close())

        assert compile_cli.calls == [] and bot._diary.filing is None

    @pytest.mark.asyncio
    async def test_a_double_dash_in_a_cards_thread_is_a_correction(self, bot, compile_cli):
        _card_thread(bot)
        seen = []

        async def correct(room_id, event, found, words):
            seen.append((event.event_id, words))

        bot._diary.correct = correct
        await bot._on_text(_memories_room(), _close(
            "$fix", content=_thread_relation("$memo", falls_back_to="$card")))

        assert seen == [("$fix", "--")]
        assert compile_cli.calls == [] and bot._diary.filing is None

    @pytest.mark.asyncio
    async def test_a_message_without_a_double_dash_starts_no_run(self, bot, compile_cli):
        await bot._on_text(_memories_room(), _message("$m", MARGE, "Lisa's first concert."))
        await bot._on_text(_memories_room(), _message("$b", MARGE, "- milk"))

        assert compile_cli.calls == [] and bot._diary.filing is None

    @pytest.mark.asyncio
    async def test_another_bots_double_dash_starts_no_run(self, bot, compile_cli):
        await bot._on_text(_memories_room(), _close(sender="@mail-bot:server"))

        assert compile_cli.calls == [] and bot._diary.filing is None
