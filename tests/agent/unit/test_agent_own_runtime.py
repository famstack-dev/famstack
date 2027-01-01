"""What the agent's own runtime promises, seen from the outside.

Two outsiders watch the agent here. The model server sees every request
the way oMLX does. The requests go over real HTTP through the OpenAI SDK.
The stack API sees every command line the way the core API does. The
command lines go over a real socket.
The model's answers are scripted: it is the one collaborator we cannot
run in this lane, and the model lane covers what it actually says.

The cases are the promises a family and the engine rely on:

- the engine can serve every request from its cache up to the new message;
- a change goes on record as the person the agent answered;
- the agent reads only the family's memory, and only in bounded amounts;
- a turn always ends with an answer;
- skills follow the Agent Skills format;
- a room's conversation survives a restart.
"""

from __future__ import annotations

import base64
import io
import json
import shlex
import socketserver
import threading
import time
from collections import deque
from pathlib import Path

import pytest
from openai import AsyncOpenAI
from PIL import Image
from werkzeug.wrappers import Response

from .paths import BOT, FAMILIAR, FAMSTACK as _REPO, STACKY  # noqa: E402,F401

from stack.agent_audience import sign, signed_audience  # noqa: E402

from stacklets.agent.familiar.answering.direct_commands import DirectCommands, tools_runner  # noqa: E402
from stacklets.agent.bot.stack_api import StackAPI  # noqa: E402
from stacklets.agent.familiar.household import reminders  # noqa: E402
from stacklets.agent.familiar.kernel import LANGUAGES, Turn  # noqa: E402
from stacklets.agent.familiar.loop import CAP_ANSWER, run_turn  # noqa: E402
from stacklets.agent.familiar.model import Model, images  # noqa: E402
from stacklets.agent.familiar.sessions import Conversation, Prompt  # noqa: E402
from stacklets.agent.familiar.toolbox import CommandTable, Tools  # noqa: E402
from stacklets.agent.familiar.toolbox.skills import Skills  # noqa: E402

COMMANDS = [("stack memory list show [<list>]", "Show and change the family's lists"),
            ("stack memory search <words>", "Full-text search over the memory")]
# The command table the bot gives the engine and its stack client.
TABLE = CommandTable.discover([], FAMILIAR / "status", tool="stack")


# ── Outsiders: the model server and the stack API ─────────────────────────

class ModelServer:
    """An OpenAI-compatible endpoint that answers from a script and records requests."""

    def __init__(self, httpserver):
        self.requests: list[dict] = []
        self._script: deque = deque()
        # The runtime's questions whether an answer claims a change, and the word they get.
        self.claim_checks: list[dict] = []
        self.verdict = "other"
        # The questions whether a message only asks to be told something, and the word they get.
        self.message_checks: list[dict] = []
        self.wants = "change"
        httpserver.expect_request("/v1/chat/completions", method="POST") \
            .respond_with_handler(self._handle)
        self.url = httpserver.url_for("/v1")

    def answers(self, text: str, thinking: str = "") -> "ModelServer":
        """A reply with `text`, streamed after `thinking` as oMLX streams a
        think block (`reasoning_content`)."""
        message = {"role": "assistant", "content": text}
        if thinking:
            message["reasoning_content"] = thinking
        self._script.append((message, "stop"))
        return self

    def calls(self, *calls: tuple[str, dict], finish: str = "tool_calls") -> "ModelServer":
        tool_calls = [{"id": f"call_{len(self._script)}_{i}", "type": "function",
                       "function": {"name": name, "arguments": json.dumps(args)}}
                      for i, (name, args) in enumerate(calls)]
        self._script.append(({"role": "assistant", "content": "", "tool_calls": tool_calls}, finish))
        return self

    def breaks_off(self) -> "ModelServer":
        """A streamed reply the engine ends with an error in the middle of a
        tool call, as oMLX did on the test machine."""
        self._script.append((None, "broken"))
        return self

    def _handle(self, request):
        body = request.get_json()
        if is_message_check(body):
            self.message_checks.append(body)
            return Response(verdict(body["model"], self.wants), content_type="application/json")
        if is_claim_check(body):
            self.claim_checks.append(body)
            return Response(verdict(body["model"], self.verdict), content_type="application/json")
        self.requests.append(body)
        message, finish = self._script.popleft() if self._script else (
            {"role": "assistant", "content": "(script ran out)"}, "stop")
        if finish == "broken":
            return Response(_broken_off(body["model"]), content_type="text/event-stream")
        usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
        if not body.get("stream"):
            return Response(json.dumps({
                "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": usage}), content_type="application/json")
        return Response(_sse(body["model"], message, finish, usage), content_type="text/event-stream")


def is_claim_check(body: dict) -> bool:
    """Whether a request asks if an answer reports an action (`familiar.loop.claims`)."""
    return str(body["messages"][-1]["content"]).startswith("Message: ")


def is_message_check(body: dict) -> bool:
    """Whether a request asks what a message wants, without an answer (`familiar.loop.claims`)."""
    asked = str(body["messages"][-1]["content"])
    return asked.startswith("Message: ") and "\nAnswer: " not in asked


def verdict(model: str, word: str) -> str:
    """The model's reply of one word to such a request."""
    return json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": model,
                       "choices": [{"index": 0, "finish_reason": "stop",
                                    "message": {"role": "assistant", "content": word}}]})


def _sse(model, message, finish, usage):
    """The reply as an OpenAI stream: the text in two pieces, each tool call
    as name then arguments in two pieces, the finish, then the usage."""
    def chunk(delta=None, finish_reason=None, usage=None):
        body = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": model,
                "choices": [] if usage else [{"index": 0, "delta": delta or {},
                                              "finish_reason": finish_reason}]}
        if usage:
            body["usage"] = usage
        return f"data: {json.dumps(body)}\n\n"

    out = [chunk({"role": "assistant"})]
    if message.get("reasoning_content"):
        out.append(chunk({"reasoning_content": message["reasoning_content"]}))
    text = message.get("content") or ""
    for piece in (text[:len(text) // 2], text[len(text) // 2:]):
        if piece:
            out.append(chunk({"content": piece}))
    for i, call in enumerate(message.get("tool_calls") or []):
        args = call["function"]["arguments"]
        out.append(chunk({"tool_calls": [{"index": i, "id": call["id"], "type": "function",
                                          "function": {"name": call["function"]["name"],
                                                       "arguments": args[:len(args) // 2]}}]}))
        out.append(chunk({"tool_calls": [{"index": i, "function": {"arguments": args[len(args) // 2:]}}]}))
    out.append(chunk({}, finish_reason=finish))
    out.append(chunk(usage=usage))
    return "".join(out) + "data: [DONE]\n\n"


def _broken_off(model):
    def chunk(delta):
        return "data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 0,
                                      "model": model, "choices": [{"index": 0, "delta": delta,
                                                                   "finish_reason": None}]}) + "\n\n"
    error = {"error": {"message": "Model output contains an unrecoverable tool call."}}
    return (chunk({"role": "assistant"})
            + chunk({"tool_calls": [{"index": 0, "id": "call_x", "type": "function",
                                     "function": {"name": "stack", "arguments": '{"comm'}}]})
            + f"data: {json.dumps(error)}\n\n")


class StackServer:
    """The core API's plaintext surface: records each command line, answers
    `reply`, or `reply(argv)` when it is a function. Like the real one it
    answers only a line that starts with the agent's token (`client` sends
    it), and records the line without it. It reads the room's people from
    the signed `audience` after the token, with famstack's own check. It
    records them in `audiences` ("" for none)."""

    TOKEN = "the-agents-token"
    AUDIENCE_KEY = "the-agents-audience-key"

    def __init__(self, reply: str = "ok\n"):
        self.lines: list[list[str]] = []
        self.audiences: list[str] = []
        self.reply = reply
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                line = shlex.split(self.rfile.readline().decode())
                if line[:2] != ["token", outer.TOKEN]:
                    self.wfile.write(b"the host API answers only a caller that sends its own "
                                     b"token\nstack-exit: 126\n")
                    return
                line = line[2:]
                signed, line = (line[1], line[2:]) if line[:1] == ["audience"] else ("", line)
                outer.audiences.append(signed_audience(signed, outer.AUDIENCE_KEY, now=time.time()))
                outer.lines.append(line)
                reply = outer.reply(line) if callable(outer.reply) else outer.reply
                self.wfile.write(reply.encode())

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def client(self) -> StackAPI:
        """familiar's client of this API, with the agent's token and audience key."""
        return StackAPI(host="127.0.0.1", port=self.port, token=self.TOKEN, table=TABLE,
                        sign=lambda people: sign(people, self.AUDIENCE_KEY, now=time.time()))

    def close(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def stack_api():
    server = StackServer()
    yield server
    server.close()


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    (root / "lisa").mkdir(parents=True)
    (root / "lisa" / "about.md").write_text("---\ntype: person\n---\nLisa plays the saxophone.\n")
    (tmp_path / "secret.txt").write_text("not the family's memory")
    (root / "family" / "lists").mkdir(parents=True)
    for slug, title in (("groceries", "Groceries"), ("market", "Farmers market"),
                        ("dates", "Dates")):
        (root / "family" / "lists" / f"{slug}.md").write_text(f"---\ntype: list\ntitle: {title}\n---\n")
    return root


class Agent:
    """The runtime wired the way the bot wires it, for one family."""

    def __init__(self, model_server, stack_api, vault, skills_dir, conversations):
        self.model_server = model_server
        skills = Skills.discover([skills_dir])
        self.tools = Tools(stack_api.client(),
                           commands=COMMANDS, skills=skills, table=TABLE)
        self.prompt = Prompt(tools=self.tools.schemas,
                             system="Rules for every turn.\n\nSkills:\n" + skills.catalog())
        self.model = Model(AsyncOpenAI(base_url=model_server.url, api_key="none"),
                           "Qwen3.6-35B-A3B-UD-MLX-4bit")
        self.conversations = conversations
        self.vault = vault
        self.direct = DirectCommands(tools_runner(self.tools), help_text="!memory list show <list>")

    async def hears(self, person: str, text: str, *, room: str = "!family:home",
                    audience: tuple[str, ...] = (), photos: tuple[str, ...] = (),
                    language: str = ""):
        talk = Conversation.open(self.conversations, room, "famstack")
        talk.say(person.capitalize(), text, context=[f"Sent Saturday. Speaking with {person}."],
                 images=photos)
        turn = Turn(person=person, room=room, audience=audience, language=language)
        direct = await self.direct.answer(text, turn, talk)
        if direct:
            return direct
        return await run_turn(self.model, self.tools, self.prompt, talk, turn)


@pytest.fixture
def model_server(httpserver):
    return ModelServer(httpserver)


@pytest.fixture
def skills_dir(tmp_path):
    folder = tmp_path / "skills" / "speaking"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: speaking\ndescription: How I say something aloud in the house.\n---\n"
        "Run `stack ai say` with plain sentences.\n")
    return tmp_path / "skills"


@pytest.fixture
def agent(model_server, stack_api, vault, skills_dir, tmp_path):
    return Agent(model_server, stack_api, vault, skills_dir, tmp_path / "conversations")


# ── The engine's cache ────────────────────────────────────────────────────

class TestTheEngineServesEachRequestFromItsCache:
    """Within a room, every request starts with the one before it. Because
    of this, the engine re-reads only what is new. A request that changed anything
    earlier would cost the whole prefix again (47 s instead of 17.5 s once)."""

    async def test_each_request_in_a_room_extends_the_one_before(self, agent, model_server):
        model_server.calls(("stack", {"command": "memory list show groceries"})) \
            .answers("Milk and eggs.").answers("You're welcome.")

        await agent.hears("marge", "What do we still need from the store?")
        await agent.hears("homer", "Thanks!")

        first, second, third = model_server.requests
        assert second["messages"][:len(first["messages"])] == first["messages"]
        assert third["messages"][:len(second["messages"])] == second["messages"]
        assert first["tools"] == second["tools"] == third["tools"]

    async def test_every_room_starts_with_the_same_tools_and_rules(self, agent, model_server):
        model_server.answers("Hello.").answers("Hi.")

        await agent.hears("marge", "Hello", room="!family:home")
        await agent.hears("bart", "Hi", room="!bart-dm:home")

        family, dm = model_server.requests
        assert family["tools"] == dm["tools"]
        assert family["messages"][0] == dm["messages"][0]

    async def test_what_changes_per_message_travels_with_that_message(self, agent, model_server):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        system, message = model_server.requests[0]["messages"]
        assert "Sent Saturday" not in system["content"]
        assert message["content"].startswith("Marge: Hello")
        assert "Sent Saturday" in message["content"]

    async def test_what_the_tools_return_ends_with_the_answer_language(self, model_server,
                                                                       stack_api, vault,
                                                                       skills_dir, tmp_path):
        """The model writes in the language of what it read last. After a
        German list it answered an English question in German. Because of
        this, each tool result says again which language the answer is in."""
        agent = Agent(model_server, stack_api, vault, skills_dir, tmp_path / "c")
        model_server.calls(("stack", {"command": "memory list show groceries"})) \
            .answers("Milk and eggs.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Homer", "What is on the shopping list?")

        await run_turn(agent.model, agent.tools, agent.prompt, talk,
                       Turn(person="homer", room="!family:home", language="English"))

        result = model_server.requests[1]["messages"][-1]["content"]
        # A list in a text room: the language, then the note to show it whole.
        assert result.endswith("\n\n(Answer homer in English. This chat is read, not heard: if "
                               "they asked what is on this list, show it whole. Copy every item "
                               "and every ## heading exactly as written above, without "
                               "translating them.)")

    async def test_qwen_is_asked_to_keep_earlier_turns_as_they_were(self, agent, model_server):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        request = model_server.requests[0]
        assert request["chat_template_kwargs"] == {"enable_thinking": True,
                                                   "preserve_thinking": True}
        assert request["thinking_budget"] == 128
        assert request["max_tokens"] == 2048
        assert request["stream"] is True, "every call streams, so the first token is timed"

    async def test_what_the_model_thinks_never_reaches_the_answer(self, agent, model_server):
        model_server.answers("Milk is still on it.", thinking="Marge asks about milk. I read.")

        outcome = await agent.hears("marge", "Is milk still on it?")

        assert outcome.answer == "Milk is still on it."

    async def test_a_model_it_does_not_know_gets_a_plain_request(self, model_server, stack_api,
                                                                vault, skills_dir, tmp_path):
        agent = Agent(model_server, stack_api, vault, skills_dir, tmp_path / "c")
        agent.model = Model(AsyncOpenAI(base_url=model_server.url, api_key="none"), "gemma-4-12b")
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        assert "chat_template_kwargs" not in model_server.requests[0]


# ── Who did it ────────────────────────────────────────────────────────────

class TestAProbeMeasuresThePrompt:
    """Calibration and cache warming read the prompt and write one token.
    When that token opens a tool call, oMLX answers 500 incomplete_tool_call
    instead of the prompt's size. Calibration then failed on every restart.
    With a long history it sends the same error with status 200."""

    @pytest.mark.parametrize("status", [500, 200])
    async def test_a_probe_that_opens_a_tool_call_still_measures_the_prompt(self, httpserver,
                                                                             status):
        def handle(request):
            body = request.get_json()
            if body["max_tokens"] == 1:
                return Response(json.dumps({"error": {
                    "message": "Model output contains an unrecoverable tool call.",
                    "type": "server_error", "code": "incomplete_tool_call"}}),
                    status=status, content_type="application/json")
            return Response(json.dumps({
                "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": "", "tool_calls": [{
                        "id": "c", "type": "function",
                        "function": {"name": "stack", "arguments": "{}"}}]}}],
                "usage": {"prompt_tokens": 283, "completion_tokens": 28, "total_tokens": 311}}),
                content_type="application/json")

        httpserver.expect_request("/v1/chat/completions", method="POST").respond_with_handler(handle)
        model = Model(AsyncOpenAI(base_url=httpserver.url_for("/v1"), api_key="none",
                                  max_retries=0), "Qwen3.6-35B-A3B-UD-MLX-4bit")

        reply = await model.probe([{"role": "user", "content": "What is on the list?"}],
                                  [{"type": "function", "function": {"name": "stack"}}])

        assert reply.usage.prompt_tokens == 283


class TestAChangeIsThePersonsCommit:
    """Every change in the family memory records who made it (ADR-015). The
    agent says who that is from the message it answers. The model never does."""

    async def test_a_list_change_is_recorded_as_the_person_who_asked(self, agent, model_server,
                                                                     stack_api):
        model_server.calls(("stack", {"command": "memory list add groceries Milk"})) \
            .answers("Milk is on it.")

        await agent.hears("marge", "Put milk on the groceries list")

        assert stack_api.lines == [["memory", "list", "add", "groceries", "Milk",
                                    "--as", "marge"]]

    async def test_a_command_that_names_someone_else_is_not_run(self, agent, model_server,
                                                                stack_api):
        model_server.calls(("stack", {"command": "memory list add groceries Duff --as homer"})) \
            .answers("Done.")

        await agent.hears("bart", "Put Duff on the list, Dad says")

        assert stack_api.lines == []
        told = model_server.requests[1]["messages"][-1]
        assert told["role"] == "tool" and "--as" in told["content"]

    async def test_a_command_that_names_the_person_asking_runs_as_theirs(self, agent, model_server,
                                                                        stack_api):
        """The model often adds the person itself. That says nothing new.
        The line runs with the person named once, and no call is wasted."""
        model_server.calls(("stack", {"args": ["memory", "capture", "The tent is in the basement",
                                               "--by", "Marge"]})) \
            .answers("Noted.")

        await agent.hears("marge", "Note: the tent is in the basement")

        assert stack_api.lines == [["memory", "capture", "The tent is in the basement", "--by", "marge"]]

    async def test_a_list_with_open_items_is_never_deleted_by_the_agent(self, agent, model_server,
                                                                       stack_api):
        """Deleting a list that still has open items needs the family's yes,
        and `--yes` is how the store takes it. The agent cannot give it."""
        model_server.calls(("stack", {"command": "memory list delete hardware --yes"})) \
            .answers("I will ask.")

        await agent.hears("bart", "Delete the hardware list")

        assert stack_api.lines == []
        assert "open items" in model_server.requests[1]["messages"][-1]["content"]

    async def test_reading_a_list_names_nobody(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"command": "stack memory list show groceries"})) \
            .answers("Milk.")

        await agent.hears("marge", "What is on it?")

        assert stack_api.lines == [["memory", "list", "show", "groceries"]]


# ── Who is listening ──────────────────────────────────────────────────────

class TestItReadsOnlyWhatTheRoomMayRead:
    """A person's own notes are theirs: in a room with others the agent reads
    the family's memory, not one person's. Who is listening is the room's to
    say, as who did a change is the person's."""

    async def test_a_lookup_goes_out_for_the_people_in_the_room(self, agent, model_server,
                                                               stack_api):
        model_server.calls(("stack", {"command": "memory find watercolor\nmemory card capture/Abc"})) \
            .answers("Nothing.")

        await agent.hears("bart", "Stacky, what did Mom note about my pictures?",
                          audience=("homer", "bart"))

        assert stack_api.lines == [["memory", "find", "watercolor"], ["memory", "card", "capture/Abc"]]
        assert stack_api.audiences == ["bart,homer", "bart,homer"]

    async def test_a_list_is_read_for_the_people_in_the_room(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"command": "memory list show market"})).answers("Kale.")

        await agent.hears("bart", "Stacky, what do we need from the market?", audience=("homer", "bart"))

        assert stack_api.lines == [["memory", "list", "show", "market"]]
        assert stack_api.audiences == ["bart,homer"]

    async def test_the_model_cannot_say_who_is_listening(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"command": "memory find watercolor --audience marge"})) \
            .answers("Ok.")

        await agent.hears("bart", "Stacky, Mom's notes?", audience=("homer", "bart"))

        assert stack_api.lines == []
        assert "--audience" in model_server.requests[1]["messages"][-1]["content"]


# ── A command as its words ────────────────────────────────────────────────

class TestACommandComesAsItsWords:
    """The `stack` tool takes a command as an array of words, `args`. The
    runtime quotes each word, because a model that thinks drops the quotes
    of a whole line now and then. An item of several words stays one item."""

    async def test_an_item_of_several_words_stays_one_item(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"args": ["memory", "list", "tick", "groceries",
                                               "Plain yogurt", "Butter 250 g"]})) \
            .answers("Ticked off.")

        await agent.hears("marge", "We have plain yogurt and butter 250 g")

        assert stack_api.lines == [["memory", "list", "tick", "groceries", "Plain yogurt",
                                    "Butter 250 g", "--as", "marge"]]

    async def test_quotes_around_a_word_are_not_part_of_the_item(self, agent, model_server,
                                                                stack_api):
        model_server.calls(("stack", {"args": ["memory", "list", "add", "groceries",
                                               '"Greek yogurt"']})) \
            .answers("It is on the list.")

        await agent.hears("marge", "Put Greek yogurt on the groceries list")

        assert stack_api.lines == [["memory", "list", "add", "groceries", "Greek yogurt",
                                    "--as", "marge"]]

    async def test_the_words_may_start_with_stack(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"args": ["stack", "memory", "list", "show", "market"]})) \
            .answers("Kale.")

        await agent.hears("marge", "What do we need from the market?")

        assert stack_api.lines == [["memory", "list", "show", "market"]]

    async def test_a_word_with_a_line_break_stays_one_word_on_one_line(self, agent, model_server,
                                                                      stack_api):
        model_server.calls(("stack", {"args": ["memory", "capture", "The tent\nis in the basement"]})) \
            .answers("Noted.")

        await agent.hears("marge", "Note: the tent is in the basement")

        assert stack_api.lines == [["memory", "capture", "The tent is in the basement", "--by", "marge"]]

    async def test_several_commands_are_several_calls_in_one_reply(self, agent, model_server,
                                                                   stack_api):
        """Changes run one after another, in the order of the calls."""
        model_server.calls(("stack", {"args": ["memory", "list", "add", "market", "Beets",
                                               "--section", "Vegetables"]}),
                           ("stack", {"args": ["memory", "list", "add", "market", "Cheddar",
                                               "--section", "Cheese"]})) \
            .answers("Both are on it.")

        await agent.hears("marge", "Beets and cheddar on the market list, by section")

        assert stack_api.lines == [
            ["memory", "list", "add", "market", "Beets", "--section", "Vegetables", "--as", "marge"],
            ["memory", "list", "add", "market", "Cheddar", "--section", "Cheese", "--as", "marge"]]

    async def test_the_tool_asks_for_the_words(self, agent, model_server):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        stack = model_server.requests[0]["tools"][0]["function"]
        assert stack["parameters"]["required"] == ["args"]
        assert stack["parameters"]["properties"]["args"]["items"] == {"type": "string"}


# ── Several commands in one call ──────────────────────────────────────────

class TestOneCallCarriesSeveralCommands:
    """Each model call costs seconds. Thus one `stack` call may carry
    several command lines. They run in order, like a short pipe without a shell."""

    async def test_the_lines_run_in_order_and_come_back_labelled(self, agent, model_server,
                                                                 stack_api):
        model_server.calls(("stack", {"command": "memory list show market\nmemory list show pharmacy"})) \
            .answers("Both lists.")

        await agent.hears("marge", "What is on market and pharmacy?")

        assert stack_api.lines == [["memory", "list", "show", "market"],
                                   ["memory", "list", "show", "pharmacy"]]
        result = model_server.requests[1]["messages"][-1]["content"]
        assert result.index("$ memory list show market") < result.index("$ memory list show pharmacy")

    async def test_a_refused_line_does_not_stop_the_others(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"command": "memory list add market Eggs --as homer\nmemory list show market"})) \
            .answers("Ok.")

        await agent.hears("bart", "Eggs on the market list, Dad says")

        assert stack_api.lines == [["memory", "list", "show", "market"]]
        assert "--as" in model_server.requests[1]["messages"][-1]["content"]

    async def test_a_long_result_is_cut_and_says_how_to_get_less(self, agent, model_server,
                                                                 stack_api):
        stack_api.reply = "x" * 20000
        model_server.calls(("stack", {"command": "memory search Lisa"})).answers("A lot.")

        await agent.hears("marge", "Everything about Lisa")

        result = model_server.requests[1]["messages"][-1]["content"]
        assert len(result) < 8000
        assert "Ask for less" in result

    async def test_the_model_gets_one_tool(self, agent, model_server):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        assert [t["function"]["name"] for t in model_server.requests[0]["tools"]] == ["stack"]


# ── Direct commands ───────────────────────────────────────────────────────

class TestADirectCommandRunsWithoutAnyModel:
    """"!<command>" runs the command as typed: exact, instant, for when the
    person knows what they want. The rules of the tool still hold."""

    async def test_the_command_runs_and_its_output_is_the_answer(self, agent, model_server,
                                                               stack_api):
        stack_api.reply = "Farmers market (family/lists/market.md): 1 open\n- [ ] Kale\n"

        outcome = await agent.hears("homer", "!memory list show market")

        assert stack_api.lines == [["memory", "list", "show", "market"]]
        assert model_server.requests == []
        assert "- [ ] Kale" in outcome.answer

    async def test_a_change_is_still_the_persons(self, agent, stack_api):
        await agent.hears("bart", "!memory list add market Kale")

        assert stack_api.lines == [["memory", "list", "add", "market", "Kale", "--as", "bart"]]

    async def test_naming_someone_else_is_still_refused(self, agent, stack_api):
        outcome = await agent.hears("bart", "!memory list add market Duff --as homer")

        assert stack_api.lines == [] and "--as" in outcome.answer

    async def test_a_bare_bang_says_how(self, agent, model_server):
        outcome = await agent.hears("homer", "!")

        assert outcome.answer == "!memory list show <list>" and model_server.requests == []

    async def test_the_model_reads_it_as_the_persons(self, agent, model_server, stack_api):
        """As Claude Code records a `!` command: the person ran it. Written as
        the model's own answer, the model began to answer in raw output."""
        stack_api.reply = "- [ ] Kale\n"
        await agent.hears("homer", "!memory list show market")
        model_server.answers("Kale.")

        await agent.hears("homer", "Which of these do I need first?")

        history = model_server.requests[0]["messages"]
        assert history[-3]["content"].startswith("Homer: !memory list show market")
        assert history[-2] == {"role": "user",
                               "content": "<output of !memory list show market>\n- [ ] Kale\n</output>"}
        assert not any(m["role"] == "assistant" for m in history)

    async def test_another_bot_brings_its_own_commands(self, agent, model_server):
        """An admin bot (Stacker) runs its own commands the same way."""
        ran = []

        async def admin(line, turn):
            ran.append((line, turn.person))
            return "docs: running"

        agent.direct = DirectCommands(admin)

        outcome = await agent.hears("homer", "!status docs")

        assert ran == [("status docs", "homer")] and "docs: running" in outcome.answer

    async def test_a_message_that_only_starts_with_exclamation_is_no_command(self, agent,
                                                                             model_server,
                                                                             stack_api):
        model_server.answers("Yes!")

        await agent.hears("bart", "!!! We won")

        assert len(model_server.requests) == 1 and stack_api.lines == []


class TestForgetStartsTheRoomsConversationAfresh:
    """"!forget" (or "!clear") starts the room's conversation afresh: the model
    reads nothing said there before. A history the model copies from stops
    being copied, such as a reply that was a command line written as text.
    Nothing is deleted: the old conversation is kept aside, next to the conversations folder."""

    async def test_the_model_reads_nothing_said_before(self, agent, model_server):
        model_server.answers("Santa's Little Helper.")
        await agent.hears("homer", "What is the name of Bart's dog?")
        await agent.hears("homer", "!forget", language="de")
        model_server.answers("Hello Homer.")

        await agent.hears("homer", "Hello")

        history = json.dumps(model_server.requests[-1]["messages"])
        assert "Little Helper" not in history and "dog" not in history

    async def test_it_says_so_in_the_persons_language_without_a_model(self, agent,
                                                                       model_server):
        outcome = await agent.hears("homer", "!clear", language="de")

        assert outcome.answer and outcome.answer == LANGUAGES.text("forgot", "de")
        assert outcome.answer != LANGUAGES.text("forgot", "en")
        assert model_server.requests == []

    async def test_the_old_conversation_is_kept_aside(self, agent, model_server, tmp_path):
        model_server.answers("Santa's Little Helper.")
        await agent.hears("homer", "What is the name of Bart's dog?")

        await agent.hears("homer", "!forget")

        [aside] = (tmp_path / "conversations-aside").glob("*.jsonl")
        assert "Santa's Little Helper." in aside.read_text(encoding="utf-8")

    async def test_other_rooms_keep_their_conversation(self, agent, model_server):
        model_server.answers("Santa's Little Helper.")
        await agent.hears("homer", "What is the name of Bart's dog?", room="!kitchen:home")
        await agent.hears("homer", "!forget", room="!family:home")
        model_server.answers("He is ten.")

        await agent.hears("homer", "And how old is he?", room="!kitchen:home")

        assert "Little Helper" in json.dumps(model_server.requests[-1]["messages"])

    async def test_a_room_with_nothing_said_before_answers_the_same(self, agent, model_server):
        outcome = await agent.hears("homer", "!forget", room="!new:home")
        model_server.answers("Hello Homer.")
        await agent.hears("homer", "Hello", room="!new:home")

        assert outcome.answer == LANGUAGES.text("forgot", "")
        assert "!forget" not in json.dumps(model_server.requests[-1]["messages"])


# ── Every turn ends with an answer ────────────────────────────────────────

class TestATurnEndsWithAnAnswer:

    async def test_the_answer_is_the_reply_without_tool_calls(self, agent, model_server):
        model_server.calls(("stack", {"command": "memory list show"})).answers("Three lists.")

        outcome = await agent.hears("marge", "Which lists are there?")

        assert outcome.answer == "Three lists."
        assert outcome.calls == 2

    async def test_calls_in_a_cut_off_reply_are_not_run(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"command": "memory list add groceries Mil"}),
                           finish="length").answers("Once more, please.")

        await agent.hears("marge", "Milk on it")

        assert stack_api.lines == []
        assert "cut off" in model_server.requests[1]["messages"][-1]["content"]

    async def test_a_turn_that_keeps_calling_tools_still_answers(self, agent, model_server):
        for _ in range(10):
            model_server.calls(("stack", {"command": "memory list show"}))

        outcome = await agent.hears("marge", "Which lists?")

        assert outcome.answer == CAP_ANSWER
        assert outcome.calls == 8

    async def test_arguments_that_do_not_parse_are_answered_not_raised(self, agent, model_server):
        model_server._script.append(({"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "stack", "arguments": "{not json"}}]}, "tool_calls"))
        model_server.answers("Sorry.")

        outcome = await agent.hears("marge", "Hello")

        assert outcome.answer == "Sorry."
        assert "not valid JSON" in model_server.requests[1]["messages"][-1]["content"]


# ── The bot's own commands ────────────────────────────────────────────────

class TestTheBotCanAnswerCommandsItself:
    """Some commands are the bot's to run, not the stack's: posting a voice
    message needs the bot's own Matrix connection. They sit in the same
    command table and are called the same way."""

    async def test_a_bots_command_is_listed_and_answered_by_the_bot(self, model_server,
                                                                   stack_api, vault, skills_dir,
                                                                   tmp_path):
        heard = []

        async def voice(text, turn):
            heard.append((text, turn.person, turn.room))
            return "sent as a voice message"

        agent = Agent(model_server, stack_api, vault, skills_dir, tmp_path / "conversations")
        agent.tools = Tools(stack_api.client(), commands=COMMANDS,
                            skills=Skills([]), table=TABLE, local={"voice": ('voice "<text>"',
                                                                "Send it as a voice message", voice)})
        agent.prompt = Prompt(tools=agent.tools.schemas, system="Rules.")
        model_server.calls(("stack", {"command": 'voice "Dinner is ready."'})).answers("Ok.")

        await agent.hears("marge", "Send it to me as a voice message")

        assert heard == [("Dinner is ready.", "marge", "!family:home")]
        assert stack_api.lines == []
        assert 'stack voice "<text>"' in model_server.requests[0]["tools"][0]["function"]["description"]
        assert "sent as a voice message" in model_server.requests[1]["messages"][-1]["content"]


    async def test_a_command_named_as_the_argument_is_still_run(self, model_server, stack_api,
                                                               vault, skills_dir, tmp_path):
        """Qwen writes the command as the argument's name now and then:
        `{"voice": "<text>"}` rather than `{"command": "voice \"<text>\""}`.
        It went back as "an empty command", and the model gave up on it."""
        heard = []

        async def voice(text, turn):
            heard.append(text)
            return "sent as a voice message"

        agent = Agent(model_server, stack_api, vault, skills_dir, tmp_path / "conversations")
        agent.tools = Tools(stack_api.client(), commands=COMMANDS,
                            skills=Skills([]), table=TABLE, local={"voice": ('voice "<text>"',
                                                                "Send it as a voice message", voice)})
        agent.prompt = Prompt(tools=agent.tools.schemas, system="Rules.")
        model_server.calls(("stack", {"voice": "Tonight is poker night."}),
                           ("stack", {"memory": "list show groceries"})).answers("Ok.")

        await agent.hears("marge", "Send it to me as a voice message")

        assert heard == ["Tonight is poker night."]
        assert stack_api.lines[0][:4] == ["memory", "list", "show", "groceries"]


    async def test_a_command_line_written_as_the_tools_name_is_still_run(self, agent,
                                                                         model_server,
                                                                         stack_api):
        """Qwen also wrote the whole line as the tool's name: `stack kettle
        status`, with no arguments. It got "there is no tool" back."""
        model_server.calls(("stack memory list show groceries", {})).answers("Milk.")

        await agent.hears("marge", "What is on the groceries list?")

        assert stack_api.lines[0][:4] == ["memory", "list", "show", "groceries"]

    @pytest.mark.parametrize("name, command", [
        ("stack memory list create", 'create groceries --title "Groceries"'),
        ("stack memory list", 'list create groceries --title "Groceries"'),
        ("stack memory list", 'memory list create groceries --title "Groceries"'),
    ])
    async def test_words_the_name_and_the_command_both_carry_are_run_once(
            self, agent, model_server, stack_api, name, command):
        """Qwen named the tool `stack memory list create`. It began the
        command with `create` again. Five calls in one turn ran `create
        create groceries` and failed. The list was never started."""
        model_server.calls((name, {"command": command})).answers("Started it.")

        await agent.hears("marge", "Put eggs on the grocery list")

        assert stack_api.lines[0] == ["memory", "list", "create", "groceries",
                                      "--title", "Groceries", "--as", "marge"]


# The usage lines the bot offers, as the model reads them in the tool's description.
OFFERED = [("stack memory find <words> [--type <type>] [--since YYYY-MM-DD]", "Find cards"),
           ("stack memory card <id> [<id> ...]", "Show cards by id"),
           ("stack memory links <id> [--depth 2]", "Show the cards linked to a card"),
           ('stack memory capture "<text>"', "File a note into the memory"),
           ("stack hue brightness", "Set the lights' brightness"),
           ("stack home announce", "Say something in every room")]


class TestACallWrittenAsNamedArgumentsRunsTheLineItNames:
    """Qwen fills the usage line's placeholders as JSON fields instead of
    writing the line as `command`: 29 of 30 calls in one family's
    conversation. Two or more fields were dropped without a word.
    Because of this, `memory find --type email --since ...` ran as
    `memory find`. That gives the newest cards of every type. One field's
    name went out as a search word."""

    @pytest.fixture
    def offered(self, agent, stack_api):
        agent.tools = Tools(stack_api.client(), commands=OFFERED,
                            skills=Skills([]), table=TABLE)
        agent.prompt = Prompt(tools=agent.tools.schemas, system="Rules.")
        return agent

    @pytest.mark.parametrize("name, arguments, line", [
        ("stack memory find", {"words": "Moe", "type": "email", "since": "2026-10-23"},
         ["memory", "find", "Moe", "--type", "email", "--since", "2026-10-23"]),
        ("stack memory find", {"words": "", "type": "document", "since": "2026-10-01"},
         ["memory", "find", "--type", "document", "--since", "2026-10-01"]),
        ("stack memory find", {"words": "tent broken"}, ["memory", "find", "tent", "broken"]),
        ("stack memory card", {"id": "email-3f9a2c"}, ["memory", "card", "email-3f9a2c"]),
        ("stack memory card", {"ids": ["email-3f9a2c", "note-7f3a9c"]},
         ["memory", "card", "email-3f9a2c", "note-7f3a9c"]),
        ("stack memory links", {"id": "person-lisa", "depth": 2},
         ["memory", "links", "person-lisa", "--depth", "2"]),
        ("stack hue brightness", {"brightness": 40}, ["hue", "brightness", "40"]),
        ("stack home announce", {"text": "Dinner is ready"},
         ["home", "announce", "Dinner is ready"]),
        ("stack", {"command": "memory find moe", "type": "email"},
         ["memory", "find", "moe", "--type", "email"]),
        ("stack hue brightness", {"command": 40}, ["hue", "brightness", "40"]),
    ])
    async def test_every_field_is_in_the_line_and_no_fields_name(self, offered, model_server,
                                                                 stack_api, name, arguments, line):
        model_server.calls((name, arguments)).answers("Ok.")

        await offered.hears("marge", "Kam diese Woche Post von Moe?")

        assert stack_api.lines == [line]

    @pytest.mark.parametrize("name, arguments", [
        ("stack memory find", {"words": "Moe", "filter": {"type": "email"}}),
        ("stack", {"command": "memory find moe\nmemory card email-3f9a2c", "type": "email"}),
    ])
    async def test_fields_that_make_no_line_run_nothing_and_say_how(self, offered, model_server,
                                                                    stack_api, name, arguments):
        model_server.calls((name, arguments)).answers("Ok.")

        await offered.hears("marge", "Kam diese Woche Post von Moe?")

        assert stack_api.lines == []
        assert 'Put the command\'s words in "args"' in model_server.requests[1]["messages"][-1]["content"]


# ── Skills ────────────────────────────────────────────────────────────────

class TestSkillsFollowTheAgentSkillsFormat:
    """Only a skill's name and description are in every prompt. Its body
    comes when the model opens it (agentskills.io, progressive disclosure)."""

    async def test_the_prompt_lists_name_and_description_not_the_body(self, agent, model_server):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        system = model_server.requests[0]["messages"][0]["content"]
        assert "- speaking: How I say something aloud in the house." in system
        assert "stack ai say" not in system

    async def test_opening_a_skill_gives_its_instructions(self, agent, model_server, stack_api):
        model_server.calls(("stack", {"command": "skill speaking"})).answers("Ok.")

        await agent.hears("marge", "Sag es laut")

        assert "stack ai say" in model_server.requests[1]["messages"][-1]["content"]
        assert stack_api.lines == [], "the runtime answers `skill` itself"

    async def test_the_tool_names_the_skills_there_are(self, agent, model_server):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        description = model_server.requests[0]["tools"][0]["function"]["description"]
        assert "skill <name>" in description and "speaking" in description


# ── The record ────────────────────────────────────────────────────────────

def _entries(folder: Path) -> list[dict]:
    """The one room file in `folder`, as a reader of pi's session format reads it."""
    [path] = [p for p in folder.glob("*.jsonl") if "before-sessions" not in p.name]
    return [json.loads(line) for line in path.read_text().splitlines()]


class TestEveryTurnIsRecordedInPisSessionFormat:
    """Each room's conversation is a pi session file (version 3). It is the
    record of daily use. It tunes the agent, and later it trains a model of
    its own.
    Any tool that reads pi sessions reads it."""

    async def test_the_file_is_a_session_of_linked_entries(self, agent, model_server, tmp_path):
        model_server.answers("Hello.")

        await agent.hears("marge", "Hello")

        header, *entries = _entries(tmp_path / "conversations")
        assert header["type"] == "session" and header["version"] == 3
        assert entries[0]["parentId"] is None
        assert all(e["parentId"] == before["id"] for before, e in zip(entries, entries[1:]))
        assert all(e["timestamp"].endswith("Z") for e in entries)

    async def test_a_model_message_names_its_model_tokens_and_time(self, agent, model_server,
                                                                  stack_api, tmp_path):
        model_server.calls(("stack", {"command": "memory search tent"})).answers("Broken.")

        await agent.hears("homer", "How is the tent?")

        said = [e["message"] for e in _entries(tmp_path / "conversations") if e["type"] == "message"]
        call, result, answer = said[-3:]
        assert call["role"] == "assistant" and call["stopReason"] == "toolUse"
        assert call["model"] == "Qwen3.6-35B-A3B-UD-MLX-4bit"
        assert {"input", "output", "cacheRead", "totalTokens"} <= call["usage"].keys()
        assert call["content"][0] == {"type": "toolCall", "id": call["content"][0]["id"],
                                      "name": "stack", "arguments": {"command": "memory search tent"},
                                      "rawArguments": '{"command": "memory search tent"}'}
        assert result["role"] == "toolResult" and result["toolName"] == "stack"
        assert result["isError"] is False
        assert answer["content"] == [{"type": "text", "text": "Broken."}]
        assert answer["stopReason"] == "stop" and "totalMs" in answer["timing"]

    async def test_a_command_that_failed_is_recorded_as_an_error(self, agent, model_server,
                                                                 stack_api, tmp_path):
        """The model reads the failure as text. Whoever learns from the record
        must not count it as a command that worked."""
        stack_api.reply = "error: no list 'hardware'\nstack-exit:1\n"
        model_server.calls(("stack", {"command": "memory list show hardware"})).answers("None.")

        await agent.hears("homer", "What is on the hardware list?")

        [result] = [e["message"] for e in _entries(tmp_path / "conversations")
                    if e["type"] == "message" and e["message"]["role"] == "toolResult"]
        assert result["isError"] is True
        assert "no list 'hardware'" in result["content"][0]["text"]

    async def test_a_call_to_a_tool_that_does_not_exist_is_an_error(self, agent, model_server,
                                                                    tmp_path):
        model_server.calls(("search", {"query": "tent"})).answers("Broken.")

        await agent.hears("homer", "Tent?")

        [result] = [e["message"] for e in _entries(tmp_path / "conversations")
                    if e["type"] == "message" and e["message"]["role"] == "toolResult"]
        assert result["isError"] is True

    async def test_a_time_that_was_not_measured_is_unknown_not_zero(self, agent, model_server,
                                                                   tmp_path):
        """A reply sent whole has no first token to time. Such a reply comes
        when the turn asks again, plainly, after a broken stream. The record
        says null, because an average over the record must not go towards 0 ms."""
        model_server.breaks_off().answers("Hello.")

        await agent.hears("marge", "Hello")

        [answer] = [e["message"] for e in _entries(tmp_path / "conversations")
                    if e["type"] == "message" and e["message"]["role"] == "assistant"]
        assert answer["timing"]["firstTokenMs"] is None
        assert answer["timing"]["totalMs"] >= 0

    async def test_the_prompt_the_model_saw_is_recorded_once_until_it_changes(
            self, agent, model_server, tmp_path):
        model_server.answers("Hello.").answers("Hi.")

        await agent.hears("marge", "Hello")
        await agent.hears("marge", "Hi")
        agent.prompt = Prompt(tools=agent.prompt.tools, system=agent.prompt.system + "\nNew rule.")
        model_server.answers("Ok.")
        await agent.hears("marge", "Und jetzt?")

        systems = [e["message"] for e in _entries(tmp_path / "conversations")
                   if e["type"] == "message" and e["message"]["role"] == "system"]
        assert len(systems) == 2
        assert systems[-1]["sections"]["system"].endswith("New rule.")
        assert systems[0]["toolsAdded"][0]["function"]["name"] == "stack"

    async def test_a_commands_output_is_the_systems_not_the_persons(self, agent, stack_api,
                                                                   tmp_path):
        stack_api.reply = "- [ ] Kale\n"

        await agent.hears("homer", "!memory list show market")

        injected = [e for e in _entries(tmp_path / "conversations") if e["type"] == "custom_message"]
        assert [e["customType"] for e in injected] == ["famstack.direct"]
        again = Conversation.open(tmp_path / "conversations", "!family:home", "famstack")
        assert again.messages[-1]["content"].startswith("<output of !memory list show market>")

    async def test_the_model_gets_its_own_words_back_after_a_restart(self, agent, model_server,
                                                                    stack_api, tmp_path):
        """The arguments as the model wrote them, spacing and all: anything
        else would change the bytes and end the cache there."""
        model_server.calls(("stack", {"command": "memory search   tent"})).answers("Broken.")
        await agent.hears("homer", "Tent?")
        sent = model_server.requests[-1]["messages"]

        again = Conversation.open(tmp_path / "conversations", "!family:home", "famstack")

        assert agent.prompt.request(again) == sent + [again.messages[-1]]

    def test_a_conversation_from_before_is_carried_over(self, tmp_path):
        folder = tmp_path / "c"
        folder.mkdir()
        old = [{"role": "user", "content": "Marge: Hello"}, {"role": "assistant", "content": "Hello!"}]
        (folder / "family_home.jsonl").write_text("".join(json.dumps(m) + "\n" for m in old))

        talk = Conversation.open(folder, "!family:home", "famstack")

        assert talk.messages == old
        assert _entries(folder)[0]["type"] == "session"
        assert (folder / "family_home.before-sessions.jsonl").exists()


# ── Restarts ──────────────────────────────────────────────────────────────

class TestARoomsConversationSurvivesARestart:

    async def test_after_a_restart_the_room_continues_where_it_was(self, model_server, stack_api,
                                                                   vault, skills_dir, tmp_path):
        model_server.answers("Milk.").answers("You're welcome.")
        before = Agent(model_server, stack_api, vault, skills_dir, tmp_path / "c")
        await before.hears("marge", "What is missing?")

        after = Agent(model_server, stack_api, vault, skills_dir, tmp_path / "c")
        await after.hears("marge", "Thanks")

        first, second = model_server.requests
        assert second["messages"][:len(first["messages"]) + 1] == \
            first["messages"] + [{"role": "assistant", "content": "Milk."}]


# ── Telling the room what is happening ────────────────────────────────────

from stacklets.agent.familiar.kernel.plugins import Plugin, Plugins  # noqa: E402


class TestTheRoomHearsWhatTheAgentIsDoing:
    """A turn with tools takes seconds. The room gets one plain line that says
    what is happening. Codex writes a preamble before its tool calls in the
    same way. Anthropic summarises thinking with a smaller model."""

    async def test_a_module_hears_of_the_tools_before_they_run(self, agent, model_server,
                                                                stack_api):
        seen_before_tools = []

        class Watcher(Plugin):
            async def tool_execution_start(self, reply, turn):
                seen_before_tools.append(len(stack_api.lines))

        model_server.calls(("stack", {"command": "memory list show groceries"})) \
            .answers("Milk.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Marge", "What is on the groceries list?")

        await run_turn(agent.model, agent.tools, agent.prompt, talk,
                       Turn(person="marge", room="!family:home"), plugins=Plugins([Watcher()]))

        assert seen_before_tools == [0]

    async def test_a_module_that_listens_gets_the_answer_once_its_reply_is_complete(
            self, agent, model_server):
        """A speech engine gets the answer only when the model wrote all of it
        and asked for no tool. This is because text spoken earlier could claim
        what a command in the same reply then failed to do."""
        pieces = []

        class Listener(Plugin):
            async def answer_ready(self, answer, turn):
                pieces.append(answer)
                return False

        model_server.answers("Milk and eggs.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Marge", "What is missing?")

        outcome = await run_turn(agent.model, agent.tools, agent.prompt, talk,
                                 Turn(person="marge", room="!family:home"),
                                 plugins=Plugins([Listener()]))

        assert model_server.requests[0]["stream"] is True
        assert pieces == ["Milk and eggs."]
        assert outcome.answer == "Milk and eggs."
        assert outcome.usage[0].first_token_ms is not None

    async def test_text_written_next_to_a_command_never_reaches_a_listener(self, agent,
                                                                           model_server):
        pieces = []

        class Listener(Plugin):
            async def answer_ready(self, answer, turn):
                pieces.append(answer)
                return False

        model_server.calls(("stack", {"command": "memory list add groceries Donuts"}))
        model_server._script[-1][0]["content"] = "Donuts are on the list."
        model_server.answers("Done.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Marge", "Put donuts on the list.")

        await run_turn(agent.model, agent.tools, agent.prompt, talk,
                       Turn(person="marge", room="!family:home"),
                       plugins=Plugins([Listener()]))

        assert pieces == ["Done."]

    async def test_a_reply_the_model_server_breaks_off_is_asked_for_again(self, agent,
                                                                           model_server):
        """The engine has ended a streamed reply in the middle of a tool call.
        No tool has run by then. Thus the turn asks once more, plainly."""
        model_server.breaks_off().answers("Milk and eggs.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Marge", "What is missing?")

        outcome = await run_turn(agent.model, agent.tools, agent.prompt, talk,
                                 Turn(person="marge", room="!family:home"))

        assert outcome.answer == "Milk and eggs."
        assert not model_server.requests[1].get("stream")

    async def test_a_rewrite_before_a_speaking_module_is_heard_once_as_rewritten(
            self, agent, model_server):
        """The persona's rewrite came after the voice module had spoken the
        model's text: the house heard both, the chat showed only the rewrite."""
        heard = []

        class Rewrite(Plugin):
            async def message_end(self, answer, turn):
                return "Nine things, milk first."

        class Speaking(Plugin):
            async def answer_ready(self, answer, turn):
                heard.append(answer)
                return True

        model_server.answers("The list has nine things: milk, bread, apples and so on.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Marge", "What is on the groceries list?")

        outcome = await run_turn(agent.model, agent.tools, agent.prompt, talk,
                                 Turn(person="marge", room="!family:home"),
                                 plugins=Plugins([Rewrite(), Speaking()]))

        assert heard == ["Nine things, milk first."]
        assert outcome.answer == "Nine things, milk first." and outcome.spoken

    async def test_a_failing_module_does_not_fail_the_turn(self, agent, model_server):
        class Broken(Plugin):
            name = "broken"

            async def message_end(self, answer, turn):
                raise RuntimeError("boom")

        model_server.answers("Hello.")
        talk = Conversation.open(agent.conversations, "!family:home", "famstack")
        talk.say("Marge", "Hello")

        outcome = await run_turn(agent.model, agent.tools, agent.prompt, talk,
                                 Turn(person="marge", room="!family:home"),
                                 plugins=Plugins([Broken()]))

        assert outcome.answer == "Hello."


from stacklets.agent.familiar.presence.personality import Personality  # noqa: E402


class TestThePersonalityPlugin:

    def test_the_persona_is_part_of_the_rules_every_room_shares(self):
        assert "warm" in Personality("I am warm and brief.").system_section()


# ── Compaction by reference ───────────────────────────────────────────────

class TestALongConversationIsKeptShort:
    """Compaction invalidates the room's cache. Because of this, it happens
    only when the history is over its budget. It is restorable (Manus).
    Earlier turns become a digest that names the cards they used, by id and
    version. Any of them can then be read again. The last turns stay word
    for word."""

    def _long(self, conversations, turns=8):
        talk = Conversation.open(conversations, "!family:home", "famstack")
        for n in range(turns):
            talk.say("Marge", f"Question {n}: what is on list {n}?")
            talk.append({"role": "assistant", "content": "", "tool_calls": [
                {"id": f"c{n}", "type": "function",
                 "function": {"name": "stack", "arguments": '{"command": "memory card list-x"}'}}]})
            talk.append({"role": "tool", "tool_call_id": f"c{n}",
                         "content": f"list-list{n}  list  2026-10-1{n % 10}  List {n}  @abc{n}def  links 2\n"
                                    + "x" * 2000})
            talk.append({"role": "assistant", "content": f"Answer {n}."})
        return talk

    def test_a_short_conversation_is_left_as_it_is(self, tmp_path):
        talk = self._long(tmp_path / "c", turns=2)
        before = list(talk.messages)

        assert talk.compact(tool="stack", budget_tokens=100_000) is False
        assert talk.messages == before

    def test_earlier_turns_become_a_digest_and_the_last_stay_verbatim(self, tmp_path):
        talk = self._long(tmp_path / "c")

        assert talk.compact(tool="stack", budget_tokens=2_000, keep_turns=2) is True

        digest = talk.messages[0]["content"]
        assert "Question 0" in digest and "Answer 0." in digest
        assert "list-list0@abc0def" in digest
        assert "x" * 100 not in digest
        assert talk.messages[-1] == {"role": "assistant", "content": "Answer 7."}
        assert any(m.get("content", "").startswith("Marge: Question 6") for m in talk.messages)

    def test_the_whole_conversation_stays_in_the_rooms_file(self, tmp_path):
        """Compaction shortens what the model sees, never the record."""
        talk = self._long(tmp_path / "c")
        talk.compact(tool="stack", budget_tokens=2_000, keep_turns=2)

        entries = _entries(tmp_path / "c")
        assert any("Question 0" in json.dumps(e) for e in entries if e["type"] == "message")
        compaction = [e for e in entries if e["type"] == "compaction"]
        assert len(compaction) == 1 and "Question 0" in compaction[0]["summary"]

    def test_after_compaction_the_room_continues_from_the_short_version(self, tmp_path):
        talk = self._long(tmp_path / "c")
        talk.compact(tool="stack", budget_tokens=2_000, keep_turns=2)

        again = Conversation.open(tmp_path / "c", "!family:home", "famstack")

        assert again.messages == talk.messages


# ── Reminders ─────────────────────────────────────────────────────────────

def _reminding(agent, stack_api, *, speak: bool = True):
    api = stack_api.client()
    agent.tools = Tools(api, commands=COMMANDS, skills=Skills([]), table=TABLE,
                        local={"remind": ("", "", reminders.remind(api, speak=speak))},
                        typed=[reminders.remind_tool(api, speak=speak)])
    agent.prompt = Prompt(tools=agent.tools.schemas, system="Rules.")
    return agent


class TestAReminderIsAMessageAtATime:
    """"Remind me in four minutes" is no appointment for the calendar. It
    is a message to the person when the time comes. It goes to the chat
    they asked in. The agent asks the family's scheduler to send it as the agent.
    The message mentions the person, because then their phone rings."""

    async def test_the_person_who_asked_is_messaged_in_their_chat(self, agent, model_server,
                                                                 stack_api):
        _reminding(agent, stack_api)
        model_server.calls(("stack", {"command": 'remind in 4m "Get the cake out of the oven"'})) \
            .answers("I will remind you.")

        await agent.hears("marge", "Remind me in 4 minutes to get the cake out of the oven",
                          room="!kitchen:home")

        line, _spoken = stack_api.lines
        assert line[:3] == ["core", "schedule", "add"]
        assert line[3].startswith("remind-marge-")
        assert line[4:] == ["in 4m", "--title", "Get the cake out of the oven", "--by", "marge",
                            "--for", "marge", "--", "messages", "send", "!kitchen:home",
                            "Get the cake out of the oven", "--as", "agent", "--mention", "marge"]

    async def test_a_reminder_for_someone_else_mentions_them(self, agent, model_server, stack_api):
        """Marge set it, Homer gets it: the entry says both."""
        _reminding(agent, stack_api)
        model_server.calls(("stack", {"command":
                                      'remind at 2026-10-27 17:00 "Bring out the trash" --for Homer'})) \
            .answers("Done.")

        await agent.hears("marge", "Remind Homer on Tuesday at 17:00 to bring out the trash")

        line, _spoken = stack_api.lines
        assert line[3].startswith("remind-homer-")
        assert line[4:11] == ["at 2026-10-27 17:00", "--title", "Bring out the trash",
                              "--by", "marge", "--for", "homer"]
        assert line[-4:] == ["--as", "agent", "--mention", "homer"]

    async def test_a_reminder_is_also_spoken_in_the_house_in_the_turns_language(
            self, agent, model_server, stack_api):
        """Reminders use every channel, because they are usually important.
        The house hears a reminder at the same time as the message."""
        _reminding(agent, stack_api)
        model_server.calls(("stack", {"command": 'remind in 4m "Kuchen aus dem Ofen"'})) \
            .answers("Mach ich.")

        await agent.hears("marge", "Erinnere mich in 4 Minuten an den Kuchen",
                          room="!kitchen:home", language="de")

        message, spoken = stack_api.lines
        assert message[4:] == ["in 4m", "--title", "Kuchen aus dem Ofen", "--by", "marge",
                               "--for", "marge", "--", "messages", "send", "!kitchen:home",
                               "Kuchen aus dem Ofen", "--as", "agent", "--mention", "marge"]
        assert spoken == ["core", "schedule", "add", f"{message[3]}-say", "in 4m",
                          "--title", "Erinnerung: Kuchen aus dem Ofen", "--by", "marge",
                          "--for", "marge", "--", "ai", "say", "--language", "de",
                          "Erinnerung: Kuchen aus dem Ofen"]

    async def test_a_spoken_reminder_for_someone_else_names_them(self, agent, model_server,
                                                               stack_api):
        _reminding(agent, stack_api)
        model_server.calls(("stack", {"command":
                                      'remind at 2026-10-27 17:00 "Bring out the trash" --for bart'})) \
            .answers("Done.")

        await agent.hears("marge", "Remind Bart on Tuesday at 17:00 to bring out the trash",
                          language="en")

        message, spoken = stack_api.lines
        assert spoken == ["core", "schedule", "add", f"{message[3]}-say", "at 2026-10-27 17:00",
                          "--title", "Reminder for Bart: Bring out the trash", "--by", "marge",
                          "--for", "bart", "--", "ai", "say", "--language", "en",
                          "Reminder for Bart: Bring out the trash"]

    async def test_a_profile_can_keep_reminders_out_of_the_house(self, agent, model_server,
                                                                 stack_api):
        _reminding(agent, stack_api, speak=False)
        model_server.calls(("stack", {"command": 'remind in 4m "Get the cake out"'})) \
            .answers("Will do.")

        await agent.hears("marge", "Remind me in 4 minutes about the cake", language="en")

        [message] = stack_api.lines
        assert message[message.index("--") + 1:][:2] == ["messages", "send"]

    async def test_removing_a_reminder_removes_its_spoken_entry_too(self, agent, model_server,
                                                                   stack_api):
        _reminding(agent, stack_api)
        model_server.calls(("stack", {"command": "remind remove remind-marge-ab12cd"})) \
            .answers("Removed.")

        await agent.hears("marge", "Forget the reminder about the cake", language="en")

        assert stack_api.lines == [["core", "schedule", "remove", "remind-marge-ab12cd"],
                                   ["core", "schedule", "remove", "remind-marge-ab12cd-say"]]

    async def test_a_reminder_without_its_time_tells_the_model_how_to_say_it(self, agent,
                                                                           model_server,
                                                                           stack_api):
        _reminding(agent, stack_api)
        model_server.calls(("stack", {"command": 'remind tomorrow "Buy milk"'})).answers("When?")

        await agent.hears("marge", "Remind me tomorrow to buy milk")

        assert stack_api.lines == []
        result = model_server.requests[1]["messages"][-1]["content"]
        assert "in 10m" in result and "at YYYY-MM-DD HH:MM" in result


# ── Photos ────────────────────────────────────────────────────────────────

def _photo(width: int = 4032, height: int = 3024) -> bytes:
    """A picture the size a phone takes one."""
    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 180, 120)).save(out, format="PNG")
    return out.getvalue()


def _sent(data_url: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])))


class TestAPhotoIsSeenWithItsWords:
    """A photo goes to the model with the words that came with it: an
    `image_url` block before the text. It
    stays in the room's conversation. A later question about it then still
    has it to look at. The engine's cache keeps the history as sent."""

    async def test_the_photo_reaches_the_model_before_the_words(self, agent, model_server):
        model_server.answers("Milk, eggs and bread.")

        await agent.hears("marge", "Stacky, what is on this list?",
                          photos=(images.as_data_url(_photo()),))

        content = model_server.requests[0]["messages"][-1]["content"]
        assert content[0]["type"] == "image_url"
        assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert content[-1]["type"] == "text" and "what is on this list?" in content[-1]["text"]

    async def test_the_photo_is_still_there_for_a_question_about_it(self, agent, model_server):
        model_server.answers("Milk, eggs and bread.").answers("Bread.")
        photo = images.as_data_url(_photo())

        await agent.hears("marge", "Stacky, what is on this list?", photos=(photo,))
        await agent.hears("marge", "Stacky, and the last item?")

        first = next(m for m in model_server.requests[1]["messages"] if m["role"] == "user")
        assert first["content"][0]["image_url"]["url"] == photo

    def test_a_phone_photo_is_sent_at_most_1280_pixels_on_its_long_side(self):
        sent = _sent(images.as_data_url(_photo()))
        assert max(sent.size) == 1280 and sent.format == "JPEG"

    def test_a_small_picture_is_not_blown_up(self):
        assert _sent(images.as_data_url(_photo(640, 480))).size == (640, 480)

    def test_a_photo_is_kept_in_pis_format_and_read_back(self, tmp_path):
        photo = images.as_data_url(_photo(800, 600))
        talk = Conversation.open(tmp_path, "!kitchen:home", "famstack")
        talk.say("Marge", "Stacky, what is on this list?", images=(photo,))

        [said] = [e["message"] for e in _entries(tmp_path) if e["type"] == "message"]
        assert said["content"][0]["type"] == "image"
        assert said["content"][0]["mimeType"] == "image/jpeg"
        assert Conversation.open(tmp_path, "!kitchen:home", "famstack").messages == talk.messages

    def test_a_photo_counts_as_a_picture_not_as_its_bytes(self, tmp_path):
        """Counted by its base64, one photo would be tens of thousands of
        tokens and the room's history would be compacted at once."""
        talk = Conversation.open(tmp_path, "!kitchen:home", "famstack")
        talk.say("Marge", "Stacky, what is on this list?", images=(images.as_data_url(_photo()),))
        assert talk.tokens() < 3000

