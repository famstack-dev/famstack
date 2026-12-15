"""The archivist in a topic room, for tests: the bot over memory's test instance, and its stand-ins.

    from tests.unit.stacklets.topic_room_archivist import (  # noqa: F401  (fixtures)
        ALONE, MARGE, QUILT, T0, bots, build, join, memory, said,
    )

    async def test_a_line_waits_for_its_group(memory, tmp_path, bots):
        bot, chat = build(memory, tmp_path)          # the route on: groups of 30 minutes
        bots.append(bot)
        room = join(bot, QUILT, "Topic: Quilt for Lisa", ALONE)
        await bot._on_text(room, said("$l1", MARGE, "Lisa wants blue squares", T0))

What is it?
    The tests of a topic room hand the archivist's handlers (`_on_text`,
    `_on_file`, `_on_reaction`) what the bot runner would: a Matrix event
    and a room. They read what Forgejo then holds. This module builds that
    archivist once for all of them: `ArchivistBot` with an
    `ArchivistServices` made here, as the other archivist tests build it.
    Its capture pipeline and mirror are real, over the curator of memory's
    test instance (`running_memory`).

What stands in?
    | Stand-in | For                 | What a test reads from it                      |
    |----------|---------------------|------------------------------------------------|
    | `Model`  | the classifier      | to-dos asked for, link hints, texts it read    |
    | `Pages`  | the web             | the links fetched, each its own page           |
    | `Matrix` | the Matrix client   | the rooms, the binding events, reaction events |
    | `Chat`   | the bot's chat port | the replies, the reactions, the downloads      |

    The rooms' config is the server's room account data. `build` answers
    it from `bot.room_configs`: with a window every room is `entries
    grouped` unless a test sets another config, without one no room is.

Why one module?
    The tests of single messages and the tests of groups drive the same
    bot in the same rooms. Two builders of one bot drift apart. A test
    then proves its builder, not the archivist.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from stack.cards.sources import sources_of as read_sources
from stack.frontmatter import parse
from stack.memory import MemoryAPI
from stack.web.content import SourceContent
from stacklets.docs.bot.archivist import ArchivistBot
from stacklets.docs.bot.archivist_services import ArchivistServices
from stacklets.docs.bot.capture_pipeline import CapturePipeline
from stacklets.docs.bot.extractors import TextExtractor
from stacklets.docs.bot.git_mirror import GitMirror
from stacklets.docs.bot.vault_context import VaultContext
from tests.memory.unit.instance import git, running_memory
from tests.model import whole_changes

# ── The Simpsons and their rooms ─────────────────────────────────────────

BOT = "@archivist-bot:simpson"
HOMER, MARGE = "@homer:simpson", "@marge:simpson"
ALONE = [BOT, MARGE]
TOGETHER = [BOT, HOMER, MARGE]
QUILT, CAMPER = "!quilt:simpson", "!camper:simpson"
QUILT_NOTES = r"^marge/quilt-for-lisa/notes/.*\.md$"

PEOPLE = {f"family/people/{pid}.md": f"---\ntype: person\ncard_id: person-{pid}\ntitle: {name}\n---\n"
          for pid, name in (("homer", "Homer Simpson"), ("marge", "Marge Simpson"),
                            ("lisa", "Lisa Simpson"))}

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32

T0 = 1_700_000_000_000
MINUTE = 60_000

BLUE = "Lisa wants the blue squares in the middle"
BORDER = "and a yellow border around all of it"


# ── Events, as the drain hands them over ─────────────────────────────────


def said(event_id: str, sender: str, body: str, ts: int, *, content: dict | None = None):
    """A text message at `ts`. `content` adds to or replaces its content's keys."""
    return SimpleNamespace(event_id=event_id, sender=sender, body=body, server_timestamp=ts,
                           source={"content": {"msgtype": "m.text", "body": body,
                                               **(content or {})}})


def photo(event_id: str, sender: str, ts: int, *, caption: str = ""):
    """A PNG upload at `ts`, named after its event id, with an optional caption."""
    content = {"msgtype": "m.image", "url": f"mxc://simpson/{event_id.lstrip('$')}",
               "info": {"mimetype": "image/png"}, "filename": f"{event_id.lstrip('$')}.png",
               "body": caption or f"{event_id.lstrip('$')}.png"}
    return SimpleNamespace(event_id=event_id, sender=sender, body=content["body"],
                           server_timestamp=ts, source={"content": content})


# ── Stand-ins: the model, the web, the Matrix client, the chat port ──────


class Model:
    """The classifier's script: a title from the words, a to-do when asked for.

    `asked_for_items` holds, for each answer, whether the pipeline asked
    for to-dos. `hints` holds the words sent with each link. `tidied` holds
    the text of each capture it was asked to write a clean version of, and
    `read` the text of each one it was asked to sum up. With `facts` on, a
    summing up answers each sentence that holds a number as a fact, as a
    model lists the dates and prices of a flyer. With `cleans` on, a clean
    version is the words after "Noted: ", a tidying the card shows. `summary` is the summary it writes.
    `shown` holds, for each answer, whether the model was shown images. With
    `silent` on, a summing up gets no answer, as from a model that failed.
    `conversations` holds the first step's messages of each correction,
    whose rewrite answers the card's text with each correction below it."""

    def __init__(self):
        self.asked_for_items: list[bool] = []
        self.hints: list[str | None] = []
        self.tidied: list[str] = []
        self.read: list[str] = []
        self.facts = False
        self.cleans = False
        self.summary = "s"
        self.conversations: list[list[dict]] = []
        self.shown: list[bool] = []
        self.silent = False

    async def classify_capture(self, *, text, extract_action_items=False, user_hint=None,
                               clean_words=False, images=None, **_):
        self.hints.append(user_hint)
        self.shown.append(bool(images))
        (self.tidied if clean_words else self.read).append(text)
        self.asked_for_items.append(extract_action_items)
        if self.silent and not clean_words:
            return {}
        # The classifier names the prompt that made each answer.
        answer = {"title": text.strip().split("\n")[0][:40] or "Capture", "summary": self.summary,
                  "tags": [], "persons": [], "prompt_template": "capture"}
        if self.cleans and clean_words:
            answer["clean"] = f"Noted: {text}"
        if self.facts and not clean_words:
            answer["facts"] = [s.strip() for s in re.split(r"(?<=\.)\s+|\n+", text)
                               if re.search(r"\d", s)]
        if extract_action_items:
            answer["action_items"] = ["Buy storm straps for the awning"]
        return answer

    async def correction_changes(self, messages):
        self.conversations.append(messages)
        return whole_changes({"content_fact_wrong": True})

    async def corrected_text(self, messages):
        """The card's text with each correction below it."""
        content = messages[1]["content"]
        text = content.split("---\n", 1)[1].split("\n---", 1)[0]
        replies = content.split("Reply:\n", 1)[1].split("\n\nFact changes", 1)[0]
        said = [line.split(": ", 1)[-1] for line in replies.splitlines()]
        return {"text": "\n\n".join([text, *said]).strip()}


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


class Matrix:
    """The Matrix client: the rooms it knows, the binding events posted to them,
    and the events a reaction can point at."""

    def __init__(self):
        self.rooms: dict[str, SimpleNamespace] = {}
        self.bound: dict[str, dict] = {}
        self.events: dict[str, SimpleNamespace] = {}

    async def room_messages(self, room_id, **_):
        content = self.bound.get(room_id)
        return SimpleNamespace(chunk=[SimpleNamespace(sender=BOT, source={"type": "dev.famstack.capture", "content": content})]
                               if content else [])

    async def room_send(self, room_id, message_type, content, **_):
        self.bound[room_id] = content

    async def room_get_event(self, room_id, event_id):
        return SimpleNamespace(event=self.events[event_id])

    async def room_get_state_event(self, *_a, **_k):
        return SimpleNamespace()


class Chat:
    """The bot's chat port: what it sent, and the media it can download.

    `notices` are the replies the bot posted, `reactions` the events it
    reacted to. `downloads` counts media downloads, and `media_fails`
    makes them fail. `send_fails` makes the next send raise once, as a bot that
    stops right after its write."""

    def __init__(self):
        self.notices: list[tuple[str, str | None]] = []
        self.texts: list[str] = []
        self.reactions: list[str] = []
        self.downloads = 0
        self.media_fails = False
        self.send_fails = False

    async def send(self, room_id, text, reply_to=None, **_):
        if self.send_fails:
            self.send_fails = False
            raise RuntimeError("the bot stopped")
        self.notices.append((room_id, reply_to))
        self.texts.append(text)

    async def react(self, _room_id, event_id, *_):
        self.reactions.append(event_id)

    async def media(self, _url):
        self.downloads += 1
        return None if self.media_fails else PNG


async def _nothing(*_a, **_k):
    return None


# ── The archivist, with the route on or off ──────────────────────────────


@pytest.fixture
def memory(tmp_path, monkeypatch):
    with running_memory(tmp_path / "data", dict(PEOPLE), seeded_by="memory-bot",
                        seeded_as="seed: the Simpsons") as memory:
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(memory.vault))
        monkeypatch.setenv("MEDIA_ARCHIVE_DIR", str(tmp_path / "media"))
        monkeypatch.setenv("LANGUAGE", "en")
        yield memory


def build(memory, tmp_path, *, session: str = "session", window: int | None = 30,
          matrix: Matrix | None = None) -> tuple[ArchivistBot, Chat]:
    """An archivist over the memory, and its chat port. `window` None leaves the route off.

    A second one over the same `session` is the bot after a restart: it
    reads what the first kept. A second one over the same `matrix` finds
    the binding events the first posted, with no binding cached in the
    process."""
    vault = VaultContext(language="en", shared_bucket="family")
    mirror = GitMirror(data_dir=tmp_path / f"{session}-mirror", vault=vault,
                       memory=MemoryAPI.from_container(memory.environ))
    model, web = Model(), Pages()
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
    """The archivists a test built. Their HTTP sessions are closed after it."""
    built: list[ArchivistBot] = []
    yield built
    for bot in built:
        if bot._http is not None:
            await bot._http.close()


@pytest.fixture
def archivist(memory, tmp_path, bots):
    """The archivist with the route on. `archivist.chat` is its chat port."""
    bot, chat = build(memory, tmp_path)
    bots.append(bot)
    bot.chat = chat
    return bot


def join(bot, room_id: str, name: str, members: list[str]) -> SimpleNamespace:
    """The bot in a room named `name` with `members`, as its client knows it."""
    room = SimpleNamespace(room_id=room_id, name=name, display_name=name, canonical_alias=None,
                           users={uid: object() for uid in members})
    bot._client.rooms[room_id] = room
    return room


# ── What Forgejo holds ───────────────────────────────────────────────────


def files_in(memory, pattern: str) -> list[str]:
    """The paths on Forgejo's `main` that match the regex `pattern`."""
    listed = git(memory.forgejo.repo, "ls-tree", "-r", "--name-only", "main").splitlines()
    return [p for p in listed if re.search(pattern, p)]


def card(memory, path: str) -> dict:
    """The frontmatter and body of the card at `path`."""
    return parse(memory.text(path))


def sources_of(memory, path: str) -> list[dict]:
    """The note's sources as a surface shows them: each with its quote."""
    sidecar = json.loads(memory.text(path.removesuffix(".md") + ".json"))
    return [s.shown() for s in read_sources(memory.text(path), sidecar)]


def ids_of(memory, path: str) -> list[str]:
    """The event ids of the note's sources, in order."""
    return [s["id"] for s in sources_of(memory, path)]
