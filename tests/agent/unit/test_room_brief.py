"""What the agent knows about a room before it answers: the brief in the prompt.

A message's context names who speaks, the room's topic and the topic's
lists with open items. All of it comes from the memory's cards API, for
the people in the room. These tests run the real cards API over a made-up
memory (`tests.memory.unit.instance`). They send a message through the
agent's Matrix bot and read the prompt that reaches the AI server.

SAFETY: the brief goes into a room's prompt. With someone else in the room,
it must hold nothing that one person alone may read.
"""

from __future__ import annotations

import http.server
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from stacklets.agent.bot.memory_clients.cards_api import CardsAPI
from stacklets.agent.bot.room_brief import topic_ids
from stacklets.agent.familiar import Message
from stacklets.docs.bot.topic_rooms import parse_topic_name
from tests.loopback import a_closed_port
from tests.memory.unit.instance import AGENT_TOKEN, running_memory

from .matrix_bot import DIRECT, FAMILY, HOMER

LISTS = "stack memory list show"


def _card(kind: str, title: str, *, body: str = "", **fields) -> str:
    head = "".join(f"{key}: {json.dumps(value)}\n" for key, value in fields.items())
    return f"---\ntype: {kind}\ntitle: {title}\n{head}---\n\n{body}"


def _list(title: str, *items: str, topics: tuple[str, ...] = (), **fields) -> str:
    return _card("list", title, topics=list(topics), body="".join(f"- {i}\n" for i in items), **fields)


# The Simpsons' memory. Homer has a list and a topic of his own.
MEMORY = {
    "family/people/homer.md": _card("person", "Homer Simpson", card_id="person-homer",
                                    aliases=["Homie", "Dad"]),
    "family/people/marge.md": _card("person", "Marge Simpson", card_id="person-marge"),
    "family/people/lisa.md": _card("person", "Lisa Simpson", card_id="person-lisa"),
    # Abe goes by "Dad" too, so the name means two people.
    "family/people/abe.md": _card("person", "Abe Simpson", card_id="person-abe", aliases=["Dad", "Grampa"]),
    "family/camping/topic.md": _card("topic", "Camping", card_id="topic-camping"),
    "family/gartenhaus/topic.md": _card("topic", "Gartenhaus", card_id="topic-gartenhaus"),
    "family/naehprojekte/topic.md": _card("topic", "Nähprojekte", card_id="topic-nahprojekte",
                                          former_topic_ids=["nahprojekte"]),
    "homer/surprise/topic.md": _card("topic", "Surprise", card_id="topic-surprise"),
    "family/lists/packing.md": _list("Packing", "[ ] Tent", "[x] Stove", topics=("camping",)),
    "family/lists/done.md": _list("All done", "[x] Gas", topics=("camping",)),
    "family/lists/shopping.md": _list("Weekly shopping", "[ ] Milk", topics=("einkauf",)),
    "homer/lists/bowling.md": _list("Bowling presents", "[ ] Ball for Marge",
                                    topics=("camping", "surprise")),
    # Two lists of one name, which `stack memory list show snacks` refuses.
    "family/lists/snacks.md": _list("Snacks", "[ ] Marshmallows", topics=("camping",)),
    "homer/lists/snacks.md": _list("Secret snacks", "[ ] Donuts", topics=("camping",)),
}


class Front:
    """The cards API's address as the bot knows it: passes each read on and keeps it.

    `reads` holds `(path, audience)` of each request. `fails` answers every
    request with 500 instead, or cuts its JSON short.
    """

    def __init__(self, upstream: str):
        self.reads: list[tuple[str, str | None]] = []
        self.fails = ""
        front = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlsplit(self.path)
                front.reads.append((url.path, self.headers.get("Famstack-Audience")))
                sent = {name: self.headers[name] for name in ("Authorization", "Famstack-Audience") if name in self.headers}
                status, body = front._answer(upstream + self.path, sent)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def _answer(self, url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        if self.fails == "error":
            return 500, b"{}"
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=10) as answer:
                body = answer.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        return 200, body[:5] if self.fails == "cut" else body

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture(scope="module")
def simpsons(tmp_path_factory):
    """The running memory, once for the module: no test here writes to it."""
    with running_memory(tmp_path_factory.mktemp("memory"), MEMORY) as memory:
        yield memory.curator


@pytest.fixture
def cards(simpsons, monkeypatch):
    """Takes the place of the harness's stand-in: the bot reads the real cards API, with the agent's token."""
    monkeypatch.setenv("MEMORY_AGENT_TOKEN", AGENT_TOKEN)
    front = Front(simpsons)
    yield front
    front.close()


@pytest.fixture
def room(bot, model_server):
    """`await room("Topic: Camping", DIRECT)`: Homer writes there. Returns the prompt's new message."""
    async def writes(name: str, where: str = FAMILY, sender: str = HOMER) -> str:
        bot.bot.client.rooms[where].name = name
        model_server.answers("Hello.")
        await bot.types("Stacky, what is up?", room=where, sender=sender)
        return model_server.requests[-1]["messages"][-1]["content"]
    return writes


# ── Who speaks, the topic, its lists ─────────────────────────────────────

async def test_the_brief_names_the_speaker_the_topic_and_its_open_list(room):
    """Given a topic with two lists, the brief names the one with an open item."""
    prompt = await room("Topic: Camping")

    assert "You are speaking with Homer Simpson (@homer)." in prompt
    assert "stack memory topic camping" in prompt
    line = next(text for text in prompt.splitlines() if LISTS in text)
    assert "packing" in line and "done" not in line


async def test_a_name_that_two_people_share_is_not_tied_to_the_speaker(room):
    """Given Homer and Abe both go by "Dad". Then the speaker line names no other
    name, because a line that ties "Dad" to Homer would let the model pick him for
    a send to "Dad", and `send` asks which person is meant only when it gets the name."""
    prompt = await room("Topic: Camping")

    speaker = next(text for text in prompt.splitlines() if "You are speaking with" in text)
    assert "Dad" not in speaker


async def test_a_renamed_topic_is_known_in_its_old_room(room):
    """Given a topic renamed after its room was named, the agent knows it by its id now."""
    assert "stack memory topic naehprojekte" in await room("Thema: Nähprojekte")


async def test_a_room_kept_only_for_lists_is_known_by_them(room):
    """Given a topic without a card, its lists are named. No overview is offered."""
    prompt = await room("Thema: Einkauf")

    assert "'einkauf'" in prompt and "shopping" in prompt
    assert "stack memory topic" not in prompt


@pytest.mark.parametrize("name", ["Topic: Garten", "Kitchen", ""])
async def test_a_room_without_a_topic_gets_none(room, name):
    """`garten` is only the start of `gartenhaus`, which is another topic."""
    prompt = await room(name)

    assert "Homer Simpson" in prompt
    assert "This room's topic" not in prompt


async def test_a_sender_without_a_person_card_goes_by_their_own_name(bot, room):
    """Given `li` has no card, they are not Lisa, whose name starts the same."""
    bot.bot.client.rooms[FAMILY].add_member("@li:home.test", "li", None)

    prompt = await room("Kitchen", sender="@li:home.test")

    assert "@li" in prompt and "Lisa" not in prompt


# ── What one person alone may read ───────────────────────────────────────

@pytest.mark.parametrize("name", ["Topic: Camping", "Topic: Surprise"])
async def test_a_room_with_marge_holds_nothing_only_homer_may_read(room, model_server, name):
    """Given Homer and Marge in a room, no request names a list or a topic of
    Homer's own folder."""
    await room(name)

    sent = json.dumps(model_server.requests, ensure_ascii=False)
    assert "owling" not in sent
    assert "topic is 'surprise'" not in sent


async def test_homers_own_chat_may_name_his_own(room):
    prompt = await room("Topic: Camping", DIRECT)
    assert "bowling" in prompt and "packing" in prompt

    assert "stack memory topic surprise" in await room("Topic: Surprise", DIRECT)


async def test_a_list_name_that_two_folders_share_is_not_named(room):
    """Given a list `snacks` of the family and one of Homer's, no command opens
    either by that name for Homer. A room with Marge reads only the family's."""
    assert "snacks" not in await room("Topic: Camping", DIRECT)

    assert "snacks" in await room("Topic: Camping")


async def test_the_list_titles_of_one_room_never_reach_another(bot, cards, model_server):
    """Given a turn in Homer's chat that still runs, a turn begins in the family
    room. Each has the titles its own room may read."""
    def message(room, *people):
        return Message(room=room, sender=HOMER, text="hi", audience=people, room_name="Kitchen")

    turns, talks = bot.bot.agent.turns, bot.bot.agent.conversations
    ready = SimpleNamespace(uncached=lambda talk: 0, version=None, prompt=None)
    begun = []
    for m in (message(DIRECT, "homer"), message(FAMILY, "homer", "marge")):
        async with talks.hold(m) as talk:
            begun.append(await turns.begin(m, talk, ready))

    assert begun[0].list_titles["bowling"] == "Bowling presents"
    assert begun[1].list_titles["packing"] == "Packing" and "bowling" not in begun[1].list_titles


async def test_every_read_for_a_message_names_exactly_the_rooms_people(bot, room, cards):
    """SAFETY: a read without an audience is the admin's, who reads everything.
    A message costs the lists, the room's topic and the speaker's card."""
    cards.reads.clear()
    await room("Topic: Camping")

    assert [audience for _, audience in cards.reads] == ["homer,marge"] * len(cards.reads)
    assert sorted(path for path, _ in cards.reads) == ["/card/person/homer", "/card/topic/camping",
                                                       "/find"]


async def test_the_shared_prompt_reads_for_the_shared_folder_the_same_way_each_time(bot, cards):
    """The engine caches the shared prompt byte for byte, and no read of it is the admin's."""
    context = bot.bot.agent.turns.context
    cards.reads.clear()
    first = await context.shared_context()
    asked = list(cards.reads)
    second = await context.shared_context()

    assert first == second and cards.reads == asked * 2
    assert {audience for _, audience in asked} == {"family"}
    assert [line for line in first if "person-" in line] == [
        "- person-abe: Abe Simpson, also Grampa", "- person-homer: Homer Simpson, also Homie",
        "- person-lisa: Lisa Simpson", "- person-marge: Marge Simpson"]


async def test_a_room_whose_people_are_not_known_reads_nothing(bot, cards, model_server):
    """Given an invitation whose members have not arrived yet, the greeting reads
    nothing. A read for nobody would be the admin's view."""
    await bot.bot.agent.start()
    cards.reads.clear()
    model_server.answers("Hello!")

    await bot.bot.agent.greet("!new:home.test", room_name="Topic: Surprise", audience=())

    assert cards.reads == []
    assert "surprise" not in json.dumps(model_server.requests[-1]["messages"][-1])


async def test_the_greeting_names_the_topic_the_rooms_people_may_read(bot, cards, model_server):
    async def greeted(where: str, name: str) -> str:
        model_server.answers("Hello!")
        bot.bot.client.rooms[where].name = name
        await bot.bot.on_room_joined(where)
        return model_server.requests[-1]["messages"][-1]["content"]

    assert "'surprise'" not in await greeted(FAMILY, "Topic: Surprise")
    assert "'surprise'" in await greeted(DIRECT, "Topic: Surprise")


# ── A memory that does not answer ────────────────────────────────────────

@pytest.mark.parametrize("fault", ["error", "cut"])
async def test_a_memory_that_fails_leaves_the_message_answered(room, cards, homeserver, fault):
    cards.fails = fault

    prompt = await room("Topic: Camping")

    assert "You are speaking with" not in prompt
    assert homeserver.sent[-1]["body"] == "Hello."


async def test_a_stopped_memory_leaves_the_message_answered(bot, room, homeserver):
    bot.bot.agent.turns.context.cards = CardsAPI(f"http://127.0.0.1:{a_closed_port()}", token=AGENT_TOKEN)

    await room("Topic: Camping")

    assert homeserver.sent[-1]["body"] == "Hello."


# ── At rest ──────────────────────────────────────────────────────────────

async def test_an_agent_nobody_writes_to_reads_no_brief(bot, room, cards):
    """Given a room with a past, the minute's tidying reads nothing for its people."""
    await room("Topic: Camping")
    cards.reads.clear()

    for _ in range(3):
        await bot.bot.agent.tidy()

    assert [read for read in cards.reads if read[1] is not None] == []


# ── Which topic a room is ────────────────────────────────────────────────

@pytest.mark.parametrize("name", [
    "Thema: Einkauf", "Thema: Einkäufe & Besorgungen", "Topic: Itchy & Scratchy Land",
    "thema:Café Müller", "Topic: " + "Ein sehr langer Name für ein Thema " * 3])
def test_the_agent_and_the_archivist_derive_the_same_topic(name):
    """The agent restates the archivist's rule, because it cannot import it. This holds them together."""
    assert topic_ids(name)[0] == parse_topic_name(name).slug


def test_a_room_alias_and_a_bots_room_name_stand_for_their_topic():
    assert topic_ids("#topic-camping") == ["camping"]
    assert topic_ids("Camping Room") == ["camping"]
    assert topic_ids("") == topic_ids("⇄") == []
