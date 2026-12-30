"""Content-routed OpenAI stub for the integration rig.

The archivist talks to any OpenAI-compatible endpoint (oMLX, Ollama, or
real OpenAI). In tests we point it at a pytest-httpserver and queue
responses per CALL KIND, not per arrival order. A dispatcher reads the
prompt of each incoming request and routes it:

    classify    "Classify this document..." (documents room)
                "Summarize and tag this content..." (captures)
    reformat    "Reformat this OCR-scanned document..."
    correct     "You extract ONLY the explicit changes..." (step 1 of a
                correction: what a reply to a filed card changes)
    retext      "You update a family card's text..." (step 3 of a
                correction: the text with a wrong fact fixed)
    rewrite     "You extract search keywords from a question..."
    synthesize  "You are answering a family member's question..."
    read        "You answer questions about one document..." (a question to
                a filed document, `stack memory source ask`)
    agent       "# Stacky" (the family agent's system prompt)

Ordered expectations do not work here, because they match URL and method
only. Any LLM call then takes the next queued response. When a pipeline
gains a call, that call takes the response meant for another one.
The bot then fails open, and the test waits out its 60s poll before it
fails with an unrelated message.

With content routing, no call takes another call's response. A call with no
queued response is recorded. The polling helpers report it at once through
`raise_if_unexpected()`, and the `openai` fixture reports it at teardown.

The vision capability probe ("Reply with the single word 'ok'.") is
answered inline and consumes no stub. Whether it is sent depends on the
on-disk capability cache, and a test must not have to know that.
The agent's cache probes (one token of output) are answered the same way,
because the agent sends them on its own when it starts.

The agent's answers have its own form: a stream when the request asks for
one, and tool calls next to text. `agent_requests` keeps what it sent.

The route prefixes are single-sourced from the prompt builders in
stacklets/docs/bot/pipeline.py, and the agent's from
stacklets/agent/profiles/stacky/AGENTS.md. When a prompt's opening line
changes, update its prefix here. Until then, the stub reports the call as
unroutable.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections import deque

from pytest_httpserver import HTTPServer
from werkzeug.wrappers import Request, Response

_VISION_PROBE_MARKER = "Reply with the single word 'ok'."

# (kind, prompt prefix): see module docstring for the source of truth.
_ROUTES: tuple[tuple[str, str], ...] = (
    ("classify", "Summarize and tag this content for a personal knowledge vault"),
    # A note's capture: its clean pass, or tagging alone (pipeline.py, the
    # same classification answer: title, tags, persons, and `clean`).
    ("classify", "Clean up and tag this note for a personal knowledge vault"),
    ("classify", "Tag this note for a personal knowledge vault"),
    ("classify", "Classify this document."),
    ("reformat", "Reformat this OCR-scanned document"),
    # A correction of a card, in the steps of
    # lib/stack/filing/correction/split.py.
    ("correct", "You extract ONLY the explicit changes"),
    ("retext", "You update a family card's text"),
    ("rewrite", "You extract search keywords from a question"),
    ("synthesize", "You are answering a family member's question"),
    ("read", "You answer questions about one document"),
    ("agent", "# Stacky"),
)

_KINDS = ("classify", "reformat", "correct", "retext", "rewrite", "synthesize", "read", "agent")

# The agent's cache probes ask for this much output. A turn asks for more.
_PROBE_MAX_TOKENS = 1

# The longest that `agent_says_later` holds an answer. The limit is there
# because the server answers one request at a time, and a test that failed
# would block it for the next ones.
_HOLD_SECONDS = 60.0


def _chat_completion(content: str, model: str = "test-model") -> dict:
    """OpenAI chat.completion response envelope around a text answer."""
    return _completion({"role": "assistant", "content": content}, model)


def _completion(message: dict, model: str) -> dict:
    """OpenAI chat.completion response envelope around `message`."""
    return {
        "id": "cmpl-test",
        "object": "chat.completion",
        "model": model,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": _finish_reason(message),
        }],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def _finish_reason(message: dict) -> str:
    return "tool_calls" if message.get("tool_calls") else "stop"


def _agent_response(body: dict, message: dict) -> Response:
    """`message` as the agent asked for it: streamed, or as one JSON body."""
    model = body.get("model", "")
    if body.get("stream"):
        return Response(_sse(message, model), content_type="text/event-stream")
    return Response(json.dumps(_completion(message, model)), content_type="application/json")


def _sse(message: dict, model: str) -> str:
    """`message` as an OpenAI stream: the text, each tool call, the finish,
    the usage. Text and arguments come in two pieces, because a real server
    splits them and the agent has to join them."""
    def chunk(**fields) -> str:
        return "data: " + json.dumps({
            "id": "cmpl-test", "object": "chat.completion.chunk", "created": 0,
            "model": model, **fields}) + "\n\n"

    def delta(delta: dict, finish_reason: str | None = None) -> str:
        return chunk(choices=[{"index": 0, "delta": delta, "finish_reason": finish_reason}])

    chunks = [delta({"role": "assistant"})]
    chunks += [delta({"content": piece}) for piece in _halves(message["content"])]
    for index, call in enumerate(message.get("tool_calls", [])):
        name, arguments = call["function"]["name"], call["function"]["arguments"]
        chunks.append(delta({"tool_calls": [{
            "index": index, "id": call["id"], "type": "function",
            "function": {"name": name, "arguments": ""}}]}))
        chunks += [delta({"tool_calls": [{"index": index, "function": {"arguments": piece}}]})
                   for piece in _halves(arguments)]
    chunks.append(delta({}, _finish_reason(message)))
    chunks.append(chunk(choices=[], usage={
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}))
    return "".join(chunks) + "data: [DONE]\n\n"


def _halves(text: str) -> list[str]:
    """`text` in two pieces, without the empty ones."""
    middle = len(text) // 2
    return [piece for piece in (text[:middle], text[middle:]) if piece]


def _prompt_of(body: dict) -> str:
    """Text of the first user message — plain string or multimodal parts."""
    msgs = body.get("messages") or []
    content = (msgs[0] or {}).get("content", "") if msgs else ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                return part.get("text") or ""
    return ""


def _route(prompt: str) -> str | None:
    head = prompt.lstrip()
    for kind, prefix in _ROUTES:
        if head.startswith(prefix):
            return kind
    return None


class OpenAIStub:
    """Per-test stub state: one response queue per call kind.

    Queue responses with `classify()` / `reformat()` / `correct()` / `rewrite()` /
    `synthesize()` / `agent_says()` / `agent_calls()` before the bot action that triggers them. Polling
    helpers call `raise_if_unexpected()` each tick so a wrong call
    count fails the test in seconds, not after a 60s wait. The
    `openai` fixture calls `assert_done()` at teardown. A stub that was
    never consumed fails the test too.
    """

    def __init__(self, server: HTTPServer):
        self._server = server
        self._lock = threading.Lock()
        # Text for every kind but `agent`. That one queues a whole message, and
        # the event it waits for or None.
        self._queues: dict[str, deque] = {k: deque() for k in _KINDS}
        self._unavailable = False
        self.errors: list[str] = []
        # The bodies of the agent's turn requests, in order. Its cache probes are not here.
        self.agent_requests: list[dict] = []
        server.expect_request(
            "/v1/chat/completions", method="POST",
        ).respond_with_handler(self._dispatch)

    def url_for(self, suffix: str) -> str:
        return self._server.url_for(suffix)

    # ── dispatcher (runs on the httpserver thread) ──────────────────────

    def _dispatch(self, request: Request) -> Response:
        if self._unavailable:
            return Response("service unavailable", status=503)
        try:
            body = json.loads(request.get_data(as_text=True) or "{}")
        except ValueError:
            body = {}
        prompt = _prompt_of(body)
        kind = _route(prompt)
        cache_probe = kind == "agent" and body.get("max_tokens") == _PROBE_MAX_TOKENS
        if cache_probe or prompt.lstrip().startswith(_VISION_PROBE_MARKER):
            return Response(
                json.dumps(_chat_completion("ok")),
                content_type="application/json",
            )
        head = " ".join(prompt.split())[:120]
        with self._lock:
            if kind == "agent":
                self.agent_requests.append(body)
            if kind is None:
                self.errors.append(f"unroutable LLM call: {head!r}")
                return Response("openai stub: no route for prompt", status=500)
            queue = self._queues[kind]
            if not queue:
                self.errors.append(
                    f"unexpected {kind} call (no stub queued): {head!r}"
                )
                return Response(f"openai stub: {kind} queue empty", status=500)
            content = queue.popleft()
        if kind == "agent":
            message, release = content
            if release:
                release.wait(_HOLD_SECONDS)
            return _agent_response(body, message)
        return Response(
            json.dumps(_chat_completion(content)),
            content_type="application/json",
        )

    # ── queueing ─────────────────────────────────────────────────────────

    def classify(self, payload: dict) -> None:
        """Queue one classification — `payload` is JSON-encoded into the
        message content; the bot parses keys like `title`, `tags`."""
        self._queues["classify"].append(json.dumps(payload))

    def reformat(self, markdown: str) -> None:
        """Queue one reformat pass — the bot uses `markdown` verbatim
        (subject to its own keep-most-of-the-input ratio guard)."""
        self._queues["reformat"].append(markdown)

    def correct(self, clean: str) -> None:
        """Queue one corrected note that changes its text and no field:
        step 1 says a fact in the text is wrong, step 3 answers `clean`.
        The bot checks it (`clean_words.kept_rebuilt`), so it keeps every
        name and number of the note that the correction does not replace."""
        self._queues["correct"].append(json.dumps(_whole({"content_fact_wrong": True})))
        self._queues["retext"].append(json.dumps({"text": clean}))

    def correct_fields(self, changes: dict) -> None:
        """Queue one step 1 answer that changes card fields only, for
        example `{"title": "..."}` or `{"persons": {"add": [], "remove": []}}`.
        The keys it leaves out are answered empty, because the bot reads
        only an answer that holds the whole schema."""
        self._queues["correct"].append(json.dumps(_whole(changes)))

    def rewrite(self, keywords: list[str]) -> None:
        """Queue one search-keyword rewrite: `{"keywords": [...]}`."""
        self._queues["rewrite"].append(json.dumps({"keywords": keywords}))

    def synthesize(self, text: str) -> None:
        """Queue one Q&A synthesis answer, returned verbatim."""
        self._queues["synthesize"].append(text)

    def reads(self, answer: str, *, page: int, quote: str) -> None:
        """Queue the answer to a question about a filed document, with one
        quote. The model answers at once and calls no tool to read first."""
        self._queues["read"].append(json.dumps(
            {"found": True, "answer": answer, "citations": [{"page": page, "quote": quote}]}))

    def agent_says(self, text: str) -> None:
        """Queue one answer of the agent's model: `text`, which ends the turn."""
        self._queues["agent"].append(({"role": "assistant", "content": text}, None))

    def agent_says_later(self, text: str) -> threading.Event:
        """Queue `text` as `agent_says` does, but hold it back until the
        returned event is set:

            release = openai.agent_says_later("Milk.")
            await agent_room.homer_writes("What is on the list?")   # the turn is slow now
            release.set()

        Meanwhile the stub answers no other request."""
        release = threading.Event()
        self._queues["agent"].append(({"role": "assistant", "content": text}, release))
        return release

    def agent_calls(self, *calls: tuple[str, dict]) -> None:
        """Queue one reply of the agent's model that calls tools, each as
        (tool name, arguments). Queue what the model says next as well,
        because the agent runs the calls and asks again:

            openai.agent_calls(("stack", {"command": "memory list show"}))
            openai.agent_says("You have two lists.")
        """
        self._queues["agent"].append(({
            "role": "assistant", "content": "",
            "tool_calls": [{"id": f"call_{uuid.uuid4().hex[:8]}", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(arguments)}}
                           for name, arguments in calls]}, None))

    def set_unavailable(self) -> None:
        """Simulate an LLM outage — every call gets 503 from now on."""
        self._unavailable = True

    # ── fail fast / teardown ─────────────────────────────────────────────

    def raise_if_unexpected(self) -> None:
        """Abort immediately when the bot made a call we can't serve."""
        with self._lock:
            if self.errors:
                raise AssertionError(
                    "OpenAI stub got LLM calls it can't serve:\n  - "
                    + "\n  - ".join(self.errors)
                )

    def assert_done(self) -> None:
        """Teardown check: no unexpected calls, no unconsumed stubs."""
        self.raise_if_unexpected()
        leftovers = {k: len(q) for k, q in self._queues.items() if q}
        if leftovers:
            raise AssertionError(
                f"stubbed LLM responses never consumed: {leftovers} — "
                "the bot made fewer calls than the test queued"
            )


# ── Back-compat helpers (existing tests import these) ────────────────────

def stub_classify(stub: OpenAIStub, payload: dict) -> None:
    stub.classify(payload)


def stub_reformat(stub: OpenAIStub, markdown: str) -> None:
    stub.reformat(markdown)


def stub_unavailable(stub: OpenAIStub) -> None:
    stub.set_unavailable()


def _whole(named: dict) -> dict:
    """A step 1 answer with every key of the schema: `named`, the rest empty."""
    empty = {"persons": {"add": [], "remove": []}, "tags": {"add": [], "remove": []},
             "title": None, "date": None, "content_fact_wrong": False, "fact_changes": []}
    return {**empty, **named}
