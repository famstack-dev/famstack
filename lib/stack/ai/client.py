"""OpenAI-compatible AI capabilities for famstack stacklets.

Container-only: this module imports the `openai` SDK, so it is **not**
imported from `stack/__init__` or `stack.ai.__init__` — the host `./stack`
CLI stays stdlib. Any stacklet's container code uses it directly:

    from stack.ai.client import LLM, Transcriber
    llm = LLM.from_env(namespace="archivist-bot")
    text = await llm.complete("classifier", prompt, json_mode=True)
    window = await llm.context_window("classifier")   # tokens, or None

    transcriber = Transcriber.from_env(namespace="archivist-bot")
    transcript = await transcriber.transcribe(audio_bytes, filename="voice.ogg")

Both classes wrap `AsyncOpenAI`, which speaks to any provider serving the
OpenAI Audio + Chat APIs via `base_url`. They are deliberately separate
classes because chat and speech-to-text live behind different services
(``OPENAI_URL`` vs ``WHISPER_URL``) — folding them into one client would
force a single base URL onto two unrelated endpoints. They do share the
typed error hierarchy so callers can handle "AI is down" uniformly.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import openai
from loguru import logger
from openai import AsyncOpenAI

from stack.ai.context_window import reported_window
from stack.ai.models import resolve_model


# ── Errors ───────────────────────────────────────────────────────────────
#
# A small typed hierarchy so callers can distinguish "the LLM is down" from
# "the model isn't loaded" from "it timed out" — each maps to a different
# user-facing message and a different retry decision.

class LLMError(Exception):
    """Base for all LLM client errors."""


class LLMUnavailableError(LLMError):
    """Endpoint unreachable or misconfigured (down, wrong URL, bad key)."""


class LLMPromptTooLongError(LLMUnavailableError):
    """The server refused the prompt as longer than the model's context window.

    `prompt_tokens` and `context_window` are the server's own counts. A
    shorter prompt or a larger window helps; waiting for the server does not.

        except LLMPromptTooLongError as e:
            print(e.prompt_tokens, e.context_window)   # 130010 90000

    A subclass of `LLMUnavailableError`, because for the callers that catch
    only that error this is the same event: the model gave no answer, and they
    carry on without one. A caller with something better to say catches this
    error first.
    """

    def __init__(self, message: str, *, prompt_tokens: int, context_window: int) -> None:
        super().__init__(message)
        self.prompt_tokens = prompt_tokens
        self.context_window = context_window


class LLMModelNotFoundError(LLMError):
    """The configured model isn't loaded on the server."""


class LLMTimeoutError(LLMError):
    """Request timed out — a cold model start or a large input can cause it."""


class LLMRepeatingError(LLMError):
    """The answer began to repeat itself, and the call was stopped
    (`stop_on_repeat`). `chars` is how much of it had arrived."""

    def __init__(self, message: str, *, chars: int) -> None:
        super().__init__(message)
        self.chars = chars


# ── Vision-capability cache ────────────────────────────────────────────────
#
# Probing a new model for image support costs one round-trip; caching the
# answer to disk means we don't re-probe on every restart or pay it on every
# call. Keyed by model name, so swapping models is a clean slate.

@dataclass
class ModelCapabilities:
    """JSON-backed capability cache.

    ``path=None`` makes the cache in-memory only — useful for tests and
    one-shot CLI invocations that shouldn't leak state to disk.
    """
    path: "os.PathLike | None" = None

    def __post_init__(self) -> None:
        self._cache: dict[str, dict] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        import json
        from pathlib import Path
        p = Path(self.path) if self.path else None
        if p and p.exists():
            try:
                data = json.loads(p.read_text())
                if isinstance(data, dict):
                    self._cache = data
            except (json.JSONDecodeError, OSError):
                self._cache = {}
        self._loaded = True

    def _save(self) -> None:
        if not self.path:
            return
        import json
        from pathlib import Path
        p = Path(self.path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(self._cache, indent=2, sort_keys=True))
        tmp.replace(p)

    def supports_vision(self, model: str) -> "bool | None":
        """Tri-state: ``None`` not yet probed, else the cached answer."""
        self._load()
        entry = self._cache.get(model)
        if not entry or "vision" not in entry:
            return None
        return bool(entry["vision"])

    def record_vision(self, model: str, supported: bool) -> None:
        import datetime as dt
        self._load()
        entry = self._cache.setdefault(model, {})
        entry["vision"] = bool(supported)
        entry["probed_at"] = (
            dt.datetime.now(dt.timezone.utc)
            .replace(microsecond=0).isoformat().replace("+00:00", "Z")
        )
        self._save()


@dataclass(frozen=True)
class LLMImage:
    """One image to attach to a multimodal request: raw bytes + MIME type.

    Any object exposing ``.data`` and ``.mime`` works with `complete()` —
    this is just the convenient default.
    """
    data: bytes
    mime: str


# A 32×32 white PNG — small enough to be cheap on the wire, large enough
# to satisfy vision-tower patch-size requirements (14×14 / 16×16 ViTs).
# A 1×1 PNG triggers HTTP 500 in mlx_vlm because the image is smaller
# than one patch — that surfaced as "vision unsupported" in early probes.
_PROBE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAN0lE"
    "QVR4nO3RwQ0AMAjDwJT9d05HMB9+vgGCZF7bXJrT9XhgwR8gEyET"
    "IRMhEyETIRMhEyEThXzH8QM9OMM6fAAAAABJRU5ErkJggg=="
)

# The probe asks for one word. A success needs no complete answer, so a
# small cap costs nothing and keeps the server from sizing for its
# default output length.
_PROBE_MAX_TOKENS = 16

# Substrings text-only models emit when rejecting a multimodal request —
# used to tell "no vision" (cache it) from "transport flaked" (don't).
_NO_VISION_HINTS = (
    "image", "vision", "multimodal", "modality",
    "image_url", "unsupported content",
)


class LLM:
    """An OpenAI-compatible chat client scoped to one stacklet/bot.

    ``namespace`` is the role prefix: with ``namespace="archivist-bot"``,
    ``complete("classifier", ...)`` resolves the model for the role
    ``"archivist-bot/classifier"``. A role already containing "/" is used
    verbatim, so callers can reach across namespaces when needed.
    """

    def __init__(self, client: AsyncOpenAI, *, namespace: str | None = None,
                 capabilities: ModelCapabilities | None = None):
        self._client = client
        self.namespace = namespace
        # Default to in-memory; bots inject a disk-backed cache so the
        # vision probe survives container restarts.
        self.capabilities = capabilities or ModelCapabilities()

    @classmethod
    def from_env(cls, *, namespace: str | None = None,
                 capabilities: ModelCapabilities | None = None,
                 max_retries: int = 1) -> "LLM":
        """Build from OPENAI_URL / OPENAI_KEY in the environment, see :py:meth:`from_endpoint`."""
        return cls.from_endpoint(
            os.environ.get("OPENAI_URL", ""), os.environ.get("OPENAI_KEY", ""),
            namespace=namespace, capabilities=capabilities, max_retries=max_retries)

    @classmethod
    def from_endpoint(cls, url: str, key: str = "", *,
                      namespace: str | None = None,
                      capabilities: ModelCapabilities | None = None,
                      max_retries: int = 1) -> "LLM":
        """Build the client for the model server at ``url``, the `/v1` root.

        The one place a chat model client is built, so every caller waits
        and retries alike. A client built elsewhere gives up after the
        SDK's default of 600 s.

        ``max_retries=1`` is deliberate: the SDK retries connection/timeout
        errors, but a model that's still loading should surface as a
        timeout quickly rather than be masked by many retries.

        Refuses to build a client when ``url`` is empty: the SDK
        would silently fall back to ``api.openai.com``, which for a
        privacy-first family server is the wrong default to ever reach
        by accident. Callers must point at a configured endpoint.
        """
        url = url.rstrip("/")
        # The SDK appends /chat/completions to base_url; tolerate callers
        # who set the full endpoint instead of the /v1 root.
        if url.endswith("/chat/completions"):
            url = url[: -len("/chat/completions")]
        if not url:
            raise LLMUnavailableError(
                "No AI endpoint configured. Set up AI with './stack up ai'"
            )
        key = key or "not-needed"
        # This is a read timeout, and the call is not streamed, so it
        # covers the entire silent wait while the model reads a document
        # and generates an answer. Prefill alone, measured against local
        # oMLX (Qwen3.5-9B-MLX-4bit) on a dense 14-page PDF:
        #
        #     1,000 tokens ->   7.6s      15,000 tokens ->  58.4s
        #     3,000 tokens ->  20.4s      28,400 tokens -> 163.6s
        #     7,500 tokens ->  36.7s
        #
        # That machine had RAM to spare. A 16GB Mac running photos and
        # documents alongside is several times slower, so 120s and then
        # 300s were both cancelling healthy work partway through a big
        # scan and discarding every minute already spent on it. 900s
        # covers ~158K tokens here, past any context this serves, and
        # still bounds a genuinely dead endpoint.
        client = AsyncOpenAI(
            base_url=url, api_key=key, max_retries=max_retries,
            timeout=900.0,
        )
        return cls(client, namespace=namespace, capabilities=capabilities)

    def _full_role(self, role: str) -> str:
        if "/" in role or not self.namespace:
            return role
        return f"{self.namespace}/{role}"

    def model_for(self, role: str) -> str:
        """The model a call for `role` goes to, as `complete` resolves it."""
        return resolve_model(self._full_role(role))

    def request_key(self, role: str) -> tuple[str, ...]:
        """What decides a call for `role` besides its prompt and settings:
        the endpoint, the model and the request shape this client always
        sends (`REQUEST_SHAPE`).

        A caller that keeps answers (the wiki compile) compares it, so a
        switch to another AI server or model, or a change to the shape,
        asks again.
        """
        return (str(self._client.base_url), self.model_for(role), REQUEST_SHAPE)

    async def context_window(self, role: str) -> int | None:
        """How many prompt tokens the model for `role` accepts, as the AI
        server reports it now, or `None` when that is unknown.

        Asks the server on every call and keeps nothing, because the admin
        can change the limit at any time: a caller asks once per job and
        holds the number for that job. See `stack.ai.context_window`.
        """
        return await reported_window(self._client, self.model_for(role))

    async def complete(self, role: str, prompt: str, *,
                       images: "list | None" = None,
                       json_mode: bool = False,
                       model_override: str | None = None,
                       temperature: float | None = None,
                       max_tokens: int | None = None,
                       timeout: float | None = None,
                       stop_on_repeat: bool = False,
                       on_cost: "Callable[[CallCost], None] | None" = None) -> str:
        """Run a single chat completion and return the response text.

        ``role`` resolves to a concrete model via `resolve_model`. Pass
        ``images`` (objects with ``.data``/``.mime``) for a multimodal
        call, and ``json_mode=True`` to ask for a JSON object back.
        ``temperature`` pins sampling when output stability matters
        (the wiki generator regenerates pages and wants the same
        evidence to yield the same page); None keeps the server
        default. SDK errors are translated to the typed LLM errors
        above.

        ``max_tokens`` caps the generation. Set it whenever the size of
        a valid answer is known in advance. Without a cap, a model that
        enters a repetition loop generates until the client timeout,
        which on a local endpoint means the host is busy for that whole
        time. ``timeout`` overrides the client default for one call and
        should accompany a cap that is much smaller than the default
        budget allows for.

        ``stop_on_repeat=True`` streams the answer and stops the call as
        soon as it repeats itself (`repetition`), raising
        `LLMRepeatingError`. A loop then costs seconds instead of the
        whole cap. Off by default: only the wiki asks for it so far.

        ``on_cost`` receives what the call cost (`CallCost`), once, for an
        answer and for a call that failed. Nothing it does, nor building
        the record, can fail the call: an error there is logged and the
        answer returned. Without it, nothing more happens.
        """
        content = prompt if not images else _content_parts(prompt, images)
        return await self.converse(role, [{"role": "user", "content": content}],
                                   json_mode=json_mode, model_override=model_override,
                                   temperature=temperature, max_tokens=max_tokens,
                                   timeout=timeout, stop_on_repeat=stop_on_repeat,
                                   on_cost=on_cost)

    async def converse(self, role: str, messages: list[dict], *,
                       json_mode: bool = False,
                       model_override: str | None = None,
                       temperature: float | None = None,
                       max_tokens: int | None = None,
                       timeout: float | None = None,
                       stop_on_repeat: bool = False,
                       on_cost: "Callable[[CallCost], None] | None" = None) -> str:
        """A chat completion over `messages` (system, user and assistant
        turns), returning the response text; otherwise as `complete`.

        For a task that is a conversation rather than one prompt: a note's
        clean version rebuilt from the events after it
        (`stack.filing.correction.conversation`) starts from the model's own earlier answer.
        """
        model = model_override or self.model_for(role)

        kwargs: dict = {}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if temperature is not None:
            kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if timeout is not None:
            kwargs["timeout"] = timeout

        # The seconds include the SDK's retries (`max_retries`), not one attempt.
        started = time.monotonic()
        usage = finish_reason = error = completion_tokens = None
        try:
            if stop_on_repeat:
                text, finish_reason, usage = await self._streamed(model, messages, kwargs)
            else:
                resp = await self._create(model, messages, kwargs)
                usage = getattr(resp, "usage", None)
                choice = resp.choices[0]
                finish_reason = getattr(choice, "finish_reason", None)
                text = choice.message.content or ""
            # A capped call that stops on length rather than on a stop token
            # did not finish its answer. Every caller treats a truncated
            # reply as a failure of some kind, and without this line the only
            # evidence is a short answer that looks deliberate.
            if finish_reason == "length":
                logger.warning(
                    "[llm] {} hit the {}-token cap and was cut off; "
                    "the answer is incomplete",
                    model, kwargs.get("max_tokens", "default"),
                )
            return text
        except LLMRepeatingError as e:
            # A stopped stream has no usage block, and a chunk is not a
            # token (oMLX sends several per chunk), so the count is
            # estimated from the characters, as the prompt's is.
            finish_reason = REPEATING
            completion_tokens = e.chars // _ESTIMATE_CHARS_PER_TOKEN
            error = f"{type(e).__name__}: {e}"
            raise
        # Any failure is recorded, not only the translated ones: a reply
        # without `choices`, a malformed one, a cancelled call.
        except BaseException as e:
            error = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            raise
        finally:
            _report(on_cost, CallCost(
                estimated_tokens=_estimated_tokens(messages),
                seconds=round(time.monotonic() - started, 3),
                prompt_tokens=_count(usage, "prompt_tokens"),
                cached_tokens=_count(getattr(usage, "prompt_tokens_details", None),
                                     "cached_tokens"),
                completion_tokens=(completion_tokens if completion_tokens is not None
                                   else _count(usage, "completion_tokens")),
                finish_reason=finish_reason, max_tokens=max_tokens,
                temperature=temperature, error=error))

    async def _create(self, model: str, messages: list[dict], kwargs: dict):
        """The chat completion itself, SDK errors translated to the typed LLM errors."""
        with _translated(model):
            return await self._client.chat.completions.create(
                model=model,
                messages=messages,  # pyright: ignore[reportArgumentType]
                extra_body=_NO_THINKING,
                **kwargs,
            )

    async def _streamed(self, model: str, messages: list[dict],
                        kwargs: dict) -> tuple[str, str | None, object]:
        """The chat completion as a stream, read until it ends or repeats
        itself: its text, finish reason and usage block (None when the
        server sent none).

        The text is checked each time it has grown by
        `_REPEAT_CHECK_CHARS`. A repeating answer closes the stream, which
        ends the generation on the server, and raises `LLMRepeatingError`.
        """
        stream = await self._create(model, messages, {
            **kwargs, "stream": True, "stream_options": {"include_usage": True}})
        parts: list[str] = []
        size = checked = 0
        finish_reason = usage = None
        with _translated(model):
            async for chunk in stream:
                usage = getattr(chunk, "usage", None) or usage
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                finish_reason = choice.finish_reason or finish_reason
                piece = choice.delta.content if choice.delta else None
                if not piece:
                    continue
                parts.append(piece)
                size += len(piece)
                if size - checked < _REPEAT_CHECK_CHARS:
                    continue
                checked = size
                if (why := repetition("".join(parts), words=_ANSWER_PHRASE_WORDS,
                                      repeats=_ANSWER_REPEATS)) is not None:
                    await stream.close()
                    raise LLMRepeatingError(
                        f"{model}: the answer repeats itself ({why}) after "
                        f"{size} characters; the call was stopped", chars=size)
        return "".join(parts), finish_reason, usage

    async def has_vision(self, *, role: str = "classifier",
                         model_override: str | None = None) -> bool:
        """Does the model for ``role`` accept image inputs? Cached per model.

        First call per model sends a tiny image with a trivial prompt. A
        success means vision works; an error whose body mentions the
        multimodal vocabulary means text-only (cache it). Anything else is
        inconclusive — return False without caching, so we retry next run.
        """
        model = model_override or self.model_for(role)
        cached = self.capabilities.supports_vision(model)
        if cached is not None:
            return cached

        probe_img = LLMImage(data=base64.b64decode(_PROBE_PNG_B64), mime="image/png")
        try:
            await self.complete(role, "Reply with the single word 'ok'.",
                                images=[probe_img], model_override=model,
                                max_tokens=_PROBE_MAX_TOKENS)
            self.capabilities.record_vision(model, True)
            logger.info("[llm] vision probe: {} -> supported", model)
            return True
        except (LLMUnavailableError, LLMModelNotFoundError) as e:
            if any(hint in str(e).lower() for hint in _NO_VISION_HINTS):
                self.capabilities.record_vision(model, False)
                logger.info("[llm] vision probe: {} -> text-only", model)
                return False
            logger.warning("[llm] vision probe inconclusive for {}: {}", model, e)
            return False
        except LLMTimeoutError:
            logger.warning("[llm] vision probe timed out for {}", model)
            return False

    async def aclose(self) -> None:
        """Close the underlying HTTP client. Owned by us via from_env()."""
        await self._client.close()


# Every prompt famstack sends wants an answer, not a monologue: classify
# this, summarise that, punctuate these words. Reasoning models default to
# writing their deliberation into `content`, which at best burns tokens and
# at worst *is* the output — a Qwen3 with thinking on answered the
# transcript-polish prompt with a page of its own analysis and never
# reached the transcript.
#
# `chat_template_kwargs` is the switch that actually works. Verified
# against oMLX: `reasoning_effort`, a top-level `enable_thinking`, a
# `reasoning` object and the `/no_think` prompt suffix all had no effect,
# while this returned clean output with finish_reason=stop. vLLM, SGLang
# and Ollama take the same key; servers that don't know it ignore unknown
# body fields. Sent on every call rather than hidden behind a setting,
# because there is no famstack prompt that wants the other behaviour.
_NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}

# How often a streamed answer is checked for repetition, in characters.
# Checking every 256 costs a scan of the text so far, a few hundred times
# for the longest page, and finds a loop within a sentence or two of
# where the phrase count reaches the threshold.
_REPEAT_CHECK_CHARS = 256

# When a model's streamed answer counts as repeating itself: one phrase
# of 8 words, 4 times. A page lists items that start alike ("Went on a
# trip to the ..."), so the transcripts' 6 words x3 is too tight here.
# Measured 2026-10-29 over the 742 answers the compile quality eval kept
# (366 at 50 filings, 326 at 500, 50 at 2,000) and the full looping
# answer behind famstack#374 (35,351 characters at temperature 0):
#
#     threshold     false stops   loop caught at (exact / streamed)
#     6 words x3    3 of 742      2,053 / 2,304 chars
#     6 words x4    0             2,112 / 2,304
#     8 words x3    0             2,063 / 2,304
#     8 words x4    0             2,122 / 2,304
#     10 words x3   0             2,400 / 2,560
#
# No valid answer repeats an 8-word phrase more than twice (34 of 742
# do it twice), so 4 leaves a margin of two; 8 x3 and 6 x4 leave one.
# Streamed, every candidate up to 8 x4 stops the loop at the same check.
_ANSWER_PHRASE_WORDS = 8
_ANSWER_REPEATS = 4

# The finish reason a call stopped for repeating itself is recorded with
# (`CallCost`). Not one a server sends: the client ended the call.
REPEATING = "repeating"


# How oMLX words its refusal of a prompt over the window. The sizes are the
# prompt's, then the window's, in both of the wordings it has used:
#
#     0.6.4  Prompt too long: 130010 tokens exceeds max context window of 90000 tokens
#     0.7.3  Prompt is too long: 130010 tokens > 90000 maximum context length
_PROMPT_TOO_LONG = re.compile(r"Prompt (?:is )?too long: (\d+) tokens\b\D*(\d+)")


def _status_error(model: str, e: openai.APIStatusError) -> LLMUnavailableError:
    """The typed error for an HTTP error status with no type of its own: too
    long for a 400 that names the two sizes, else plain unavailable."""
    refusal = _PROMPT_TOO_LONG.search(str(e)) if e.status_code == 400 else None
    if refusal is None:
        return LLMUnavailableError(f"HTTP {e.status_code}: {str(e)[:200]}")
    prompt_tokens, context_window = int(refusal[1]), int(refusal[2])
    return LLMPromptTooLongError(
        f"prompt too long for {model}: {prompt_tokens} tokens, "
        f"its context window is {context_window} tokens",
        prompt_tokens=prompt_tokens, context_window=context_window)


@contextlib.contextmanager
def _translated(model: str) -> Iterator[None]:
    """SDK errors raised inside, translated to the typed LLM errors."""
    try:
        yield
    # Order matters: APITimeoutError < APIConnectionError, and
    # Authentication/NotFound < APIStatusError — catch specific first.
    except openai.APITimeoutError as e:
        raise LLMTimeoutError(f"{model} — model may still be loading, try again") from e
    except openai.AuthenticationError as e:
        raise LLMUnavailableError("Authentication failed — check [ai].openai_key in stack.toml") from e
    except openai.NotFoundError as e:
        raise LLMModelNotFoundError(f"{model} — is it loaded on the AI server?") from e
    except openai.APIConnectionError as e:
        raise LLMUnavailableError("No AI endpoint reachable — set up AI with 'stack up ai'") from e
    except openai.APIStatusError as e:
        raise _status_error(model, e) from e


# The part of every chat request that is the same for every call, as
# `LLM.request_key` names it. Change it with anything `_create` adds to
# every request, so answers kept from the previous shape are asked again.
REQUEST_SHAPE = json.dumps(_NO_THINKING, sort_keys=True)


# ── What a call cost ─────────────────────────────────────────────────────
#
# A caller that measures its prompts (the wiki compile) gets one record
# per call. The estimate is what a caller can know before the call, so it
# sits beside the server's count to show how far apart the two are.

# Characters per token for the record's estimate. Separate on purpose
# from `_CLEANUP_CHARS_PER_TOKEN`: that one is hashed into the polish
# pass's fingerprint, so changing it polishes every transcript again,
# while this one may be tuned to the measured counts at no cost.
_ESTIMATE_CHARS_PER_TOKEN = 3


@dataclass(frozen=True)
class CallCost:
    """What one chat completion cost, for a caller that keeps the record.

    The token counts are the server's, each None when it did not send it,
    except for a call stopped for repeating itself (`finish_reason`
    `REPEATING`): its completion count is estimated from the characters
    that had arrived, as `estimated_tokens` is.
    `temperature` is the one the call asked for, None for the server's
    default. `error` is set for a call that failed (a timeout, a refusal, no
    endpoint, a reply without an answer, a cancellation); a call that
    stopped at its `max_tokens` cap (`finish_reason` "length") answered,
    but not in full. Neither is `ok`.

        llm.complete("overview", prompt, on_cost=costs.append)
    """
    estimated_tokens: int
    seconds: float
    prompt_tokens: int | None = None
    cached_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.finish_reason != "length"


def _report(on_cost: "Callable[[CallCost], None] | None", cost: CallCost) -> None:
    """Hand `on_cost` what the call cost; never raise, the answer comes first.

    A recorder that fails is logged at DEBUG: the compile's stderr is
    what a person waiting on it reads, and a record lost is not theirs
    to act on.
    """
    if on_cost is None:
        return
    try:
        on_cost(cost)
    except Exception as e:  # noqa: BLE001 - accounting must not cost the answer
        logger.debug("[llm] could not record what the call cost: {}", e)


def _count(block, name: str) -> int | None:
    """A token count from a usage block, None when the server left it out.

    A usage block of `{}` reads as an object whose fields are all None,
    so each field is checked on its own.
    """
    value = getattr(block, name, None)
    return value if isinstance(value, int) else None


def _estimated_tokens(messages: list[dict]) -> int:
    """The prompt's size in tokens, estimated from its text; images are not counted."""
    chars = 0
    for message in messages:
        content = message.get("content") or ""
        if isinstance(content, str):
            chars += len(content)
        else:
            chars += sum(len(part.get("text", "")) for part in content
                         if part.get("type") == "text")
    return round(chars / _ESTIMATE_CHARS_PER_TOKEN)


def _content_parts(prompt: str, images: list) -> list[dict]:
    """OpenAI-style multimodal content: one text part + N image_url parts.

    Images are inlined as ``data:`` URLs so we never expose a public image
    URL — every vision backend (oMLX, Ollama, OpenAI-compat) accepts this.
    """
    parts: list[dict] = [{"type": "text", "text": prompt}]
    for img in images:
        b64 = base64.b64encode(img.data).decode("ascii")
        parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{img.mime};base64,{b64}"},
        })
    return parts


# ── Transcription ────────────────────────────────────────────────────────
#
# Whisper-server (whisper.cpp) speaks the OpenAI ``/v1/audio/transcriptions``
# shape, so the same SDK we use for chat handles speech-to-text. It lives
# on a different base URL than the LLM, though — the AI stacklet runs the
# LLM (oMLX) and whisper as two native services on different ports — so
# this class owns its own AsyncOpenAI instance pointed at ``WHISPER_URL``.
# Folding it into ``LLM`` would conflate two unrelated endpoints under one
# client.

# Whisper-server has exactly one model loaded; the SDK still requires a
# ``model`` argument, so we send the canonical OpenAI name. The local
# server ignores it and dispatches to whatever it loaded at startup.
_DEFAULT_WHISPER_MODEL = "whisper-1"


# whisper.cpp output is raw: no punctuation, no capitalization, no
# sentence breaks. The optional cleanup pass restores those without
# changing what was said. The prompt is deliberately strict — content
# drift would silently corrupt the family's note vault.
#
# We send the rules as a single user message because the framework LLM
# client doesn't take a system role today; modern small models honour
# these constraints reliably when the rules are imperative and the
# input is the last thing in the prompt.
_CLEANUP_ROLE = "transcript_cleanup"

# Polish may only add punctuation, so its output is the same size as its
# input. Measured over real transcripts the character count lands
# between 0.98 and 1.01 of the raw text, so 10% headroom covers it.
#
# The estimate is the loose part, not the ratio. Three characters per
# token is deliberately pessimistic: English BPE averages about four,
# but German compounds and accented characters tokenize denser, and a
# cap set below a correct answer truncates every polish in that language
# and silently returns the raw transcript instead. Separate on purpose
# from `_ESTIMATE_CHARS_PER_TOKEN`: this one is in the polish pass's
# fingerprint, so a change to it polishes every transcript again.
_CLEANUP_CHARS_PER_TOKEN = 3
_CLEANUP_HEADROOM = 1.1
_CLEANUP_TOKEN_FLOOR = 256

# Hallucination signatures, thresholds measured on the recordings that
# triggered the September 2026 runaway (see looks_degenerate). Real
# loops repeated a phrase 5-147x; legitimately repetitive speech never
# exceeded 2x. Three keeps a child singing the same line twice.
# A model's answer has its own threshold (`_ANSWER_REPEATS`).
_DEGENERATE_REPEATS = 3
_DEGENERATE_PHRASE_WORDS = 6
_DEGENERATE_CJK_FRACTION = 0.3


def repetition(text: str, *, words: int, repeats: int) -> str | None:
    """Why `text` repeats itself, or None: one phrase of `words` words
    that occurs `repeats` times or more.

    One check for two kinds of loop, each with its own measured
    threshold: a transcript whisper invented
    (`Transcriber.looks_degenerate`) and a model's answer that runs on
    (`stop_on_repeat`).
    """
    tokens = text.split()
    if len(tokens) < 2 * words:
        return None
    counts: dict[tuple, int] = {}
    for i in range(len(tokens) - words):
        gram = tuple(tokens[i:i + words])
        counts[gram] = counts.get(gram, 0) + 1
    top = max(counts.values(), default=0)
    return f"one phrase repeats {top}x" if top >= repeats else None

# Whisper's own quality signals (OpenAI reference thresholds). Kept
# alongside the text-level checks above: loops are often HIGH-confidence
# failures the logprob gate cannot see, and mumble is a low-confidence
# failure the n-gram gate cannot see. Both gates stay.
_QUALITY_LOGPROB_FLOOR = -1.0
_QUALITY_NO_SPEECH = 0.6
_QUALITY_POOR_FRACTION = 0.5
_LOW_WORD_CONFIDENCE = 0.5
_LOW_WORDS_KEPT = 50

# Generation is slower than prefill, so a cap of N tokens still takes
# time. This bounds one call to minutes rather than the client default,
# which is sized for reading long documents.
_CLEANUP_TIMEOUT_S = 180.0
_CLEANUP_PROMPT = """\
You are cleaning up a raw speech-to-text transcript that has no \
punctuation, capitalization, or sentence breaks. Restore them in the \
SAME language as the input.

Rules you MUST follow:
- Do not change, add, remove, or reorder any words.
- Do not correct grammar or word choice.
- Do not summarise, expand, rephrase, or translate.
- Keep every word in the original language and original order.
- Add ONLY: punctuation, capitalization, sentence breaks, paragraph breaks.

Reply with ONLY the cleaned transcript. No preamble, no commentary, no \
code fences, no quotes around the output.

Raw transcript:
{raw}
"""


class Transcriber:
    """OpenAI-compatible speech-to-text scoped to one stacklet.

    ``namespace`` mirrors the role-prefix idea from ``LLM`` even though
    whisper-server doesn't route by role today — recording it keeps the
    door open for per-bot model routing (different whisper variants for
    archivist vs agent) without touching call sites later.
    """

    def __init__(self, client: AsyncOpenAI, *, namespace: str | None = None,
                 model: str = _DEFAULT_WHISPER_MODEL,
                 language: str | None = None):
        self._client = client
        self.namespace = namespace
        # The speech model to ask for. OpenAI's is `whisper-1`; other
        # servers name theirs and refuse any other name.
        self.model = model
        # The language the household speaks, as ISO-639-1, or None to let
        # whisper detect it. A server started with a fixed language
        # decodes every clip as that language, translating anything else,
        # so the request states it.
        self.language = language

    @classmethod
    def from_env(cls, *, namespace: str | None = None,
                 max_retries: int = 1) -> "Transcriber":
        """Build from ``WHISPER_URL`` in the environment.

        The bot-runner env renders ``WHISPER_URL`` as the full endpoint
        (``…/v1/audio/transcriptions``) for the legacy raw-HTTP path; the
        SDK appends ``/audio/transcriptions`` itself, so we strip a
        trailing endpoint suffix the same way ``LLM.from_env`` strips
        ``/chat/completions``. Either form just works.

        Refuses to build a client when ``WHISPER_URL`` is empty: the SDK
        would silently fall back to ``api.openai.com``, which for a
        privacy-first family server is the wrong default to ever reach
        by accident.

        ``LANGUAGE`` (the household language, rendered by core) becomes
        the language stated on every request; unset, whisper detects it.
        """
        url = os.environ.get("WHISPER_URL", "").rstrip("/")
        if url.endswith("/audio/transcriptions"):
            url = url[: -len("/audio/transcriptions")]
        if not url:
            raise LLMUnavailableError(
                "No speech-to-text address (WHISPER_URL): speech is off or the AI "
                "is not set up. To turn speech on, set 'speech = true' under [ai] "
                "in stack.toml, then run './stack up ai'"
            )
        # Native whisper-server doesn't authenticate, but the SDK insists
        # on *some* key — same trick as LLM.from_env.
        key = os.environ.get("WHISPER_KEY", "") or "not-needed"
        client = AsyncOpenAI(base_url=url, api_key=key, max_retries=max_retries)
        language = os.environ.get("LANGUAGE", "").strip().lower()[:2] or None
        return cls(client, namespace=namespace,
                   model=os.environ.get("WHISPER_MODEL", "") or _DEFAULT_WHISPER_MODEL,
                   language=language)

    async def transcribe(self, audio: bytes, *, filename: str = "voice.ogg",
                         model: str | None = None,
                         vocabulary: str = "",
                         cleanup_with: "LLM | None" = None) -> str:
        """Transcribe audio bytes to text, stripped of leading/trailing space.

        ``filename`` lets the server pick a decoder by extension (whisper.cpp
        sniffs the container from the filename). ``model`` is forwarded to
        the SDK for OpenAI-compat servers that route by model name; the
        native whisper-server ignores it.

        ``vocabulary`` primes the decoder with terms the audio is likely
        to contain -- proper nouns, names, jargon. Whisper reads it as
        speech preceding the clip and biases towards it, so a word it
        would otherwise render as a commoner homophone comes back right.
        The window is a couple of hundred tokens and overflow is dropped,
        so put what matters first. Priming is the only place a misheard
        word can be corrected: :meth:`polish` may not alter the word
        sequence and verifies that it did not.

        ``cleanup_with`` is an optional :class:`LLM` to polish the raw STT
        output with punctuation and sentence breaks. When provided, the
        result is the LLM-cleaned text; when omitted or the LLM call
        fails, the raw transcript is returned unchanged. Cleanup is a
        best-effort polish, never a hard requirement -- a voice memo
        without punctuation still beats no transcript at all.

        SDK errors from the STT call are translated to the same typed
        LLM errors :class:`LLM` uses so callers can ``except LLMError``
        once for both surfaces.
        """
        resp = await self._stt(audio, filename=filename, model=model,
                               vocabulary=vocabulary,
                               response_format="json")
        raw = (getattr(resp, "text", "") or "").strip()
        if not raw or cleanup_with is None:
            return raw
        return await self.polish(raw, cleanup_with)

    async def transcribe_verbose(self, audio: bytes, *,
                                 filename: str = "voice.ogg",
                                 model: str | None = None,
                                 vocabulary: str = "") -> dict:
        """Transcribe and keep whisper's own confidence about the result.

        Returns ``{"text": str, "quality": dict}``. This is the diary
        pipeline's path, deliberately separate from :meth:`transcribe`:
        voice commands and chat voice notes want text fast and get the
        plain-json call with no quality machinery; the diary compiles
        an archive and wants whisper's own judgement kept. Whisper
        computes per-segment decode quality and per-word probabilities
        either way — plain ``json`` merely discards them. ``vocabulary``
        primes the decoder exactly as in :meth:`transcribe` and is just
        as optional. ``quality`` holds the small part worth keeping:

            duration, detected_language, detected_language_probability
            segments: [{start, end, avg_logprob, no_speech_prob,
                        temperature}]
            low_words: [{word, probability, start}] — only words below
                       the confidence threshold, ranked worst first

        Voice recordings only by design: text messages never pass
        through here and are stored verbatim with no processing.
        """
        resp = await self._stt(audio, filename=filename, model=model,
                               vocabulary=vocabulary,
                               response_format="verbose_json",
                               timestamp_granularities=["word"])
        # Defensive extraction: the SDK parses verbose_json into a typed
        # model, but whisper.cpp adds fields OpenAI's schema lacks
        # (detected_language, per-segment words) and may omit others.
        # model_dump keeps extras; every read below tolerates absence.
        data = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
        segments = data.get("segments") or []
        words = data.get("words") or [
            w for s in segments for w in (s.get("words") or [])]
        quality = {
            "duration": data.get("duration"),
            "detected_language": data.get("detected_language"),
            "detected_language_probability":
                data.get("detected_language_probability"),
            "segments": [
                {**{k: s.get(k) for k in
                    ("start", "end", "avg_logprob", "no_speech_prob",
                     "temperature")},
                 # The word count maps this segment to its part of the
                 # text. Polish keeps the word sequence, so cumulative
                 # counts let a later pass insert paragraph breaks at
                 # segment boundaries without stored segment text.
                 "word_count": (len(s["words"]) if s.get("words")
                                else len((s.get("text") or "").split()))}
                for s in segments],
            "low_words": sorted(
                ({"word": (w.get("word") or "").strip(),
                  "probability": w.get("probability"),
                  "start": w.get("start")}
                 for w in words
                 if (w.get("probability") or 1.0) < _LOW_WORD_CONFIDENCE),
                key=lambda w: w["probability"] or 0.0,
            )[:_LOW_WORDS_KEPT],
        }
        return {"text": (data.get("text") or "").strip(), "quality": quality}

    @staticmethod
    def quality_verdict(quality: dict) -> str | None:
        """Why whisper's own metrics call this transcript poor, or None.

        The thresholds are OpenAI's reference values, not invented ones:
        a segment with avg_logprob < -1.0 failed decoding, one with
        no_speech_prob > 0.6 was probably not speech. A transcript
        failing most of its segments is not text — the recording keeps
        its place and its audio, the words do not reach the page.
        """
        segments = quality.get("segments") or []
        if not segments:
            return None
        poor = sum(1 for s in segments
                   if (s.get("avg_logprob") or 0.0) < _QUALITY_LOGPROB_FLOOR
                   or (s.get("no_speech_prob") or 0.0) > _QUALITY_NO_SPEECH)
        if poor / len(segments) > _QUALITY_POOR_FRACTION:
            return (f"{poor} of {len(segments)} segments failed "
                    f"whisper's own quality checks")
        return None

    async def _stt(self, audio: bytes, *, filename: str,
                   model: str | None, vocabulary: str, **params):
        """One STT call with famstack's error translation.

        Both transcription paths (plain json and verbose_json) go
        through here so a whisper failure means the same typed LLMError
        to every caller. ``params`` carries the per-path request shape.
        """
        try:
            return await self._client.audio.transcriptions.create(
                model=model or self.model,
                file=(filename, audio),
                **params,
                **({"prompt": vocabulary} if vocabulary.strip() else {}),
                **({"language": self.language} if self.language else {}),
            )
        except openai.APITimeoutError as e:
            raise LLMTimeoutError(
                "whisper — transcription timed out, try a shorter clip"
            ) from e
        except openai.AuthenticationError as e:
            raise LLMUnavailableError(
                "Whisper authentication failed — check [ai].whisper_key in stack.toml"
            ) from e
        except openai.APIConnectionError as e:
            raise LLMUnavailableError(
                "Whisper server unreachable — check 'stack status ai'"
            ) from e
        except openai.APIStatusError as e:
            raise LLMUnavailableError(f"HTTP {e.status_code}: {str(e)[:200]}") from e

    @staticmethod
    def cleanup_budget(raw: str) -> int:
        """Token cap for polishing `raw`: its own size plus 10%.

        Public so a caller can see the default before deciding to
        override it.
        """
        estimated = len(raw) / _CLEANUP_CHARS_PER_TOKEN
        return max(_CLEANUP_TOKEN_FLOOR, int(estimated * _CLEANUP_HEADROOM))

    @staticmethod
    def looks_degenerate(text: str) -> str | None:
        """Why `text` looks hallucinated rather than heard, or None.

        Whisper fails loudly in two measured ways when a recording has
        no usable speech. It loops: over the recordings behind the
        September runaway, one six-word phrase covered the transcript 5
        to 147 times, while real speech — including a child repeating a
        song line — stayed at 1 to 2. Or its language detection
        free-falls and lands in CJK: famstack households write German or
        English, so a transcript that is mostly CJK letters was never
        heard, it was invented.

        Public because two different decisions hang on it: `polish`
        refuses to feed such text to a model (a loop is an unbounded
        echo task), and the diary refuses to publish it as words a
        person said.
        """
        if (why := repetition(text, words=_DEGENERATE_PHRASE_WORDS,
                              repeats=_DEGENERATE_REPEATS)) is not None:
            return why
        letters = [c for c in text if c.isalpha()]
        cjk = sum(1 for c in letters
                  if "぀" <= c <= "鿿" or "가" <= c <= "힯")
        if letters and cjk / len(letters) > _DEGENERATE_CJK_FRACTION:
            return "mostly CJK letters"
        return None

    @staticmethod
    def _divergence(expected: str, actual: str, window: int = 60) -> str:
        """Where two word sequences first differ, with context.

        A length comparison says a polish went wrong; this says where. A
        model that loops repeats a phrase from the point it lost track,
        and that point is what identifies the input that triggered it.
        """
        limit = min(len(expected), len(actual))
        i = 0
        while i < limit and expected[i] == actual[i]:
            i += 1
        return (f"char {i}: expected ...{expected[i:i + window]!r}, "
                f"got ...{actual[i:i + window]!r}")

    @staticmethod
    def _comparable(text: str) -> str:
        """`text` reduced to what the polish is not allowed to change.

        Letters and digits only, lowercased. Punctuation is dropped
        rather than treated as a separator, because the polish is
        *supposed* to add it — including inside words. Splitting on
        non-word characters instead would read a restored apostrophe
        ("theres" -> "there's") or a restored hyphen ("well known" ->
        "well-known") as an added word and reject a correct polish.
        That is not hypothetical: it rejected every real polish on the
        first run against a live model.

        The failures this exists to catch all move far more than a
        boundary — reasoning leaking into the reply, a summary, a
        truncation, reordered words — so comparing the letter stream
        catches them while leaving legitimate punctuation alone.
        """
        return re.sub(r"[^a-z0-9]+", "", text.lower())

    @staticmethod
    async def polish(raw: str, llm: "LLM", *,
                     max_tokens: int | None = None,
                     on_cost: "Callable[[CallCost], None] | None" = None) -> str:
        """Restore punctuation and sentence breaks in a raw transcript.

        whisper.cpp emits one unbroken lowercase run of words. This pass
        makes it readable again without changing what was said — the
        prompt forbids adding, removing, reordering or rephrasing, so the
        result is still verbatim. That restraint is deliberate: the
        memories room holds things people said to their children, and a
        model "improving" those is not a transcript any more.

        Public because the polish and the transcription are separately
        useful: a backfill keeps the raw text so a better model can
        re-polish years of recordings without paying for whisper twice.

        Best-effort: if the LLM is down or returns nothing, the caller
        still gets a usable transcript. We log a warning so the admin can
        see drift between raw and polished if they want to investigate
        model quality.

        The call is capped in output tokens and in time. A repetition
        loop therefore ends in a truncated answer, which fails the word
        check below and yields the raw transcript, instead of occupying
        the endpoint until the client timeout. ``max_tokens`` overrides
        the derived cap for a caller that knows better; the derived one
        is the input size plus 10%. ``on_cost`` receives what the model
        call cost, as for `LLM.complete`.
        """
        # A degenerate transcript never reaches the model. Polish is an
        # echo task, and echoing a loop is how the September runaway
        # happened — the token cap below bounds the damage, this removes
        # the exposure. The caller gets the raw text back and decides
        # what a transcript that was never really heard is worth.
        if (reason := Transcriber.looks_degenerate(raw)) is not None:
            logger.warning(
                "[transcriber] transcript looks hallucinated ({}), "
                "not polishing", reason)
            return raw
        budget = max_tokens or Transcriber.cleanup_budget(raw)
        try:
            cleaned = await llm.complete(
                _CLEANUP_ROLE, _CLEANUP_PROMPT.format(raw=raw),
                # A transformation, not a generation: the same words
                # should always get the same punctuation. Sampling only
                # invites the rephrasing the word check below rejects,
                # which turns a paid model call into a raw transcript.
                temperature=0.0,
                max_tokens=budget,
                timeout=_CLEANUP_TIMEOUT_S,
                on_cost=on_cost,
            )
        except LLMError as e:
            logger.warning("[transcriber] cleanup failed, returning raw: {}", e)
            return raw
        cleaned = (cleaned or "").strip()
        # A model that returned nothing is no better than no model.
        if not cleaned:
            return raw
        # Verify rather than trust. The prompt permits punctuation,
        # capitalization and line breaks and nothing else, so the word
        # sequence is an exact, checkable invariant — and the failures
        # worth catching all break it: reasoning leaking into `content`,
        # a summary instead of a transcript, a polish truncated at the
        # token limit, words reordered. Any of those would otherwise be
        # written into the vault as what somebody said, with the audio
        # as the only surviving copy of the truth.
        raw_cmp, clean_cmp = Transcriber._comparable(raw), Transcriber._comparable(cleaned)
        if raw_cmp != clean_cmp:
            logger.warning(
                "[transcriber] polish changed the words, keeping raw "
                "(raw={} chars, polished={} chars); diverges at {}",
                len(raw_cmp), len(clean_cmp),
                Transcriber._divergence(raw_cmp, clean_cmp),
            )
            return raw
        return cleaned

    async def aclose(self) -> None:
        """Close the underlying HTTP client. Owned by us via from_env()."""
        await self._client.close()
