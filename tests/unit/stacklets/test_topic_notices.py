"""What a topic room shows while famstack collects and when it has filed.

With `!config entries grouped`, the archivist reacts 📥 on the first message of a
person's group, says nothing while the group is open, and at filing removes
the 📥, sets ✅ and posts one notice: the title, the counts, a link to the topic page
at the entry and the hint to reply in its thread. Its envelope lists the
event id of every message of the entry, so a notice that is in the room
already is not posted again. The room's welcome explains the one-go entry
and "--".

The archivist is built as in `test_archivist_topic_groups.py`, over a real
memory. The chat port here keeps the text, the envelope and the reactions
the bot sent, and the room's history serves those notices back, as the
homeserver does.
"""

# ruff: noqa: F811  (the imported fixtures are used by name as test arguments)
from __future__ import annotations

import json
from types import SimpleNamespace


from stack.bot import CHECK, EYES
from stack.message_groups.held import HeldMessage
from stacklets.docs.bot.topic_room.desk import WAITING, file_topic_group
from tests.unit.stacklets.topic_room_archivist import (  # noqa: F401  (fixtures)
    ALONE, BLUE, BORDER, MARGE, MINUTE, QUILT, T0, Matrix, bots, build, files_in, join, memory, photo, said,
)

NOTICE_TYPE = "m.room.message"


class Room(Matrix):
    """The Matrix client whose history holds what the bot posted."""

    def __init__(self):
        super().__init__()
        self.posted: list[SimpleNamespace] = []

    async def room_messages(self, room_id, message_filter=None, **kwargs):
        if (message_filter or {}).get("types") == [NOTICE_TYPE]:
            return SimpleNamespace(chunk=list(reversed(self.posted)))
        return await super().room_messages(room_id, **kwargs)


class Posts:
    """What the bot sent: its notices with their envelopes, its reactions."""

    def __init__(self, matrix: Room, eyes: dict):
        self._matrix = matrix
        self._eyes = eyes   # the bot's own record of its 👀, as `_react` keeps it
        self.notices: list[dict] = []
        self.reactions: list[tuple[str, str, str]] = []   # (reaction id, event id, emoji)
        self.removed: list[str] = []

    async def send(self, room_id, text, reply_to=None, *, metadata=None, html=None, **_):
        self.notices.append({"room": room_id, "to": reply_to, "text": text, "html": html,
                             "event": (metadata or {}).get("dev.famstack.event")})
        self._matrix.posted.append(SimpleNamespace(
            sender="@archivist-bot:simpson",
            source={"content": {"body": text, **(metadata or {})}}))

    async def react(self, _room_id, event_id, emoji):
        reaction_id = f"$r{len(self.reactions) + 1}"
        self.reactions.append((reaction_id, event_id, emoji))
        if emoji == EYES:
            self._eyes[(_room_id, event_id)] = reaction_id
        else:   # a result replaces the 👀 the bot recorded, as microbot's `_react` does
            self.removed.append(self._eyes.pop((_room_id, event_id), None))
        return reaction_id

    async def unreact(self, _room_id, reaction_id):
        self.removed.append(reaction_id)

    def waiting_on(self) -> list[str]:
        return [event for _, event, emoji in self.reactions if emoji == WAITING]

    def waiting_left(self) -> list[str]:
        return [event for rid, event, emoji in self.reactions
                if emoji == WAITING and rid not in self.removed]

    def eyes_on(self) -> list[str]:
        return [event for _, event, emoji in self.reactions if emoji == EYES]

    def eyes_left(self) -> list[str]:
        return [event for rid, event, emoji in self.reactions
                if emoji == EYES and rid not in self.removed]


def archivist_in_quilt(memory, tmp_path, bots, *, window: int | None = 30):
    matrix = Room()
    bot, _ = build(memory, tmp_path, window=window, matrix=matrix)
    bots.append(bot)
    posts = Posts(matrix, bot._eyes_reactions)
    bot._send, bot._react, bot._unreact = posts.send, posts.react, posts.unreact
    bot.link_base_url = "http://home.example/go"
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)
    return bot, room, posts


async def marge_sends(bot, room) -> int:
    """2 photos and 2 lines, a minute apart; returns the last time."""
    await bot._on_file(room, photo("$p1", MARGE, T0))
    await bot._on_file(room, photo("$p2", MARGE, T0 + MINUTE))
    await bot._on_text(room, said("$l1", MARGE, BLUE, T0 + 2 * MINUTE))
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + 3 * MINUTE))
    return T0 + 3 * MINUTE


# ── 1, 2: the sign while the group is open ───────────────────────────────


async def test_the_first_message_of_a_group_gets_a_sign_and_the_rest_nothing(
        memory, tmp_path, bots):
    """Given a 30 minute window, when Marge sends 2 photos and 2 lines, then
    famstack reacts 📥 on the first photo only, never 👀, and posts nothing."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)

    await marge_sends(bot, room)

    assert posts.waiting_on() == ["$p1"]
    assert posts.eyes_on() == []
    assert posts.notices == []


async def test_a_message_replayed_by_the_drain_gets_no_second_sign(memory, tmp_path, bots):
    """Given the first message of a group that carries a 📥, when the drain
    hands it over again, then no second 📥 is set."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))

    assert posts.waiting_on() == ["$l1"]


async def test_the_close_marker_alone_gets_no_sign(memory, tmp_path, bots):
    """Given nothing is open, when Marge sends "--", then it gets no 📥."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)

    await bot._on_text(room, said("$end", MARGE, "--", T0))

    assert posts.reactions == []


# ── 3: the filed notice ──────────────────────────────────────────────────


async def test_filing_removes_the_sign_and_posts_one_notice_with_counts_and_a_link(
        memory, tmp_path, bots):
    """Given the group of 2 photos and 2 lines is open, when Marge sends
    "--", then the 📥 is lifted, her "--" has ✅ and no 👀 was set,
    and one notice answers her "--": the
    title, "2 messages, 2 photos", the link to the topic page and
    the hint. Its envelope lists the four event ids."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)
    last = await marge_sends(bot, room)

    await bot._on_text(room, said("$end", MARGE, "--", last + MINUTE))

    assert posts.waiting_left() == []
    assert posts.eyes_on() == []
    assert ("$end", CHECK) in [(event, emoji) for _, event, emoji in posts.reactions]
    [notice] = posts.notices
    assert notice["to"] == "$end"
    assert notice["text"].startswith("Filed: **Lisa wants the blue squares")
    assert "2 messages, 2 photos" in notice["text"]
    assert "Open in Quilt for Lisa ›" in notice["text"]
    assert "/topic/marge/quilt-for-lisa#note-" in notice["text"]
    assert notice["text"].rstrip().endswith("Reply in this thread to correct or add.")
    assert notice["event"]["type"] == "capture.filed"
    assert notice["event"]["data"]["event_ids"] == ["$p1", "$p2", "$l1", "$l2"]


async def test_a_group_closed_by_the_wait_is_answered_at_its_last_message(
        memory, tmp_path, bots):
    """Given Marge sends 2 photos and 2 lines and no "--", when the window
    ends, then the ✅ and the notice go to her last line."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)
    last = await marge_sends(bot, room)

    await bot._topics.run(last + 31 * MINUTE)

    assert ("$l2", CHECK) in [(event, emoji) for _, event, emoji in posts.reactions]
    [notice] = posts.notices
    assert notice["to"] == "$l2"


async def test_a_notice_that_is_in_the_room_is_not_posted_again(memory, tmp_path, bots):
    """Given the notice of a filed group is in the room, when the filing is
    handed over again (a stop between the write and the notice), then the
    room holds that one notice only."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)
    last = await marge_sends(bot, room)
    await bot._on_text(room, said("$end", MARGE, "--", last + MINUTE))
    held = [HeldMessage(e, MARGE, T0 + n, "text", BLUE)
            for n, e in enumerate(["$p1", "$p2", "$l1", "$l2"])]

    await file_topic_group(bot, QUILT, held, "$end")

    assert len(posts.notices) == 1


async def test_a_failed_history_read_posts_the_notice_and_warns(memory, tmp_path, bots):
    """Given the room's history cannot be read, when a group is filed, then
    the notice is posted anyway (a second one is better than none) and the
    failed read is logged as a warning."""
    from loguru import logger

    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)
    last = await marge_sends(bot, room)

    async def broken(*_a, **_k):
        raise OSError("homeserver away")
    bot._client.room_messages = broken
    warnings: list[str] = []
    sink = logger.add(lambda m: warnings.append(str(m)), level="WARNING")
    try:
        await bot._on_text(room, said("$end", MARGE, "--", last + MINUTE))
    finally:
        logger.remove(sink)

    assert len(posts.notices) == 1
    assert any("homeserver away" in w for w in warnings)


async def test_a_group_of_only_links_keeps_the_notice_of_each_bookmark(
        memory, tmp_path, bots):
    """Given Marge sends one link and "--", then the bookmark's own notice
    is posted as for a link outside a group, not the filed notice."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)
    link = said("$k1", MARGE, "https://quilting-corner.example/binding", T0)

    await bot._on_text(room, link)
    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    assert len(posts.notices) == 1
    assert not posts.notices[0]["text"].startswith("Filed:")
    assert posts.notices[0]["to"] == "$k1"
    assert posts.waiting_on() == ["$k1"]
    assert posts.waiting_left() == []   # let go without a note: no reaction stays
    assert posts.eyes_left() == []


async def test_a_group_of_only_links_files_no_note_for_the_words_between(
        memory, tmp_path, bots):
    """Given Marge sends "look", then a link, then "--", then the link is
    filed as a bookmark and the word is dropped: no note, one notice."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)

    await bot._on_text(room, said("$w1", MARGE, "look", T0))
    await bot._on_text(room, said("$k1", MARGE, "https://quilting-corner.example/binding", T0 + 1000))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    assert len(posts.notices) == 1
    assert posts.notices[0]["to"] == "$k1"
    assert not files_in(memory, r"^marge/quilt-for-lisa/notes/")


# ── 4: no window ─────────────────────────────────────────────────────────


async def test_with_no_window_a_message_is_answered_as_outside_a_group(memory, tmp_path, bots):
    """Given a window of 0, when Marge sends one line, then it is filed at
    once and answered as in a room without grouping: its 👀 gives way to
    the result, and the notice names the card."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots, window=0)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))

    assert posts.waiting_on() == []
    assert posts.eyes_left() == []
    [notice] = posts.notices
    assert notice["text"].startswith("📝 [Lisa wants the blue squares")
    assert notice["event"]["data"]["capture_id"] == "$l1"


# ── 5: the welcome ───────────────────────────────────────────────────────


def welcome(bot, room) -> str:
    return bot._rooms.welcome_text_for(room, bot._room_context(room))


def test_the_topic_welcome_names_the_command_that_turns_entries_on(memory, tmp_path, bots):
    """Given a topic room in `single` mode, then the welcome names
    `!config entries grouped`, in German too. With a window of 0 it says nothing."""
    bot, room, _ = archivist_in_quilt(memory, tmp_path, bots, window=None)
    assert "`!config entries grouped`" in welcome(bot, room)

    bot.language = "de"
    german = welcome(bot, room)
    assert "`!config entries grouped`" in german and "Eintrag" in german

    none, none_room, _ = archivist_in_quilt(memory, tmp_path, bots, window=0)
    assert "!config entries" not in welcome(none, none_room)


def test_the_grouped_welcome_names_the_waiting_sign_in_both_languages(memory, tmp_path, bots):
    """Given a topic room that groups its entries, then its welcome names the
    glyph the archivist sets on a waiting group, and not 👀, in German too."""
    bot, room, _ = archivist_in_quilt(memory, tmp_path, bots)

    for language in ("en", "de"):
        bot.language = language
        text = bot._rooms.welcome_text_for(room, bot._room_context(room), entries="grouped")
        assert WAITING in text and EYES not in text, language


async def test_a_held_message_with_an_old_eyes_sign_is_filed_and_the_sign_removed(
        memory, tmp_path, bots):
    """Given a state file from before the waiting sign, whose first message
    carries the id of a 👀, when Marge sends "--", then the message is filed
    as outside a group and that reaction is removed by its id."""
    bot, room, posts = archivist_in_quilt(memory, tmp_path, bots)
    held = {"event_id": "$l1", "sender": MARGE, "ts": T0, "kind": "text", "body": BLUE,
            "caption": "", "sign": "$old-eyes"}
    bot._topics.state_path.parent.mkdir(parents=True, exist_ok=True)
    bot._topics.state_path.write_text(json.dumps({QUILT: {
        "messages": [held], "closed": [], "newest_ts": T0, "back_off": {}, "filed": []}}),
        encoding="utf-8")

    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    assert "$old-eyes" in posts.removed
    [notice] = posts.notices
    assert notice["text"].startswith("📝 [Lisa wants the blue squares")
