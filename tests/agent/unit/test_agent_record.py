"""What the agent's record holds about each turn, seen from Matrix.

The record of a room's conversation is the raw material for learning from
use. These cases give the bot Matrix events off the timeline, as the
homeserver does. Then they read the record. Two stand-ins replace what the
unit lane cannot run. Both are real HTTP:

- a homeserver that accepts what the bot sends and gives each message an
  event id;
- a model server that answers from a script.

What the record promises:

- each turn names the event that started it and every event the agent
  sent in it.
- each turn names the version that answered it, because turns are grouped
  by version.
- feedback goes on record next to the turn it judges. Feedback is a
  reaction, an edit, a deletion or a reply.
- of these, only a reply is answered.
- a turn costs no request beyond the ones it makes to answer.
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest
from nio import AsyncClient, Event, MatrixRoom
from werkzeug.wrappers import Response

from .command_list import start_agent
from tests.loopback import a_closed_port

from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, MODEL, STACKY, load_bot  # noqa: E402,F401

from stacklets.agent.familiar.sessions import Prompt  # noqa: E402
from .test_agent_own_runtime import _sse  # noqa: E402

AGENT = "@stacky-bot:home.test"
HOMER = "@homer:home.test"
ROOM = "!homer-dm:home.test"


def _agent_module():
    return load_bot()


# ── Outsiders: the homeserver and the model server ────────────────────────

class Homeserver:
    """Accepts what the bot sends. Each message it sends gets the next `$sent-N`."""

    def __init__(self, httpserver):
        self.sent: list[dict] = []
        self._ids = itertools.count(1)
        httpserver.expect_request(re.compile(r".*/rooms/[^/]+/send/[^/]+/[^/]+$"),
                                  method="PUT").respond_with_handler(self._send)
        httpserver.expect_request(re.compile(r".*/rooms/[^/]+/typing/.*"),
                                  method="PUT").respond_with_json({})
        httpserver.expect_request(re.compile(r".*/rooms/[^/]+/event/[^/]+$"),
                                  method="GET").respond_with_handler(self._event)
        self.url = httpserver.url_for("").rstrip("/")

    def _send(self, request):
        event_type = request.path.split("/send/")[1].split("/")[0]
        event_id = f"$sent-{next(self._ids)}"
        self.sent.append({"type": event_type, "event_id": event_id,
                          "content": json.loads(request.data)})
        return Response(json.dumps({"event_id": event_id}), content_type="application/json")

    def _event(self, request):
        from urllib.parse import unquote
        wanted = unquote(request.path.rsplit("/", 1)[1])
        [sent] = [e for e in self.sent if e["event_id"] == wanted]
        return Response(json.dumps({"type": sent["type"], "event_id": wanted, "sender": AGENT,
                                    "origin_server_ts": 1, "room_id": ROOM,
                                    "content": sent["content"]}),
                        content_type="application/json")


class ModelServer:
    """An OpenAI-compatible endpoint that answers each request with the next line."""

    def __init__(self, httpserver):
        self.answers: list[str] = []
        self.calls = 0
        httpserver.expect_request("/v1/chat/completions", method="POST") \
            .respond_with_handler(self._handle)
        self.url = httpserver.url_for("/v1")

    def _handle(self, request):
        self.calls += 1
        text = self.answers.pop(0)
        body = request.get_json()
        if body.get("stream"):  # every call streams, because the first token is timed
            return Response(_sse(MODEL, {"role": "assistant", "content": text}, "stop",
                                 {"prompt_tokens": 100, "completion_tokens": 5,
                                  "total_tokens": 105}),
                            content_type="text/event-stream")
        return Response(json.dumps({
            "id": "x", "object": "chat.completion", "created": 0, "model": MODEL,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105}}),
            content_type="application/json")


# ── The bot, connected to both ────────────────────────────────────────────

class Bot:
    """The agent's bot in Homer's direct chat. It gets events as the drain gives them."""

    def __init__(self, module, homeserver: Homeserver, tmp_path: Path):
        self.bot = module.AgentBot(homeserver=homeserver.url, user_id=AGENT, password="test",
                                   session_dir=str(start_agent(tmp_path)))
        client = AsyncClient(homeserver.url, AGENT)
        client.access_token, client.user_id = "token", AGENT
        room = MatrixRoom(ROOM, AGENT)
        for member in (AGENT, HOMER):
            room.add_member(member, member.split(":")[0].lstrip("@"), None)
        client.rooms[ROOM] = room
        self.bot._client = client
        self.bot.register_callbacks(client)
        self.conversations = self.bot.agent.conversations.folder
        self._ts = itertools.count(1_760_000_000_000, 1000)

    async def receive(self, event_type: str, content: dict, *, sender: str = HOMER,
                      event_id: str | None = None, **fields) -> str:
        """An event off the timeline, by `sender`. Returns its event id."""
        ts = next(self._ts)
        event_id = event_id or f"$in-{ts}"
        event = Event.parse_event({"type": event_type, "sender": sender, "event_id": event_id,
                                   "origin_server_ts": ts, "room_id": ROOM, "content": content,
                                   **fields})
        await self.bot._dispatch(ROOM, event)
        return event_id

    async def says(self, text: str, **content) -> str:
        return await self.receive("m.room.message", {"msgtype": "m.text", "body": text, **content})

    def entries(self, kind: str) -> list[dict]:
        """The record's custom entries of `kind`, from every conversation file."""
        return [entry["data"] for path in sorted(self.conversations.glob("*.jsonl"))
                for entry in map(json.loads, path.read_text().splitlines())
                if entry.get("customType") == kind]

    async def close(self):
        await self.bot._client.close()


@pytest.fixture
def module():
    return _agent_module()


@pytest.fixture
def homeserver(httpserver):
    return Homeserver(httpserver)


@pytest.fixture
def model_server(httpserver):
    return ModelServer(httpserver)


@pytest.fixture
async def bot(module, homeserver, model_server, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_URL", model_server.url)
    monkeypatch.setenv("MEMORY_API_URL", f"http://127.0.0.1:{a_closed_port()}")
    monkeypatch.setenv("STACK_COMMIT", "9a5bdc9")
    bot = Bot(module, homeserver, tmp_path)
    yield bot
    await bot.close()


# ── A turn's events ───────────────────────────────────────────────────────

class TestATurnNamesTheEventsOnBothSides:
    """Feedback arrives as Matrix events about other events. Thus the agent
    learns from a turn only when the record matches the timeline."""

    async def test_the_message_that_started_it_and_the_answer_sent(self, bot, model_server,
                                                                   homeserver):
        model_server.answers.append("Brunch is tomorrow.")

        asked = await bot.says("What is on tomorrow?")

        [turn] = bot.entries("famstack.turn")
        assert turn["event"] == asked
        assert turn["sent"] == ["$sent-1"]
        assert homeserver.sent[0]["content"]["body"] == "Brunch is tomorrow."

    async def test_its_prefill_goes_on_the_bounded_prefill_record(self, bot, model_server):
        model_server.answers.append("Brunch is tomorrow.")

        await bot.says("What is on tomorrow?")

        [entry] = json.loads((bot.bot.records / "prefill.json").read_text())
        assert entry["room"] == ROOM and entry["prompt"] == 100
        assert entry["estimated_uncached"] > 0

    async def test_each_turn_names_only_its_own_events(self, bot, model_server):
        model_server.answers += ["Eins.", "Zwei."]

        first = await bot.says("First question")
        second = await bot.says("Second question")

        turns = bot.entries("famstack.turn")
        assert [(t["event"], t["sent"]) for t in turns] == [(first, ["$sent-1"]),
                                                            (second, ["$sent-2"])]


class TestATurnThatFails:
    async def test_the_room_hears_that_it_went_wrong(self, bot, homeserver, model_server):
        """The framework says a handler error in the room. The agent's own turn
        method was once named like the framework's `_answer`, and then the
        error notice failed too."""
        # The model server has no answer: the call and its retry fail, the turn too.
        await bot.says("What is on tomorrow?")

        assert [sent["content"].get("msgtype") for sent in homeserver.sent] == [None, "m.notice"]  # ❌, then the notice


# ── A turn's version ──────────────────────────────────────────────────────

class TestATurnNamesTheVersionThatAnsweredIt:
    """Comparing versions is the point of the record: which model, which
    prompt and tools, which calibration, which code."""

    async def test_model_prompt_calibration_and_commit(self, bot, model_server):
        model_server.answers.append("Hello.")

        await bot.says("Hello")

        [turn] = bot.entries("famstack.turn")
        assert turn["version"] == {"model": MODEL, "prompt": bot.bot.agent.cache.prompt.fingerprint,
                                   "calibration": None, "commit": "9a5bdc9"}

    async def test_the_prompt_is_named_as_the_record_saw_it(self, bot, model_server):
        """The fingerprint matches the prompt entry the model saw. Thus a
        turn can be traced to the exact rules and tools."""
        model_server.answers.append("Hello.")

        await bot.says("Hello")

        [path] = bot.conversations.glob("*.jsonl")
        [seen] = [e["message"] for e in map(json.loads, path.read_text().splitlines())
                  if e.get("type") == "message" and e["message"]["role"] == "system"]
        [turn] = bot.entries("famstack.turn")
        assert turn["version"]["prompt"] == Prompt(tools=tuple(seen["toolsAdded"]),
                                                   system=seen["sections"]["system"]).fingerprint

    async def test_turns_group_by_version(self, bot, model_server):
        """A change of prompt, as calibration makes it, starts a new version."""
        model_server.answers += ["Eins.", "Zwei."]

        await bot.says("First question")
        bot.bot.agent.cache.prompt = Prompt(tools=bot.bot.agent.cache.prompt.tools,
                                system=bot.bot.agent.cache.prompt.system + "\nFilled.")
        bot.bot.agent.cache.calibration_key = "c0ffee"
        await bot.says("Second question")

        versions = {json.dumps(t["version"], sort_keys=True) for t in bot.entries("famstack.turn")}
        assert len(versions) == 2

    async def test_a_commit_the_stack_could_not_name_is_unknown(self, module, homeserver,
                                                                model_server, tmp_path,
                                                                monkeypatch):
        monkeypatch.setenv("OPENAI_URL", model_server.url)
        monkeypatch.setenv("MEMORY_API_URL", f"http://127.0.0.1:{a_closed_port()}")
        monkeypatch.setenv("STACK_COMMIT", "unknown")
        bot = Bot(module, homeserver, tmp_path)
        model_server.answers.append("Hello.")
        try:
            await bot.says("Hello")
        finally:
            await bot.close()

        [turn] = bot.entries("famstack.turn")
        assert turn["version"]["commit"] is None



# ── How people reacted ────────────────────────────────────────────────────

class TestHowPeopleReactedGoesOnRecordWithTheTurn:
    """What people do after an answer is the signal the record exists for.
    Each entry names its kind, who and when. It also names the event it
    judges and the turn of that event."""

    async def _answered(self, bot, model_server) -> tuple[str, dict]:
        model_server.answers.append("Brunch is tomorrow.")
        asked = await bot.says("What is on tomorrow?")
        [turn] = _custom(bot, "famstack.turn")
        return asked, turn

    async def test_a_reaction_on_the_answer(self, bot, model_server, homeserver):
        _, turn = await self._answered(bot, model_server)

        reaction = await bot.receive("m.reaction", {"m.relates_to": {
            "rel_type": "m.annotation", "event_id": "$sent-1", "key": "👍"}})

        [said] = bot.entries("famstack.feedback")
        assert said == {"kind": "reaction", "key": "👍", "by": "homer", "ts": said["ts"],
                        "event": reaction, "judges": "$sent-1", "turn": turn["id"]}
        assert said["ts"] == 1_760_000_001.0  # the homeserver's time, in seconds
        assert len(homeserver.sent) == 1 and model_server.calls == 1  # not answered

    async def test_an_edit_of_the_message_the_agent_answered(self, bot, model_server,
                                                            homeserver):
        """Matrix shows only the sender's own edits. Thus the edit a turn
        gets is a person rewriting the question."""
        asked, turn = await self._answered(bot, model_server)

        edit = await bot.says("* What is on the day after tomorrow?", **{
            "m.new_content": {"msgtype": "m.text", "body": "What is on the day after tomorrow?"},
            "m.relates_to": {"rel_type": "m.replace", "event_id": asked}})

        [said] = bot.entries("famstack.feedback")
        assert (said["kind"], said["judges"], said["event"], said["turn"]) == \
            ("edit", asked, edit, turn["id"])
        assert said["text"] == "What is on the day after tomorrow?"
        assert len(homeserver.sent) == 1 and model_server.calls == 1  # not answered

    async def test_a_deletion_of_the_answer(self, bot, model_server, homeserver):
        _, turn = await self._answered(bot, model_server)

        deletion = await bot.receive("m.room.redaction", {"reason": "falsch"},
                                     redacts="$sent-1")

        [said] = bot.entries("famstack.feedback")
        assert (said["kind"], said["by"], said["judges"], said["event"], said["turn"]) == \
            ("deletion", "homer", "$sent-1", deletion, turn["id"])
        assert len(homeserver.sent) == 1 and model_server.calls == 1  # not answered

    async def test_a_reply_to_the_answer_is_recorded_and_answered(self, bot, model_server,
                                                                 homeserver):
        _, turn = await self._answered(bot, model_server)
        model_server.answers.append("At eleven.")

        reply = await bot.says("> <@stacky-bot:home.test> Brunch is tomorrow.\n\nNo, that is Sunday.",
                               **{"m.relates_to": {"m.in_reply_to": {"event_id": "$sent-1"}}})

        [said] = bot.entries("famstack.feedback")
        assert (said["kind"], said["judges"], said["event"], said["turn"]) == \
            ("reply", "$sent-1", reply, turn["id"])
        assert said["text"] == "No, that is Sunday."
        assert homeserver.sent[-1]["content"]["body"] == "At eleven."
        assert [t["event"] for t in bot.entries("famstack.turn")][-1] == reply

    async def test_a_reply_in_the_thread_on_the_answer(self, bot, model_server):
        """The reply opens the thread's own conversation. The feedback
        stays with the turn it judges, in the room's conversation."""
        _, turn = await self._answered(bot, model_server)
        model_server.answers.append("At eleven.")

        reply = await bot.says("Und wann genau?", **{"m.relates_to": {
            "rel_type": "m.thread", "event_id": "$sent-1", "is_falling_back": True,
            "m.in_reply_to": {"event_id": "$sent-1"}}})

        [said] = bot.entries("famstack.feedback")
        assert (said["kind"], said["judges"], said["event"], said["turn"]) == \
            ("reply", "$sent-1", reply, turn["id"])
        [entry] = _custom(bot, "famstack.feedback")
        assert entry["conversation"] == ROOM

    async def test_a_reply_to_the_persons_own_message_is_not_feedback(self, bot, model_server):
        asked, _ = await self._answered(bot, model_server)
        model_server.answers.append("Ok.")

        await bot.says("Und am Sonntag?", **{"m.relates_to": {"m.in_reply_to": {"event_id": asked}}})

        assert bot.entries("famstack.feedback") == []

    async def test_an_event_seen_again_is_recorded_once(self, bot, model_server):
        """The drain delivers at least once: a crash mid-handler replays it."""
        await self._answered(bot, model_server)
        reaction = {"m.relates_to": {"rel_type": "m.annotation", "event_id": "$sent-1",
                                     "key": "👍"}}

        await bot.receive("m.reaction", reaction, event_id="$thumbs")
        await bot.receive("m.reaction", reaction, event_id="$thumbs")

        assert len(bot.entries("famstack.feedback")) == 1

    async def test_a_reaction_no_turn_holds_is_left_alone(self, bot, model_server):
        await self._answered(bot, model_server)

        await bot.receive("m.reaction", {"m.relates_to": {
            "rel_type": "m.annotation", "event_id": "$someone-elses", "key": "👍"}})

        assert bot.entries("famstack.feedback") == []

    async def test_a_bots_reaction_is_not_a_persons(self, bot, model_server):
        asked, _ = await self._answered(bot, model_server)

        await bot.receive("m.reaction", {"m.relates_to": {
            "rel_type": "m.annotation", "event_id": asked, "key": "👀"}},
            sender="@archivist-bot:home.test")

        assert bot.entries("famstack.feedback") == []


# ── The resting state ─────────────────────────────────────────────────────

class TestRecordingCostsTheTurnNothing:
    async def test_a_turn_makes_only_the_requests_it_makes_to_answer(self, bot, model_server,
                                                                     httpserver):
        model_server.answers.append("Hello.")

        await bot.says("Hello")

        to_homeserver = [r for r, _ in httpserver.log if "/_matrix/" in r.path]
        assert model_server.calls == 1
        # One read: the room's config, which comes with every message (voice rooms).
        reads = [r.path for r in to_homeserver if r.method == "GET"]
        assert len(reads) == 1 and reads[0].endswith("/account_data/dev.famstack.room")
        assert sum(1 for r in to_homeserver if "/send/" in r.path) == 1
        assert bot.entries("famstack.feedback") == []


def _custom(bot: Bot, kind: str) -> list[dict]:
    """The custom entries of `kind` with their entry ids and conversation key."""
    found = []
    for path in sorted(bot.conversations.glob("*.jsonl")):
        header, *entries = map(json.loads, path.read_text().splitlines())
        found += [{**e, "conversation": header["famstack"]["conversation"]}
                  for e in entries if e.get("customType") == kind]
    return found
