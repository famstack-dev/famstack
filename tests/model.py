"""The model at its boundary, for any test instance: the chat completions API.

A command that asks the model reaches it over HTTP. A test stands it in on a
pytest-httpserver and names its `url` where the instance's commands look for
the model. For memory that is `running_memory(model=...)`, and for an
extension `stack.uses_model(...)`:

    model = Model(httpserver)
    model.answers({"title": "Tent for four"}, "A plain sentence.")
    ...
    assert "tent" in model.requests[-1][-1]["content"]

A request that asks for a stream (`"stream": true`) is answered as a server
streams it: server-sent events, one word per chunk. A client that stops
reading early has then read only part of the answer.

A model that calls tools answers with `Calls`:

    model.answers(Calls(("search", {"query": "notice"})), {"found": True, ...})

It is the model, not a mock of the client: the real `stack.ai.client`
sends the request and reads the answer.
"""

from __future__ import annotations

import json
from collections.abc import Callable


class Calls(tuple):
    """An answer that calls tools: each one its name and its arguments.

        Calls(("search", {"query": "notice"}), ("read_pages", {"first": 6}))

    Arguments given as text are sent as they are, as a model that writes broken JSON sends them.
    """

    def __new__(cls, *calls: tuple[str, dict | str]):
        return super().__new__(cls, calls)

    def as_message(self) -> dict:
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": f"call-{n}", "type": "function", "function": {
                "name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
            for n, (name, args) in enumerate(self)]}


class Model:
    """The model at its boundary: the chat completions API on a
    pytest-httpserver, as the bot runner's commands reach it at `url`.

    It answers what a test gives (`answers`), in order, and the last one
    again after that: a dict as its JSON, a string as it is. Or it answers
    what `answering` makes of each request. It keeps every request's
    messages (`requests`), the newest last. With `usage` set (`{}`
    included), every answer carries it as the response's `usage` block, as
    a server that counts tokens sends it; with None, the answer has none.
    A streamed answer sends it in its last chunk when the request asks for
    it (`stream_options.include_usage`). The settings each request sent
    (everything but its messages) are in `settings`, the newest last.
    `refuses(status)` makes every request fail with that HTTP status, as a
    server refuses a prompt over its context (400).

    A card's correction asks in two steps (`stack.filing.correction.split`).
    A test gives it one answer in the shape of the card after it: the
    fields it changes, and ``clean`` for the new text. `as_correction`
    turns that answer into what each step answers.
    """

    def __init__(self, httpserver):
        from werkzeug.wrappers import Response

        self.url = httpserver.url_for("/v1")
        self.requests: list[list[dict]] = []
        self.settings: list[dict] = []
        self._answers: list[dict | str | Calls] = [{}]
        self._from = 0
        self._by: Callable[[list[dict]], str | Calls] | None = None
        self.usage: dict | None = None
        self._status: int | None = None
        self._refusals: int | None = None

        def complete(request):
            body = json.loads(request.data)
            messages = body.pop("messages")
            self.requests.append(messages)
            self.settings.append(body)
            if self._status is not None and self._refusals != 0:
                self._refusals = None if self._refusals is None else self._refusals - 1
                return Response(json.dumps({"error": {"message": "refused", "type": "invalid_request_error"}}),
                                status=self._status, content_type="application/json")
            if self._by is not None:
                content = self._by(messages)
            else:
                answer = self._answers[min(len(self.requests) - self._from, len(self._answers)) - 1]
                answer = as_correction(messages, answer)
                content = answer if isinstance(answer, (str, Calls)) else json.dumps(answer)
            if body.get("stream"):
                usage = self.usage if (body.get("stream_options") or {}).get("include_usage") else None
                return Response(_events(content, usage), content_type="text/event-stream")
            message = content.as_message() if isinstance(content, Calls) else {
                "role": "assistant", "content": content}
            return Response(json.dumps({
                "id": "c1", "object": "chat.completion", "created": 0, "model": "stand-in",
                "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
                **({"usage": self.usage} if self.usage is not None else {}),
            }), content_type="application/json")

        httpserver.expect_request("/v1/chat/completions", method="POST").respond_with_handler(complete)

    def answers(self, *answers: dict | str | Calls) -> None:
        """What the next requests are answered, in order."""
        self._answers, self._from, self._by = list(answers), len(self.requests), None

    def answering(self, by: Callable[[list[dict]], str | Calls]) -> None:
        """Every request from now on is answered `by(messages)`, as the
        model's text: one stand-in for many kinds of request."""
        self._by = by

    def refuses(self, status: int, *, times: int | None = None) -> None:
        """Every next request fails with HTTP `status`, or only the next `times`.

        200 is a failure too: a server that has begun to answer can only
        put the error in the body.
        """
        self._status, self._refusals = status, times


# The first words of each correction step's system prompt.
_EXTRACT = "You extract ONLY the explicit changes"
_REWRITE = "You update a family card's text"


def as_correction(messages: list[dict], answer: dict | str | Calls) -> dict | str | Calls:
    """`answer` as the correction step of `messages` answers it.

    The first step answers the fields, and a wrong fact when ``clean`` is
    given. The rewrite answers ``clean`` as the text. Any other request,
    and a string answer, gets `answer` as it is.

        as_correction(extract, {"title": "Trip", "clean": "Friday."})
        # {'title': 'Trip', 'content_fact_wrong': True}
    """
    system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
    if isinstance(answer, (str, Calls)) or not system.startswith((_EXTRACT, _REWRITE)):
        return answer
    if system.startswith(_REWRITE):
        return {"text": answer.get("clean") or ""}
    changes = {k: v for k, v in answer.items() if k != "clean"}
    return whole_changes({**changes, "content_fact_wrong": True} if answer.get("clean")
                         else changes or {"persons": {}})


def whole_changes(named: dict) -> dict:
    """A step 1 answer that holds every key of the schema: `named`, and an
    empty value for each key it leaves out.

    A real model answers the whole schema, and the bot reads only a whole
    answer. A stand-in names only what a test is about. A plain list of
    people or tags adds them, and a list change without ``remove`` removes
    nothing. An empty `named` stays empty, because a test gives `{}` for
    an answer the model broke.

        whole_changes({"title": "Trip", "persons": ["Lisa"]})
        # {'persons': {'add': ['Lisa'], 'remove': []}, 'title': 'Trip', 'date': None, ...}
    """
    def change(value) -> dict:
        if isinstance(value, list):
            return {"add": value, "remove": []}
        value = value or {}
        return {"add": list(value.get("add") or []), "remove": list(value.get("remove") or [])}

    if not named:
        return {}
    return {**named,
            "persons": change(named.get("persons")), "tags": change(named.get("tags")),
            "title": named.get("title"), "date": named.get("date"),
            "content_fact_wrong": bool(named.get("content_fact_wrong")),
            "fact_changes": list(named.get("fact_changes") or [])}


def _events(content: str, usage: dict | None):
    """`content` as a streamed chat completion: one chunk per word, then
    the finish, then `usage` when given, then the end marker."""
    def chunk(choices: list, **more) -> str:
        return "data: " + json.dumps({"id": "c1", "object": "chat.completion.chunk", "created": 0,
                                      "model": "stand-in", "choices": choices, **more}) + "\n\n"

    for word in content.split(" "):
        yield chunk([{"index": 0, "delta": {"content": word + " "}, "finish_reason": None}])
    yield chunk([{"index": 0, "delta": {}, "finish_reason": "stop"}])
    if usage is not None:
        yield chunk([], usage=usage)
    yield "data: [DONE]\n\n"
