"""How a topic room files what a person sends in one go, with the route on.

With `!config entries grouped` in a room, a topic room keeps
what a person sends, in the order the drain hands it over, and files it as
one note when the group closes: at a message "--", or `topic_window_minutes`
after the person's last message. The note's sources are all the messages of
the group, keyed by the first one. With the route off (the default), a topic
room files as it always did (`test_archivist_topic_rooms_file.py`).

These tests hand the archivist's handlers (`_on_text`, `_on_file`,
`_on_reaction`) the events the bot runner would, then run the collector's
minute step with a given time (`_topics.run(now_ms)`), as the diary's tests
run its job. They read what Forgejo then holds. The stand-ins are those of
the topic room tests: the classifier, the web, the room's Matrix client and
the bot's chat port. The chat port here also keeps what the bot sent and
the reactions it set; the web here counts the pages it fetched.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from nio import RoomMessagesResponse, RoomMessageText

from stack.bot import voice
from stack.cards.sources import sources_of as read_sources
from stack.memory import MemoryAPI
from stack.web.content import SourceContent
from stacklets.docs.bot.archivist import ArchivistBot
from stacklets.docs.bot.archivist_services import ArchivistServices
from stacklets.docs.bot.capture_pipeline import CapturePipeline
from stacklets.docs.bot.extractors import TextExtractor
from stacklets.docs.bot.git_mirror import GitMirror
from stacklets.docs.bot.vault_context import VaultContext
from tests.memory.unit.instance import running_memory
from tests.unit.stacklets.test_archivist_topic_rooms_file import (
    ALONE, BOT, CAMPER, HOMER, MARGE, PEOPLE, PNG, QUILT, TOGETHER, Matrix, Model, _room,
    card, files_in,
)

T0 = 1_700_000_000_000
MINUTE = 60_000
DAY = 24 * 60 * MINUTE
QUILT_NOTES = r"^marge/quilt-for-lisa/notes/.*\.md$"
QUILT_BOOKMARKS = r"^marge/quilt-for-lisa/bookmarks/.*\.md$"

BLUE = "Lisa wants the blue squares in the middle"
BORDER = "and a yellow border around all of it"


# ── Events, as the drain hands them over ─────────────────────────────────


def said(event_id: str, sender: str, body: str, ts: int, *, content: dict | None = None):
    return SimpleNamespace(event_id=event_id, sender=sender, body=body, server_timestamp=ts,
                           source={"content": {"msgtype": "m.text", "body": body,
                                               **(content or {})}})


def chat_line(event_id: str, sender: str, body: str, ts: int) -> RoomMessageText:
    """A text as the drain reads it from the room's history."""
    event = RoomMessageText.from_dict({
        "type": "m.room.message", "event_id": event_id, "sender": sender,
        "origin_server_ts": ts, "content": {"msgtype": "m.text", "body": body}})
    assert isinstance(event, RoomMessageText)
    return event


def photo(event_id: str, sender: str, ts: int, *, caption: str = ""):
    content = {"msgtype": "m.image", "url": f"mxc://simpson/{event_id.lstrip('$')}",
               "info": {"mimetype": "image/png"}, "filename": f"{event_id.lstrip('$')}.png",
               "body": caption or f"{event_id.lstrip('$')}.png"}
    return SimpleNamespace(event_id=event_id, sender=sender, body=content["body"],
                           server_timestamp=ts, source={"content": content})


def quote_reply(event_id: str, sender: str, words: str, ts: int, *, to: str, quoted: str):
    body = f"> <{sender}> {quoted}\n\n{words}"
    return said(event_id, sender, body, ts,
                content={"m.relates_to": {"m.in_reply_to": {"event_id": to}}})


def edit_of(event_id: str, sender: str, target: str, words: str, ts: int):
    return said(event_id, sender, f"* {words}", ts, content={
        "m.new_content": {"msgtype": "m.text", "body": words},
        "m.relates_to": {"rel_type": "m.replace", "event_id": target}})


# ── The archivist, with the route on or off ──────────────────────────────


@pytest.fixture
def memory(tmp_path, monkeypatch):
    with running_memory(tmp_path / "data", dict(PEOPLE), seeded_by="memory-bot",
                        seeded_as="seed: the Simpsons") as memory:
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(memory.vault))
        monkeypatch.setenv("MEDIA_ARCHIVE_DIR", str(tmp_path / "media"))
        monkeypatch.setenv("LANGUAGE", "en")
        yield memory


class Timeline(Matrix):
    """The Matrix client with one room's history, as the drain reads it.

    The drain pages back from the sync position with a direction; the
    archivist's own reads of its binding events pass a filter and get the
    `Matrix` answer."""

    def __init__(self, history: list):
        super().__init__()
        self.next_batch = "s1"
        self.history = history  # oldest first

    async def room_messages(self, room_id, start=None, direction=None, **kwargs):
        if direction is None:
            return await super().room_messages(room_id, **kwargs)
        return RoomMessagesResponse(room_id=room_id, chunk=list(reversed(self.history)),
                                    start=start, end=None)

    async def update_receipt_marker(self, *_a, **_k):
        return None


class Pages:
    """The web: a page of its own for each link, and the links fetched."""

    def __init__(self):
        self.fetched: list[str] = []

    async def fetch(self, url):
        self.fetched.append(url)
        page = SourceContent(text=f"A page about {url.rsplit('/', 1)[-1]}.", mime="text/html",
                             title_hint=url.rsplit("/", 1)[-1], source_uri=url)
        return SimpleNamespace(content=page, url=url, verdict=SimpleNamespace(name="ok", ok=True),
                               ok=True)


class Reader(Model):
    """The classifier, which also keeps the words sent with each link."""

    def __init__(self):
        super().__init__()
        self.hints: list[str | None] = []

    async def classify_capture(self, *, text, user_hint=None, **kwargs):
        self.hints.append(user_hint)
        return await super().classify_capture(text=text, **kwargs)


class Chat:
    """The bot's chat port: what it sent, and the media it can download.

    `notices` are the replies the bot posted, `reactions` the events it
    reacted to. `downloads` counts media
    downloads; `media_fails` makes them fail. `send_fails` makes the next
    send raise once, as a bot that stops right after its write."""

    def __init__(self):
        self.notices: list[tuple[str, str | None]] = []
        self.reactions: list[str] = []
        self.downloads = 0
        self.media_fails = False
        self.send_fails = False

    async def send(self, room_id, text, reply_to=None, **_):
        if self.send_fails:
            self.send_fails = False
            raise RuntimeError("the bot stopped")
        self.notices.append((room_id, reply_to))

    async def react(self, _room_id, event_id, *_):
        self.reactions.append(event_id)

    async def media(self, _url):
        self.downloads += 1
        return None if self.media_fails else PNG


async def _nothing(*_a, **_k):
    return None


def build(memory, tmp_path, *, session: str = "session", window: int | None = 30,
          matrix: Matrix | None = None) -> tuple[ArchivistBot, Chat]:
    """An archivist over the memory; `window` None leaves the route off.

    A second one over the same `session` is the bot after a restart: it
    reads what the first kept."""
    vault = VaultContext(language="en", shared_bucket="family")
    mirror = GitMirror(data_dir=tmp_path / f"{session}-mirror", vault=vault,
                       memory=MemoryAPI.from_container(memory.environ))
    model, web = Reader(), Pages()
    capture = CapturePipeline(
        url_extractor=web, text_extractor=TextExtractor(), classifier=model, mirror=mirror,
        paperless=None, bot_name="archivist-bot", classify_max_chars=10000,
        capture_keep_body=False, vault=vault)
    services = ArchivistServices(paperless=None, classifier=model, url_extractor=web,
                                 text_extractor=TextExtractor(), mirror=mirror,
                                 vault=vault, pipeline=None, search=None, capture=capture)
    settings = {} if window is None else {"topic_window_minutes": window}
    bot = ArchivistBot(homeserver="http://h", user_id=BOT, password="x",
                       session_dir=tmp_path / session, services=services, **settings)
    bot._client = matrix or Matrix()
    # The rooms' `!config`, as the server holds it: with a window every room has
    # `entries grouped`, unless a test sets `bot.room_configs[room_id]`.
    bot.room_configs = {}
    bot.get_room_config = lambda room_id: _room_config(bot, room_id, grouped=window is not None)
    chat = Chat()
    bot._send, bot._react, bot._set_typing = chat.send, chat.react, _nothing
    bot.web, bot.model = web, model
    bot._download_media = chat.media
    bot._rooms.welcome_if_needed = _nothing
    return bot, chat


async def _room_config(bot, room_id: str, *, grouped: bool) -> dict:
    return bot.room_configs.get(room_id, {"entries": "grouped"} if grouped else {})


@pytest.fixture
async def bots():
    built: list[ArchivistBot] = []
    yield built
    for bot in built:
        if bot._http is not None:
            await bot._http.close()


@pytest.fixture
def archivist(memory, tmp_path, bots):
    bot, chat = build(memory, tmp_path)
    bots.append(bot)
    bot.chat = chat
    return bot


def join(bot, room_id: str, name: str, members: list[str]):
    room = _room(room_id, name, members)
    bot._client.rooms[room_id] = room
    return room


def sources_of(memory, path: str) -> list[dict]:
    """The note's sources as a surface shows them: each with its quote."""
    sidecar = json.loads(memory.text(path.removesuffix(".md") + ".json"))
    return [s.shown() for s in read_sources(memory.text(path), sidecar)]


def ids_of(memory, path: str) -> list[str]:
    return [s["id"] for s in sources_of(memory, path)]


async def marge_sends_photos_and_lines(bot, room) -> int:
    """Marge's 2 photos and 2 lines, a minute apart; returns the last time."""
    await bot._on_file(room, photo("$p1", MARGE, T0))
    await bot._on_file(room, photo("$p2", MARGE, T0 + MINUTE))
    await bot._on_text(room, said("$l1", MARGE, BLUE, T0 + 2 * MINUTE))
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + 3 * MINUTE))
    return T0 + 3 * MINUTE


# ── 1, 2: off by default, and nothing old ────────────────────────────────


async def test_with_the_route_off_a_topic_room_files_each_message_as_before(
        memory, tmp_path, bots):
    """Given `entries` unset, when Marge sends two short lines and
    "--" in her topic room and then pastes a long text, then the lines file
    nothing and the paste is a note at once: the room files as it did."""
    bot, _ = build(memory, tmp_path, window=None)
    bots.append(bot)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))
    assert files_in(memory, QUILT_NOTES) == []

    pasted = "Cut the scraps into squares of ten centimetres.\n" + "Press each seam open. " * 20
    await bot._on_text(room, said("$paste", MARGE, pasted, T0 + 2 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$paste"]


async def test_turning_the_route_on_files_nothing_sent_before(memory, tmp_path, bots):
    """Given months of chat in a topic room that the drain handed over with
    the route off, when the route is turned on, the bot starts again and
    its drain and minute loop run, then nothing old is filed and nothing is
    held, because the drain hands over only what is past its cursor."""
    history = Timeline([chat_line(f"$old{n}", MARGE, BLUE, T0 + n * DAY) for n in range(90)])
    (tmp_path / "session").mkdir()
    (tmp_path / "session" / "archivist-bot-cursor").write_text(json.dumps({QUILT: T0 - DAY}))
    off, _ = build(memory, tmp_path, window=None, matrix=history)
    bots.append(off)
    join(off, QUILT, "Topic: Quilt for Lisa", ALONE)
    off.register_callbacks(history)
    await off._drain()
    assert files_in(memory, QUILT_NOTES) == []

    on, _ = build(memory, tmp_path, matrix=history)
    bots.append(on)
    on.register_callbacks(history)
    await on._drain()
    await on._topics.run(T0 + 120 * DAY)

    assert files_in(memory, QUILT_NOTES) == []
    assert not any(on._topics.holds(QUILT, f"$old{n}") for n in range(90))


# ── 3: one note at the marker, or after the window ───────────────────────


async def test_photos_and_lines_closed_by_the_marker_are_one_note(archivist, memory):
    """Given a 30 minute window, when Marge sends 2 photos and 2 lines and
    then "--", then nothing is filed before the "--", and at it one note in
    her topic's folder with all four messages as its originals, in order."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    last = await marge_sends_photos_and_lines(archivist, room)
    assert files_in(memory, QUILT_NOTES) == []

    await archivist._on_text(room, said("$end", MARGE, "--", last + MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$p1", "$p2", "$l1", "$l2"]
    assert card(memory, path)["tags"][0] == "quilt-for-lisa"
    assert memory.text(path).count("![[") == 2
    assert archivist.chat.notices == [(QUILT, "$p1")]
    assert not archivist._topics.holds(QUILT, "$p1")


async def test_without_the_marker_the_minute_loop_files_the_group_after_the_window(
        archivist, memory):
    """Given a 30 minute window, when Marge sends 2 photos and 2 lines and
    no "--", then the minute loop files nothing 29 minutes after her last
    message, and one note with the four messages 30 minutes after it."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    last = await marge_sends_photos_and_lines(archivist, room)

    await archivist._topics.run(last + 29 * MINUTE)
    assert files_in(memory, QUILT_NOTES) == []

    await archivist._topics.run(last + 30 * MINUTE)
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$p1", "$p2", "$l1", "$l2"]


async def test_a_backlog_handed_over_after_an_outage_is_one_note(archivist, memory):
    """Given Marge sent three lines and "--" a minute apart while the bot
    was down, when the drain hands them over two hours later and the minute
    loop runs in between, then they are one note: the window runs on the
    messages' own times, and the loop leaves a room the drain is still on."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    later = T0 + 120 * MINUTE

    await archivist._on_text(room, said("$1", MARGE, BLUE, T0))
    await archivist._topics.run(later, behind={QUILT})
    await archivist._on_text(room, said("$2", MARGE, BORDER, T0 + MINUTE))
    await archivist._on_text(room, said("$3", MARGE, "and the binding in dark red please",
                                        T0 + 2 * MINUTE))
    assert files_in(memory, QUILT_NOTES) == []
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 3 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$1", "$2", "$3"]


# ── 4: a window of 0 ─────────────────────────────────────────────────────


async def test_with_a_window_of_zero_each_message_is_filed_at_once(memory, tmp_path, bots):
    """Given `topic_window_minutes = 0`, when Marge sends two lines, then
    each is a note of its own as soon as it is handed over."""
    bot, _ = build(memory, tmp_path, window=0)
    bots.append(bot)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    [first] = files_in(memory, QUILT_NOTES)
    await bot._on_text(room, said("$l2", MARGE, BORDER, T0 + MINUTE))

    assert sorted(ids_of(memory, p)[0] for p in files_in(memory, QUILT_NOTES)) == ["$l1", "$l2"]
    assert ids_of(memory, first) == ["$l1"]


# ── 5: one group per person ──────────────────────────────────────────────


async def test_what_homer_writes_in_between_is_his_own_note(archivist, memory):
    """Given Homer and Marge in "Topic: Camper van", when Homer writes
    between Marge's two lines and each ends with "--", then Marge's two
    lines are one note and Homer's line is another."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)

    await archivist._on_text(room, said("$m1", MARGE, "the awning needs new storm straps", T0))
    await archivist._on_text(room, said("$h1", HOMER, "I put the old straps in the shed",
                                        T0 + MINUTE))
    await archivist._on_text(room, said("$m2", MARGE, "and the left pole is bent too",
                                        T0 + 2 * MINUTE))
    await archivist._on_text(room, said("$m3", MARGE, "--", T0 + 3 * MINUTE))
    await archivist._on_text(room, said("$h2", HOMER, "--", T0 + 4 * MINUTE))

    notes = files_in(memory, r"^family/camper-van/notes/.*\.md$")
    assert sorted(ids_of(memory, p) for p in notes) == [["$h1"], ["$m1", "$m2"]]


# ── 6: threads, replies and quote replies ────────────────────────────────


async def test_a_message_in_a_persons_thread_never_reaches_the_collector(archivist, memory):
    """Given Marge's line in her topic room, when Marge writes in a thread
    under it, then that message is not held and files nothing: a thread is
    a conversation of its own."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    root = said("$root", MARGE, "the quilt", T0)
    archivist._client.events["$root"] = root
    threaded = said("$t", MARGE, "the backing fabric came in today", T0 + MINUTE, content={
        "m.relates_to": {"rel_type": "m.thread", "event_id": "$root"}})

    await archivist._on_text(room, threaded)
    await archivist._topics.run(T0 + 60 * MINUTE)

    assert not archivist._topics.holds(QUILT, "$t")
    assert files_in(memory, QUILT_NOTES) == []


async def test_a_quote_reply_and_a_quoted_marker_are_ordinary_messages_of_the_sender(
        archivist, memory):
    """Given Marge's open line, when she quote-replies to it with another
    line and then quote-replies "--", then both lines are one note, its
    words without the quoted fallback, closed at the quoted "--"."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    first = said("$l1", MARGE, BLUE, T0)
    archivist._client.events["$l1"] = first
    await archivist._on_text(room, first)

    reply = quote_reply("$l2", MARGE, BORDER, T0 + MINUTE, to="$l1", quoted=BLUE)
    archivist._client.events["$l2"] = reply
    await archivist._on_text(room, reply)
    await archivist._on_text(room, quote_reply("$end", MARGE, "--", T0 + 2 * MINUTE,
                                               to="$l2", quoted=BORDER))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]
    assert sources_of(memory, path)[1]["quote"].strip() == BORDER


# ── 7: a mention, a question, a command ──────────────────────────────────


async def test_a_question_or_a_command_joins_no_group(archivist, memory):
    """Given the route on, when Marge asks "where did the batting go?" and
    sends "help", then neither is held and the minute loop files nothing:
    they are handled as they were."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, said("$q", MARGE, "where did the batting go?", T0))
    await archivist._on_text(room, said("$help", MARGE, "help", T0 + MINUTE))
    await archivist._topics.run(T0 + 60 * MINUTE)

    assert not archivist._topics.holds(QUILT, "$q")
    assert not archivist._topics.holds(QUILT, "$help")
    assert files_in(memory, QUILT_NOTES) == []
    assert (QUILT, "$help") in archivist.chat.notices


async def test_a_message_that_mentions_the_archivist_joins_no_group(archivist, memory, tmp_path):
    """Given the route on, when Marge mentions the archivist ("@archivist-bot
    help") and then writes a line, then the mention is answered at once and
    never held: the group that files holds only the line."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, said("$ask", MARGE, "@archivist-bot:simpson help", T0))
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0 + MINUTE))
    await archivist._topics.run(T0 + 60 * MINUTE)

    assert (QUILT, "$ask") in archivist.chat.notices
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1"]
    assert "$ask" not in (tmp_path / "session" / "topic-groups.json").read_text()


# ── 8: too little to keep ────────────────────────────────────────────────


async def test_a_few_words_and_nothing_else_are_let_go_after_the_pause(archivist, memory):
    """Given the route on, when Marge sends "ok" and "👍" and the window
    passes, then nothing is filed and the collector holds neither."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, said("$ok", MARGE, "ok", T0))
    await archivist._on_text(room, said("$thumb", MARGE, "👍", T0 + MINUTE))
    await archivist._topics.run(T0 + 2 * MINUTE + 30 * MINUTE)

    assert files_in(memory, QUILT_NOTES) == []
    assert not any(archivist._topics.holds(QUILT, e) for e in ("$ok", "$thumb"))


async def test_a_few_words_closed_by_the_marker_are_filed(archivist, memory):
    """Given the route on, when Marge sends "Kite festival Sunday" and then
    "--", then one note holds that text, the notice for the first message
    follows and the collector no longer holds the group."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, said("$kite", MARGE, "Kite festival Sunday", T0))
    assert files_in(memory, QUILT_NOTES) == []
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$kite"]
    assert "Kite festival Sunday" in memory.text(path)
    assert archivist.chat.notices == [(QUILT, "$kite")]
    assert not archivist._topics.holds(QUILT, "$kite")


async def test_the_marker_alone_files_nothing(archivist, memory):
    """Given the route on, when Marge sends only "--", then nothing is
    filed and no empty note is made."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, said("$end", MARGE, "--", T0))

    assert files_in(memory, QUILT_NOTES) == []
    assert archivist.chat.notices == []


# ── 9: edits ─────────────────────────────────────────────────────────────


async def test_an_edit_of_an_open_message_files_the_new_words(archivist, memory):
    """Given Marge's open line about blue squares, when she edits it to
    green squares and sends "--", then the note holds the new words and
    the edit itself is no message of the note."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0))

    green = "Lisa wants the green squares in the middle"
    await archivist._on_text(room, edit_of("$e1", MARGE, "$l1", green, T0 + MINUTE))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    [source] = sources_of(memory, path)
    assert source["id"] == "$l1"
    assert "green" in source["quote"] and "blue" not in source["quote"]


async def test_an_edit_by_someone_else_leaves_the_line_as_it_was_written(archivist, memory):
    """Given Marge's open line in "Topic: Camper van", when Homer sends an
    edit of it and Marge sends "--", then her line is in the note as she
    wrote it, because a note's words are its sender's."""
    room = join(archivist, CAMPER, "Topic: Camper van", TOGETHER)
    straps = "the awning needs new storm straps"
    await archivist._on_text(room, said("$m1", MARGE, straps, T0))

    await archivist._on_text(room, edit_of("$e1", HOMER, "$m1", "the awning is fine",
                                           T0 + MINUTE))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, r"^family/camper-van/notes/.*\.md$")
    [source] = sources_of(memory, path)
    assert source["id"] == "$m1"
    assert "storm straps" in source["quote"] and "is fine" not in source["quote"]


async def test_an_edit_of_a_message_the_collector_does_not_hold_files_nothing(
        archivist, memory):
    """Given the route on and nothing open, when Marge edits an old message,
    then nothing is filed and nothing is held."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)

    await archivist._on_text(room, edit_of("$e1", MARGE, "$old", BLUE + " please", T0))
    await archivist._topics.run(T0 + 60 * MINUTE)

    assert files_in(memory, QUILT_NOTES) == []
    assert not archivist._topics.holds(QUILT, "$e1")


# ── 10: replays and a stop after the write ───────────────────────────────


async def test_a_replayed_message_is_held_once(archivist, memory):
    """Given Marge's open line, when the drain hands it over again, then the
    note has it once."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    line = said("$l1", MARGE, BLUE, T0)

    await archivist._on_text(room, line)
    await archivist._on_text(room, line)
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1"]


async def test_a_stop_after_the_write_gets_the_card_on_file_on_the_next_run(
        archivist, memory):
    """Given a group whose note was written but whose notice failed, when
    the minute loop runs again, then the core finds the card on file and
    writes nothing, the notice is posted and the group is let go."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0))
    await archivist._on_text(room, said("$l2", MARGE, BORDER, T0 + MINUTE))
    archivist.chat.send_fails = True

    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))
    written = memory.forgejo.new_commits()
    assert len(files_in(memory, QUILT_NOTES)) == 1 and archivist._topics.holds(QUILT, "$l1")

    await archivist._topics.run(T0 + 120 * MINUTE)

    assert memory.forgejo.new_commits() == written
    assert archivist.chat.notices == [(QUILT, "$l1")]
    assert not archivist._topics.holds(QUILT, "$l1")


async def test_a_replayed_message_of_a_filed_group_writes_nothing(archivist, memory):
    """Given a filed group, when the drain replays its first photo and the
    window passes, then the core finds the card on file and nothing new is
    written."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    last = await marge_sends_photos_and_lines(archivist, room)
    await archivist._on_text(room, said("$end", MARGE, "--", last + MINUTE))
    written = memory.forgejo.new_commits()

    await archivist._on_file(room, photo("$p1", MARGE, T0))
    await archivist._topics.run(last + 120 * MINUTE)

    assert memory.forgejo.new_commits() == written
    assert not archivist._topics.holds(QUILT, "$p1")


async def test_a_filed_group_whose_card_was_deleted_does_not_come_back(archivist, memory):
    """Given a filed group, when its card is deleted in Forgejo and the
    drain replays the group's line and its "--", then nothing is filed
    again: the collector remembers the filed messages, because the filing
    core cannot find a deleted card on file."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    line, end = said("$l1", MARGE, BLUE, T0), said("$end", MARGE, "--", T0 + MINUTE)
    await archivist._on_text(room, line)
    await archivist._on_text(room, end)
    [path] = files_in(memory, QUILT_NOTES)
    memory.edited_in_forgejo({}, removed=(path, path.removesuffix(".md") + ".json"))

    await archivist._on_text(room, line)
    await archivist._on_text(room, end)
    await archivist._topics.run(T0 + 120 * MINUTE)

    assert files_in(memory, QUILT_NOTES) == []


# ── 11: 📌 and 🔁 on a held message ───────────────────────────────────────


async def test_a_pin_or_a_retry_on_a_held_message_files_nothing_new(archivist, memory):
    """Given Marge's open line and photo, when she pins the line with 📌
    and reacts 🔁 on the photo, then nothing is filed, and the "--" still
    files the one note with both."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    line, picture = said("$l1", MARGE, BLUE, T0), photo("$p1", MARGE, T0 + MINUTE)
    archivist._client.events.update({"$l1": line, "$p1": picture})
    await archivist._on_text(room, line)
    await archivist._on_file(room, picture)

    await archivist._on_reaction(room, SimpleNamespace(sender=MARGE, key="📌", reacts_to="$l1"))
    await archivist._on_reaction(room, SimpleNamespace(sender=MARGE, key="🔁", reacts_to="$p1"))
    assert files_in(memory, QUILT_NOTES) == []

    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$p1"]


# ── 12: a failed filing, a broken state file ─────────────────────────────


async def test_a_failed_filing_waits_and_files_after_its_back_off(archivist, memory):
    """Given Marge's photo group, when its photo cannot be downloaded, then
    nothing is filed, the collector keeps the group and does not try again
    the next minute, and files it once the back-off has passed."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    archivist.chat.media_fails = True
    await archivist._on_file(room, photo("$p1", MARGE, T0))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))
    tries = archivist.chat.downloads
    assert files_in(memory, QUILT_NOTES) == [] and archivist._topics.holds(QUILT, "$p1")

    await archivist._topics.run(T0 + 2 * MINUTE)
    assert archivist.chat.downloads == tries

    archivist.chat.media_fails = False
    await archivist._topics.run(T0 + 120 * MINUTE)
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$p1"]


async def test_a_group_that_failed_to_file_stays_its_own_note(archivist, memory):
    """Given Marge's photo and "--" while the photo cannot be downloaded,
    when she sends a line and "--" three minutes later, then two notes are
    filed once the download works, not one: a closed group stays closed
    while its filing fails, because it is one go of one person."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    archivist.chat.media_fails = True
    await archivist._on_file(room, photo("$p1", MARGE, T0))
    await archivist._on_text(room, said("$end1", MARGE, "--", T0 + MINUTE))

    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0 + 4 * MINUTE))
    await archivist._on_text(room, said("$end2", MARGE, "--", T0 + 5 * MINUTE))
    archivist.chat.media_fails = False
    await archivist._topics.run(T0 + 120 * MINUTE)

    notes = files_in(memory, QUILT_NOTES)
    assert sorted(ids_of(memory, p) for p in notes) == [["$l1"], ["$p1"]]


async def test_a_group_in_a_room_the_bot_left_waits_until_it_is_back(archivist, memory):
    """Given Marge's open line, when the bot is not in her topic room any
    more and the window passes, then the minute loop does not try to file
    it and keeps it; once the bot is back, the next run files it at once,
    with no back-off to wait out."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0))
    del archivist._client.rooms[QUILT]

    await archivist._topics.run(T0 + 60 * MINUTE)
    assert files_in(memory, QUILT_NOTES) == [] and archivist._topics.holds(QUILT, "$l1")

    join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._topics.run(T0 + 61 * MINUTE)

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1"]


async def test_a_broken_state_file_starts_empty(memory, tmp_path, bots):
    """Given the collector's state file is not JSON, when the archivist
    starts, then the collector holds nothing and takes new messages."""
    session = tmp_path / "session"
    session.mkdir()
    (session / "topic-groups.json").write_text("{not json", encoding="utf-8")
    bot, _ = build(memory, tmp_path)
    bots.append(bot)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)

    await bot._on_text(room, said("$l1", MARGE, BLUE, T0))
    await bot._on_text(room, said("$end", MARGE, "--", T0 + MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1"]


# ── 13: the route turned off with a group open ───────────────────────────


async def test_turning_the_route_off_files_an_open_group_once(memory, tmp_path, bots):
    """Given Marge's two open lines, when the room is set to `entries single`
    and the archivist restarts, then the next minute files them as one note, and
    the minute after files nothing."""
    on, _ = build(memory, tmp_path)
    bots.append(on)
    room = join(on, QUILT, "Topic: Quilt for Lisa", ALONE)
    await on._on_text(room, said("$l1", MARGE, BLUE, T0))
    await on._on_text(room, said("$l2", MARGE, BORDER, T0 + MINUTE))

    off, _ = build(memory, tmp_path, window=None, matrix=on._client)
    bots.append(off)
    off.room_configs[QUILT] = {"entries": "single"}
    await off._topics.run(T0 + 2 * MINUTE)
    [path] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, path) == ["$l1", "$l2"]

    memory.forgejo.began()
    await off._topics.run(T0 + 3 * MINUTE)
    assert memory.forgejo.new_commits() == []
    assert not off._topics.holds(QUILT, "$l1")


# ── 14: the resting state ────────────────────────────────────────────────


async def test_a_quiet_room_files_nothing(archivist, memory):
    """Given the route on, when nothing is sent and the minute loop runs,
    then nothing is filed."""
    join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._topics.run(T0)
    assert files_in(memory, QUILT_NOTES) == []
    assert files_in(memory, QUILT_BOOKMARKS) == []


async def test_a_voice_message_joins_the_group_as_its_transcript(archivist, memory):
    """Given the route on, when Marge sends a voice message and a line and
    "--", then they are one note, and the voice message's source is a
    transcript."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    spoken = said("$v1", MARGE, "buy batting for the quilt at the fabric shop", T0,
                  content={voice.TRANSCRIPT_KEY: {"id": "t1"}})

    await archivist._on_text(room, spoken)
    await archivist._on_text(room, said("$l1", MARGE, BORDER, T0 + MINUTE))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 2 * MINUTE))

    [path] = files_in(memory, QUILT_NOTES)
    first, second = sources_of(memory, path)
    assert (first["id"], first["kind"]) == ("$v1", "voice")
    assert second["id"] == "$l1"


# ── 15: a link in a group ────────────────────────────────────────────────

BINDING = "https://quilts.example/binding-corners"
CORNERS = "https://quilts.example/mitred-corners"


def to_read(text: str) -> list[str]:
    """The links a note lists under its "To read" heading, in order."""
    lines = text.split("\n")
    if "## To read" not in lines:
        return []
    listed = []
    for line in lines[lines.index("## To read") + 1:]:
        if line.startswith("## "):
            break
        listed.extend(word.strip("<>()[]") for word in line.split() if "://" in word)
    return listed


def bookmark_of(memory, url: str) -> list[str]:
    """The paths of the topic's bookmarks of `url`."""
    return [p for p in files_in(memory, QUILT_BOOKMARKS) if card(memory, p).get("source") == url
            or url in memory.text(p)]


async def test_a_link_in_a_group_is_a_bookmark_and_the_note_lists_it_to_read(
        archivist, memory):
    """Given Marge sends 2 photos, a line and a line with a link, then "--",
    then the link is the topic's bookmark, fetched once, with the words sent
    with it as its hint, and the note of all four messages lists it under
    "To read". The link gets no 👀 and no notice of its own: the group's one
    notice answers its first message."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_file(room, photo("$p1", MARGE, T0))
    await archivist._on_file(room, photo("$p2", MARGE, T0 + MINUTE))
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0 + 2 * MINUTE))
    await archivist._on_text(room, said("$link", MARGE, f"Binding corners video: {BINDING}",
                                        T0 + 3 * MINUTE))
    assert files_in(memory, QUILT_BOOKMARKS) == []

    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 4 * MINUTE))

    [bookmark] = files_in(memory, QUILT_BOOKMARKS)
    assert BINDING in memory.text(bookmark)
    assert archivist.web.fetched == [BINDING]
    assert "Binding corners video" in archivist.model.hints
    [note] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, note) == ["$p1", "$p2", "$l1", "$link"]
    assert to_read(memory.text(note)) == [BINDING]
    assert archivist.chat.notices == [(QUILT, "$p1")]
    assert "$link" not in archivist.chat.reactions


async def test_a_group_of_only_links_files_each_bookmark_with_its_notice_and_no_note(
        archivist, memory):
    """Given Marge sends a bare link and "and this one" with another link,
    under 4 words besides the links, then nothing is filed before the group
    closes, and at its close each link is a bookmark with the notice a link
    outside a group gets, and no note is filed."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, said("$a", MARGE, BINDING, T0))
    await archivist._on_text(room, said("$b", MARGE, f"and this one {CORNERS}", T0 + MINUTE))
    assert files_in(memory, QUILT_BOOKMARKS) == []
    await archivist._topics.run(T0 + 31 * MINUTE)

    assert len(files_in(memory, QUILT_BOOKMARKS)) == 2
    assert sorted(archivist.web.fetched) == sorted([BINDING, CORNERS])
    assert files_in(memory, QUILT_NOTES) == []
    assert archivist.chat.notices == [(QUILT, "$a"), (QUILT, "$b")]
    assert not archivist._topics.holds(QUILT, "$a")


async def test_a_group_filed_again_after_its_bookmark_keeps_one_bookmark_and_one_note(
        archivist, memory):
    """Given a group of a photo, a line and a link whose photo cannot be
    downloaded after the bookmark was filed, when the minute loop tries
    again after its back-off, then the bookmark is the same one card (its
    link is its identity) and the note is on file once."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    archivist.chat.media_fails = True
    await archivist._on_file(room, photo("$p1", MARGE, T0))
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0 + MINUTE))
    await archivist._on_text(room, said("$link", MARGE, BINDING, T0 + 2 * MINUTE))
    await archivist._on_text(room, said("$end", MARGE, "--", T0 + 3 * MINUTE))
    [bookmark] = files_in(memory, QUILT_BOOKMARKS)
    assert files_in(memory, QUILT_NOTES) == [] and archivist._topics.holds(QUILT, "$p1")

    archivist.chat.media_fails = False
    await archivist._topics.run(T0 + 120 * MINUTE)

    assert files_in(memory, QUILT_BOOKMARKS) == [bookmark]
    [note] = files_in(memory, QUILT_NOTES)
    assert ids_of(memory, note) == ["$p1", "$l1", "$link"]
    assert to_read(memory.text(note)) == [BINDING]
    assert archivist.chat.notices == [(QUILT, "$p1")]


async def test_the_same_link_in_two_groups_is_one_bookmark_and_two_notes(archivist, memory):
    """Given Marge sends the same link with a line in two groups, then the
    topic has one bookmark of it and two notes, each listing it: a note's
    identity is its first message, never the link."""
    room = join(archivist, QUILT, "Topic: Quilt for Lisa", ALONE)
    await archivist._on_text(room, said("$l1", MARGE, BLUE, T0))
    await archivist._on_text(room, said("$k1", MARGE, BINDING, T0 + MINUTE))
    await archivist._on_text(room, said("$e1", MARGE, "--", T0 + 2 * MINUTE))
    await archivist._on_text(room, said("$l2", MARGE, BORDER, T0 + 3 * MINUTE))
    await archivist._on_text(room, said("$k2", MARGE, BINDING, T0 + 4 * MINUTE))
    await archivist._on_text(room, said("$e2", MARGE, "--", T0 + 5 * MINUTE))

    assert len(files_in(memory, QUILT_BOOKMARKS)) == 1
    notes = files_in(memory, QUILT_NOTES)
    assert sorted(ids_of(memory, p) for p in notes) == [["$l1", "$k1"], ["$l2", "$k2"]]
    assert all(to_read(memory.text(p)) == [BINDING] for p in notes)


async def test_with_the_route_off_a_link_in_a_topic_room_is_a_bookmark_at_once(
        memory, tmp_path, bots):
    """Given `entries` unset, when Marge sends a link in her topic
    room, then it is the topic's bookmark at once, with its notice."""
    bot, chat = build(memory, tmp_path, window=None)
    bots.append(bot)
    room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)

    await bot._on_text(room, said("$link", MARGE, f"Binding corners video: {BINDING}", T0))

    assert len(files_in(memory, QUILT_BOOKMARKS)) == 1
    assert chat.notices == [(QUILT, "$link")]
    assert not bot._topics.holds(QUILT, "$link")


async def test_with_the_route_on_a_link_outside_a_topic_room_is_a_bookmark_at_once(
        archivist, memory):
    """Given the route on, when Marge sends a link in a room that is not a
    topic room, then it is a bookmark at once, with its notice, as before."""
    room = join(archivist, "!marge:simpson", "Marge", ALONE)

    await archivist._on_text(room, said("$link", MARGE, BINDING, T0))

    assert files_in(memory, r"/bookmarks/.*\.md$")
    assert archivist.chat.notices == [("!marge:simpson", "$link")]
    assert not archivist._topics.holds("!marge:simpson", "$link")
