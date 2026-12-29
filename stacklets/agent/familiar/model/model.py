"""One model call: Chat Completions with tools, sent so the cache survives.

The loop asks the model through this module, and nothing else talks to
the local AI engine:

    model = Model(AsyncOpenAI(base_url=url, api_key=key), "Qwen3.6-35B-A3B")
    reply = await model.reply(messages, tools)        # nobody watches
    async for event in model.stream(messages, tools):  # times the first token
        if isinstance(event, TextDelta):
            speak(event.text)                         # the whole answer, once
        else:
            messages.append(event.reply.message)
    usage = (await model.probe(messages, tools)).usage  # measure, warm the cache

Everything that depends on the model family comes from its profile
(`model_profiles.py`): window, output limit, sampling, how thinking is
switched. Because of that, the loop never names a model.

An assistant message goes back into the history exactly as the server sent
it. Its arguments stay the raw string. Because of that, replaying it
renders the same bytes.
That keeps the engine's prefix cache: a history that renders differently
the next turn is read again from the first changed token.

Four ways to call, each optimised for its caller:

- `reply()`: one request, the whole reply back. For steps nobody watches.
- `stream()`: one streamed request, as events: a `TextDelta` with the
  answer, then one `Done` with the complete reply. Its `Done` also says how
  long the engine took to the first token (prefill) and in total (prefill
  plus writing).
- `probe()`: reads the prompt and writes one token. For calibration and
  for warming a room's prompt in the engine's cache.
- `word()`: one word back, without thinking. For a question of the runtime
  about a text, with a short prompt of its own.

The engine can send the model's reasoning as normal text, ended by a closing
`</think>` or `</thinking>` tag without an opening one. `Reply.text` is only
the text after the last such tag (`answer_in`). Until the tag arrives, the
reasoning looks like an answer. For that reason, `stream()` gives no text
before the reply is complete.

The text can also hold the model's own markup or a piece of the prompt.
`answer_in` keeps both out of `Reply.text`. The message for the history
keeps them, as it keeps the reasoning.

Worked example: Bart writes "Put milk on the groceries list". The test machine's
Qwen3.6-35B-A3B on oMLX streams no text and one tool call, `stack` with
`{"command": "memory list add groceries Milk"}`. The stream ends with
`Done`. Its reply has `finish` "tool_calls" and the parsed call.

Its `Usage` says, for example: 5,212 prompt tokens, 4,096 of them from the
cache. The first token came after 640 ms, the whole reply after 1,310 ms.

Debt: `word()` gives "" for a model that thinks and has no profile, because its
thinking uses up the tokens. The claim check then finds no claim. Trigger: a
family runs such a model. Give it a profile in `model_profiles.py`.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace

from openai import APIError

from .model_profiles import ModelProfile, profile_for

__all__ = ["PROBE_CALL_TOKENS", "Done", "Event", "Model", "Reply", "TextDelta", "ToolCall",
           "Usage", "answer_in"]

# Room for the one word of `Model.word`.
_WORD_TOKENS = 4
# Room for a whole tool call, when a probe's one token opened one (28 tokens on the test machine).
PROBE_CALL_TOKENS = 96


@dataclass(frozen=True)
class ToolCall:
    """A call the model asked for. `arguments` is None when they did not parse.

        ToolCall(id="call_1", name="stack",
                 raw_arguments='{"command": "memory list show groceries"}',
                 arguments={"command": "memory list show groceries"})
    """

    id: str
    name: str
    raw_arguments: str
    arguments: dict | None


@dataclass(frozen=True)
class Usage:
    """A call's tokens and times. A time is None when the call did not measure
    it: a plain reply has no first token to time, a probe times nothing.

        Usage(prompt_tokens=5212, cached_tokens=4096, completion_tokens=31,
              first_token_ms=640, total_ms=1310)   # a streamed reply on the test machine
    """

    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    first_token_ms: int | None = None
    total_ms: int | None = None


@dataclass(frozen=True)
class Reply:
    """What the model answered, and the message that records it.

    `text` is the answer without any reasoning or markup. `message` is the
    assistant message to append to the history, as the server sent it. It
    keeps both. `finish` is the server's finish reason.

    >>> reply = Reply(text="Milk is on the groceries list.", tool_calls=(),
    ...               finish="stop", usage=Usage(), message={})
    >>> reply.cut_off
    False
    """

    text: str
    tool_calls: tuple[ToolCall, ...]
    finish: str
    usage: Usage
    message: dict = field(repr=False)

    @property
    def cut_off(self) -> bool:
        """The output hit the token limit. Its tool calls may then be truncated."""
        return self.finish == "length"

    @property
    def without_answer(self) -> bool:
        """The server sent text, but no answer and no tool call in it."""
        return not self.text and not self.tool_calls and bool(self.message.get("content", "").strip())


class Model:
    """The family's model behind an OpenAI-compatible endpoint.

    `client` is an `openai.AsyncOpenAI`. `model` is the id the server serves.
    The profile is looked up from the id unless one is given.

        model = Model(AsyncOpenAI(base_url=url, api_key=key), "Qwen3.6-35B-A3B")
        reply = await model.reply(messages, tools)
    """

    def __init__(self, client, model: str, *, profile: ModelProfile | None = None):
        self._client = client
        self.model = model
        self.profile = profile or profile_for(model)

    async def reply(self, messages: list[dict], tools: list[dict], *,
                    max_tokens: int | None = None) -> Reply:
        """The whole reply, from one request. `max_tokens` caps it below the profile's limit."""
        started = time.monotonic()
        request = self._request(messages, tools)
        if max_tokens:
            request["max_tokens"] = max_tokens
        response = await self._client.chat.completions.create(**request, stream=False)
        total = int((time.monotonic() - started) * 1000)
        message = response.choices[0].message
        calls = [{"id": c.id, "name": c.function.name, "arguments": c.function.arguments or ""}
                 for c in (message.tool_calls or [])]
        return _assemble(message.content or "", calls, response.choices[0].finish_reason or "",
                         getattr(response, "usage", None), first_ms=None, total_ms=total)

    async def stream(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[Event]:
        """A `TextDelta` with the answer, if there is one, then one `Done`.

        The answer comes once the reply is complete, because any earlier text
        can still turn out to be reasoning."""
        started = time.monotonic()
        stream = await self._client.chat.completions.create(
            **self._request(messages, tools), stream=True,
            stream_options={"include_usage": True})
        text, calls, finish, usage, first = [], {}, "", None, 0.0
        async for chunk in stream:
            if getattr(chunk, "usage", None):
                usage = chunk.usage
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if (delta.content or delta.tool_calls) and not first:
                first = time.monotonic()
            if delta.content:
                text.append(delta.content)
            for part in delta.tool_calls or []:
                call = calls.setdefault(part.index, {"id": "", "name": "", "arguments": ""})
                call["id"] = part.id or call["id"]
                if part.function:
                    call["name"] += part.function.name or ""
                    call["arguments"] += part.function.arguments or ""
            finish = choice.finish_reason or finish
        ended = time.monotonic()
        reply = _assemble("".join(text), [calls[k] for k in sorted(calls)], finish, usage,
                          first_ms=int((first - started) * 1000) if first else None,
                          total_ms=int((ended - started) * 1000))
        if reply.text:
            yield TextDelta(reply.text)
        yield Done(reply)

    async def probe(self, messages: list[dict], tools: list[dict]) -> Reply:
        """A request that reads the prompt and writes one token: for measuring
        the prompt and warming the engine's cache.

        When that one token opens a tool call, oMLX answers "500
        incomplete_tool_call" and says nothing about the prompt. The probe
        then asks again with room for the whole call. The probe does not use `tool_choice:
        "none"`, because oMLX then leaves the tools out of the prompt (28
        prompt tokens instead of 283). It would measure another prompt.

        oMLX can answer the open tool call as an error status. With a long
        history (17k tokens), it answers status 200 instead. Then the error
        is in the body, and there are no choices.
        """
        request = self._request(messages, tools)
        try:
            response = await self._client.chat.completions.create(
                **{**request, "max_tokens": 1}, stream=False)
            opened_call = _error_code(response) == "incomplete_tool_call"
        except APIError as e:
            if e.code != "incomplete_tool_call":
                raise
            opened_call = True
        if opened_call:
            response = await self._client.chat.completions.create(
                **{**request, "max_tokens": PROBE_CALL_TOKENS}, stream=False)
        if not getattr(response, "choices", None):
            raise RuntimeError(f"the model server answered no choices: {_error_code(response)}")
        return _assemble("", [], response.choices[0].finish_reason or "",
                         getattr(response, "usage", None), first_ms=None, total_ms=None)

    async def word(self, messages: list[dict]) -> str:
        """The one word the model answers `messages` with, in lowercase without marks.

        The model does not think, because the thinking would use up the few
        tokens there are. The same question gets the same word (temperature 0).

            await model.word([{"role": "system", "content": "Reply with yes or no."}, ...])   # "yes"
        """
        _, extra = replace(self.profile, sampling_params={}, thinking_budget=0).request_fields()
        response = await self._client.chat.completions.create(
            model=self.model, messages=messages, max_tokens=_WORD_TOKENS, temperature=0,
            extra_body=extra or None, stream=False)
        return (response.choices[0].message.content or "").strip().strip(".*\"'").lower()

    def _request(self, messages: list[dict], tools: list[dict]) -> dict:
        """The request's fields; a request without tools has no `tools` key at all."""
        standard, extra = self.profile.request_fields()
        return {"model": self.model, "messages": messages, **({"tools": tools} if tools else {}),
                "max_tokens": self.profile.max_tokens, "extra_body": extra or None, **standard}


@dataclass(frozen=True)
class TextDelta:
    """Text of the answer, never of the reasoning.

        TextDelta("Milk is on the list.")   # then Done
    """

    text: str


@dataclass(frozen=True)
class Done:
    """The complete reply, as the last event of a stream.

    It carries the whole `Reply`:

        Done(Reply(text="Milk is on the list.", tool_calls=(), finish="stop",
                   usage=Usage(prompt_tokens=5240, first_token_ms=610, total_ms=1180),
                   message={"role": "assistant", "content": "Milk is on the list."}))
    """

    reply: Reply


Event = TextDelta | Done


# ── Assembling a reply ──

# The tags Qwen3.6 closes its reasoning with. The opening tag is often missing.
_REASONING_END = re.compile(r"</think(?:ing)?>")

# The chat template's tokens. A model that writes one has ended its answer.
# The text after it is a made-up next turn.
_TEMPLATE_TOKEN = re.compile(r"<\|(?:endoftext|im_start|im_end)\|>")

# A tool block with no call in it. The text around it is still an answer.
_EMPTY_TOOL_CODE = re.compile(r"<tool_code>\s*</tool_code>")

# A call written as text, or the prompt's own context block. The text around
# such a mark is no answer: it can claim a change that never ran.
_NOT_AN_ANSWER = re.compile(r"</?(?:tool_code|context)>")


def answer_in(content: str) -> str:
    """The answer in the server's text, without reasoning, markup or prompt.

    The answer ends at the first token of the chat template. It starts after
    the last closing reasoning tag before that token. An empty tool block is
    left out. A text that holds a written call or a tag of the context block
    has no answer, and "" comes back.

    The one rule for what of the server's text is the answer. Code that reads
    a stored assistant message uses it too, because the history keeps the
    text as sent.

    >>> answer_in("Homer asks about milk.\\n</think>\\n\\nMilk is on the list.<|im_end|>")
    'Milk is on the list.'
    >>> answer_in("<tool_code>print(remind(text='Milk'))</tool_code> The reminder is set.")
    ''
    """
    before_token = _TEMPLATE_TOKEN.split(content)[0]
    answer = _EMPTY_TOOL_CODE.sub("", _REASONING_END.split(before_token)[-1])
    return "" if _NOT_AN_ANSWER.search(answer) else answer.strip()


def _assemble(text: str, calls: list[dict], finish: str, usage, *, first_ms: int | None,
              total_ms: int | None) -> Reply:
    """The `Reply` for what the server sent, with the message that records it
    byte for byte: the text as written, each call's arguments as the raw string."""
    parsed = tuple(_parse_call(c["id"], c["name"], c["arguments"]) for c in calls)
    recorded: dict = {"role": "assistant", "content": text}
    if parsed:
        recorded["tool_calls"] = [
            {"id": c.id, "type": "function",
             "function": {"name": c.name, "arguments": c.raw_arguments}}
            for c in parsed
        ]
    details = getattr(usage, "prompt_tokens_details", None) if usage else None
    return Reply(
        text=answer_in(text), tool_calls=parsed, finish=finish,
        usage=Usage(prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                    cached_tokens=(getattr(details, "cached_tokens", 0) or 0) if details else 0,
                    completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                    first_token_ms=first_ms, total_ms=total_ms),
        message=recorded,
    )


def _parse_call(call_id: str, name: str, raw: str) -> ToolCall:
    """The call with its arguments parsed: None when they are not a JSON object."""
    try:
        parsed = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        parsed = None
    if parsed is not None and not isinstance(parsed, dict):
        parsed = None
    return ToolCall(id=call_id, name=name, raw_arguments=raw, arguments=parsed)


# ── Errors in a body ──


def _error_code(response) -> str:
    """The `code` of an error a server sent in a body with status 200, else ""."""
    error = getattr(response, "error", None)
    return (error.get("code") or "") if isinstance(error, dict) else ""
