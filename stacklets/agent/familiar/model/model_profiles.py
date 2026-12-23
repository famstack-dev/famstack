"""What the runtime needs to know about a model, kept out of the loop.

Model families differ in four facts: the window, the output limit, how
thinking is switched, and how the chat template treats earlier turns.
This module keeps those facts per family. Because of that, the loop and
`model.py` never name a model:

    profile = profile_for("Qwen3.6-35B-A3B-UD-MLX-4bit")
    standard, extra = profile.request_fields()
    await client.chat.completions.create(
        model=model_id, messages=messages, max_tokens=profile.max_tokens,
        extra_body=extra or None, **standard)

Why a table: pi keeps these facts per model in `models.json`, as
described in the pi docs "models.md". Its fields are `contextWindow`,
`maxTokens`, `reasoning`, `samplingParams` and `compat.thinkingFormat`.
familiar keeps the same facts, with the same names in Python spelling.
A model the table does not know gets the plain OpenAI request. A new
family works before anyone describes it, because nothing model-specific
is sent.

Worked example: the test machine serves Qwen3.6-35B-A3B on oMLX. It gets
the Qwen3.6 profile, because its id starts with "qwen3.6". Each request
carries `temperature` 0.7 and `top_p` 0.8. Its extra body carries `top_k`
20 and a `thinking_budget` of 128 tokens. Its `chat_template_kwargs`
switch thinking on.

Calibration fills the
shared prompt to the 4096-token cache blocks of oMLX. A model id such as
"gpt-oss-20b" matches no prefix and gets `PLAIN`: no sampling, no extra
body, no calibration.

Why Qwen3.6 thinks, a little
----------------------------

With thinking off, Qwen3.6 often answers a change in text and calls no
tool. On the test machine, 9 of 12 first replies to "the skyr is done" made no call.
Several of them claimed the change. With a budget of 128 thinking tokens, 12 of
12 first replies called the tool. False claims on the claims bench fell
from 8 of 24 to 2 of 12.

The cost is time, because the engine writes the thinking tokens first. A
call on Stacky's prompt takes about 4.5 s instead of 1.5 s. A typical turn
takes 9.6 s instead of 3.3 s.

A small budget, because more thinking does not decide better. Without a
budget, one simple tick took about 1,170 thinking tokens and 17.6 s. With
512 tokens or no budget, the model split items of several words as often
as with 128.

oMLX honours the top-level `thinking_budget` field: it closes the think
block when the budget is spent. An engine that does not know the field
ignores it, and the model then thinks without limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["PLAIN", "PROFILES", "ModelProfile", "profile_for"]


@dataclass(frozen=True)
class ModelProfile:
    """How to talk to one model family.

    `thinking_format` names how thinking is switched, as pi does:
    "qwen-chat-template" sends `chat_template_kwargs` with
    `enable_thinking` and `preserve_thinking`. "" sends nothing.
    `thinking_budget` is the number of thinking tokens a call may spend.
    0 keeps thinking off. More than 0 switches thinking on and sends the
    budget as `thinking_budget`.

    >>> ModelProfile(name="qwen3.5", sampling_params={"temperature": 0.7, "top_k": 20},
    ...         thinking_format="qwen-chat-template").request_fields()
    ({'temperature': 0.7}, {'top_k': 20, 'chat_template_kwargs': {'enable_thinking': False, 'preserve_thinking': True}})
    >>> PLAIN.request_fields()
    ({}, {})
    >>> ModelProfile(name="qwen3.6", thinking_format="qwen-chat-template",
    ...         thinking_budget=128).request_fields()[1]
    {'chat_template_kwargs': {'enable_thinking': True, 'preserve_thinking': True}, 'thinking_budget': 128}
    """

    name: str
    context_window: int = 32768
    max_tokens: int = 2048
    reasoning: bool = False
    sampling_params: dict = field(default_factory=dict)
    thinking_format: str = ""
    # Tokens per block of the serving engine's prefix cache. Conversations
    # share cached prompt only in whole blocks. 0: unknown, nothing is filled.
    cache_block: int = 0
    thinking_budget: int = 0

    def request_fields(self) -> tuple[dict, dict]:
        """(standard OpenAI parameters, extra body fields) for every call."""
        standard = {k: v for k, v in self.sampling_params.items() if k in _OPENAI_SAMPLING}
        extra = {k: v for k, v in self.sampling_params.items() if k not in _OPENAI_SAMPLING}
        if self.thinking_format == "qwen-chat-template":
            # Thinking only with a budget: without one, Qwen3.5/3.6 thinks
            # for seconds and may write tool calls inside the think block
            # (llama.cpp #20837). preserve_thinking keeps earlier assistant
            # turns byte-identical for the cache (model card).
            thinking = self.thinking_budget > 0
            extra["chat_template_kwargs"] = {"enable_thinking": thinking, "preserve_thinking": True}
            if thinking:
                extra["thinking_budget"] = self.thinking_budget
        return standard, extra


_OPENAI_SAMPLING = {"temperature", "top_p", "presence_penalty", "frequency_penalty", "seed"}

PLAIN = ModelProfile(name="plain")

# Matched by the start of the model id the server serves, case-insensitive.
PROFILES: tuple[tuple[str, ModelProfile], ...] = (
    ("qwen3.6", ModelProfile(
        name="qwen3.6",
        # The model card's non-thinking sampling, without its presence
        # penalty. On oMLX, that penalty made some answers come out empty.
        # These were answers that repeat what the model had just read (3 of
        # 3 on the test machine).
        sampling_params={"temperature": 0.7, "top_p": 0.8, "top_k": 20},
        thinking_format="qwen-chat-template",
        # Enough to decide on a tool call, not to overthink it (see above).
        thinking_budget=128,
        # oMLX caches hybrid (GatedDeltaNet) models in 4096-token blocks.
        cache_block=4096,
    )),
    ("qwen3.5", ModelProfile(
        name="qwen3.5",
        sampling_params={"temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5},
        thinking_format="qwen-chat-template",
    )),
)


def profile_for(model_id: str) -> ModelProfile:
    """The profile for a served model id such as `Qwen3.6-35B-A3B-UD-MLX-4bit`.

    The id is matched by its start, case-insensitive, after any path
    ("mlx-community/Qwen3.5-2B-bf16" matches "qwen3.5"). An unknown id
    gets `PLAIN`.

    >>> profile_for("Qwen3.6-35B-A3B-UD-MLX-4bit").cache_block
    4096
    >>> profile_for("mlx-community/Qwen3.5-2B-bf16").name
    'qwen3.5'
    >>> profile_for("gpt-oss-20b") is PLAIN
    True
    """
    wanted = model_id.lower().rsplit("/", 1)[-1]
    for prefix, profile in PROFILES:
        if wanted.startswith(prefix):
            return profile
    return PLAIN
