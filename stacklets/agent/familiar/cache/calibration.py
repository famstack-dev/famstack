"""Calibrating the static prompt to the engine's cache blocks.

The goal: a new conversation's first request should not read the part every
conversation shares (the tools, rules and skills) again. oMLX shares cached
prompt only in whole blocks (4096 tokens for hybrid models such as
Qwen3.6). That part was ~1,900 tokens, below one block. Every new
conversation read it again: ~8.5 s of prefill on the test machine before
the first token of its first answer.

The shared part is therefore filled to just past the next block boundary
with stable family context. That context holds the family members and
the lists by name and title. It also holds the topics and how the memory
commands are used. A probe checks that the block is served from the
cache. The probe is the request a new conversation would send. If it is not, the filling is dropped, because it
would only cost tokens.

Calibrating costs a few requests, because it measures. It runs only when
what it depends on changed (the tools, the rules, the family context, the
model, the block size). A key over those is stored with the result. An
unchanged key reuses a stored filling that was verified. One that was not
is measured again. On every start one warm-up request fills the engine's
cache, which may be empty after a restart.

The warm-up also checks the result on the way.

    stored = Calibration.load(path)
    system, result = await calibrate(model, tools, rules, context, block=4096,
                                     stored=stored)
    result.save(path)

How the filling is found:

    rules only  ──probe──► static tokens ──► target = next boundary + margin
         │
         ▼
    fill(chars) ──probe──► tokens ──► short: raise chars, past: lower chars
         │                            (at most 6 probes; stop within slack)
         ▼
    new message ──probe──► cached >= block? ──yes──► keep the filling
                                            └─no───► drop it, rules only

Worked example, on the test machine with Qwen3.6-35B-A3B on oMLX (block 4096): the
rules and tools of Stacky measure 1,900 tokens. The target is 4,096 + 64 =
4,160 tokens. The first guess fills about 7,900 characters: the family
lines (`- person-homer: Homer Simpson, also Homie, Dad`, `- list
groceries: Groceries`, ...) and padding. The probe measures 4,230
tokens. The search stops, because that is past the target by less than the
slack of 192.

A probe with "Wie spät ist es?" ("What time is it?") gets 4,096 tokens from the
cache: verified. Every new conversation now starts with the first 4,096
tokens from the cache instead of reading them again.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..sessions import CHARS_PER_TOKEN, tokens_of

if TYPE_CHECKING:
    from ..kernel import Model

__all__ = ["MARGIN_TOKENS", "SLACK_TOKENS", "Calibration", "Probing", "calibrate", "fill",
           "key_of"]

_log = logging.getLogger("agent.calibration")

# Tokens past the block boundary. They keep the boundary inside the shared
# part when a family edit makes it a little shorter.
MARGIN_TOKENS = 64
# Overshooting the boundary by more than this is trimmed once: every new
# conversation reads the overshoot.
SLACK_TOKENS = 192

_CONTEXT_HEAD = "## The family at a glance\n\n"
_PADDING_HEAD = ("\n## Reserved\n\nThe lines below keep the shared part of this prompt "
                 "in the engine's cache. They carry no instructions.\n")
_PAD_LINE = "· · · · · · · · · · · · · · · ·\n"
# Probes to land the filling between the boundary and the slack.
_ATTEMPTS = 6


@dataclass(frozen=True)
class Calibration:
    """What calibration found, and the key of the inputs it found it for.

    `fill_chars` is the filling for `fill`. `static_tokens` and
    `shared_tokens` are what the check measured: the whole prompt and the
    part from the cache. Only a `verified` result is reused at the next start.

        Calibration(key="3f9a0c41d2b7e865", fill_chars=7900, block=4096,
                    static_tokens=4230, shared_tokens=4096, verified=True)
    """

    key: str
    fill_chars: int
    block: int
    static_tokens: int
    shared_tokens: int
    verified: bool

    @staticmethod
    def load(path: Path) -> Calibration | None:
        """The calibration stored at `path`, or None when it is missing or unreadable."""
        try:
            return Calibration(**json.loads(Path(path).read_text()))
        except (OSError, ValueError, TypeError):
            return None

    def save(self, path: Path) -> None:
        """Write the calibration to `path` as JSON, for `load` at the next start."""
        Path(path).write_text(json.dumps(asdict(self), indent=1))


def key_of(model_id: str, block: int, tools: list[dict], rules: str, context: list[str]) -> str:
    """A key over everything the filling depends on.

    >>> key = key_of("Qwen3.6-35B-A3B", 4096, [], "Rules.", ["- person-homer: Homer Simpson"])
    >>> len(key), key == key_of("Qwen3.6-35B-A3B", 4096, [], "Rules.",
    ...                         ["- person-homer: Homer Simpson"])
    (16, True)
    >>> key == key_of("Qwen3.6-35B-A3B", 4096, [], "Rules.", ["- person-bart: Bart Simpson"])
    False
    """
    blob = json.dumps([model_id, block, tools, rules, context], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def fill(rules: str, context: list[str], *, chars: int) -> str:
    """`rules`, then family context lines, then padding: about `chars` more.

    A context line goes in whole and only if it still fits, in its order.
    The padding fills the rest to the character. Thus more characters asked
    always give more text, and calibration's correction relies on that. The
    same inputs always give the same text.

    >>> fill("Rules.", ["- person-homer: Homer Simpson"], chars=0)
    'Rules.'
    >>> print(fill("Rules.", ["- person-homer: Homer Simpson"], chars=39))
    Rules.
    ## The family at a glance
    <BLANKLINE>
    - person-homer: Homer Simpson
    <BLANKLINE>
    ## Reserved
    <BLANKLINE>
    The lines below keep the shared part of this prompt in the engine's cache. They carry no instructions.
    · · · · ·
    """
    if chars <= 0:
        return rules
    added, lines = 0, []
    for line in context:
        if added + len(line) + 1 <= chars:
            lines.append(line)
            added += len(line) + 1
    text = rules + ("\n" + _CONTEXT_HEAD + "\n".join(lines) + "\n" if lines else "")
    rest = chars - added
    if rest > 0:
        text += _PADDING_HEAD + (_PAD_LINE * (rest // len(_PAD_LINE) + 1))[:rest]
    return text


async def calibrate(model, tools: list[dict], rules: str, context: list[str], *, block: int,
                    stored: Calibration | None = None) -> tuple[str, Calibration]:
    """(the system text to use, the calibration behind it).

    `model` is a `familiar.model.Model`. Each probe is one request to it.
    A `stored` calibration with the same key that was verified is reused
    after one warm-up request. Else the filling is measured again. A
    `block` of 0 (a model without a known cache block) gives `rules`
    unchanged and no request at all. A failed request raises.

        system, result = await calibrate(model, tools, rules, shared_context(api),
                                         block=4096, stored=Calibration.load(path))
        # result: Calibration(fill_chars=7900, static_tokens=4230,
        #                     shared_tokens=4096, verified=True, ...)
    """
    key = key_of(model.model, block, tools, rules, context)
    if block <= 0:
        return rules, Calibration(key, 0, 0, 0, 0, False)
    if stored and stored.key == key and stored.verified:
        system = fill(rules, context, chars=stored.fill_chars)
        warm = await _probe(model, tools, system, "Hallo")  # fills the cache after a restart
        _log.info("calibration: unchanged, warmed (%s of %s tokens cached)",
                  warm.cached_tokens, warm.prompt_tokens)
        return system, stored
    return await _measure(model, tools, rules, context, block, key)


class Probing:
    """The model as calibration probes it, counting the probe the engine reads now.

    The engine reads one prompt at a time. A turn that comes meanwhile
    waits for the probe's tokens first. The prompt cache adds `tokens` to
    what such a turn has to wait for (`PromptCache.ready`).

        probing = Probing(model)
        await calibrate(probing, tools, rules, context, block=4096, stored=None)
        probing.tokens     # 0 again once no probe runs
    """

    def __init__(self, model: Model):
        self._model = model
        self.model, self.profile = model.model, model.profile
        self.tokens = 0  # of the probe being read, or 0 when none

    async def probe(self, messages: list[dict], tools: list[dict]):
        self.tokens = int(sum(tokens_of(m) for m in messages)
                          + len(json.dumps(tools, ensure_ascii=False)) / CHARS_PER_TOKEN)
        try:
            return await self._model.probe(messages, tools)
        finally:
            self.tokens = 0


async def _measure(model, tools, rules, context, block, key) -> tuple[str, Calibration]:
    """Fill to just past the next block boundary, then check that a new
    conversation gets that block from the cache."""
    static = (await _probe(model, tools, rules, "Hallo")).prompt_tokens
    target = ((static // block) + 1) * block + MARGIN_TOKENS
    chars = await _chars_past(target, model, tools, rules, context, static)
    return await _verify(model, tools, rules, fill(rules, context, chars=chars),
                         Calibration(key, chars, block, static, 0, False))


# ── Landing the filling past the boundary ──


async def _chars_past(target, model, tools, rules, context, static) -> int:
    """The filling, in characters, that brings the shared part to `target`
    tokens or a little past it, by bracketing what each probe measured.

    The first guess takes the rules' characters per token. Each probe then
    narrows a bracket: the largest filling that fell short of the target and
    the smallest that went past it. The next guess is the measured ratio's,
    kept inside the bracket (its middle when the ratio points outside), so
    long context lines that make the filling jump cannot make it swing.
    """
    per_token = len(rules) / max(static, 1)
    chars = int((target - static) * per_token)
    bracket = _Bracket(target)
    for _ in range(_ATTEMPTS):
        measured = (await _probe(model, tools, fill(rules, context, chars=chars),
                                 "Hallo")).prompt_tokens
        if bracket.landed(chars, measured):
            break
        if measured > static:
            per_token = chars / (measured - static)
        chars = bracket.inside(int((target + SLACK_TOKENS // 2 - static) * per_token))
    return bracket.best[1] if bracket.best is not None else chars


@dataclass
class _Bracket:
    """What the probes so far measured, around the target in tokens."""

    target: int
    short: int = 0  # the most chars known to fall short
    past: int | None = None  # the fewest chars known to go past
    best: tuple[int, int] | None = None  # (tokens, chars) of the closest fill past the target

    def landed(self, chars: int, measured: int) -> bool:
        """Record one probe; True when it went past the target by at most the slack."""
        if measured < self.target:
            self.short = max(self.short, chars)
            return False
        self.past = chars if self.past is None else min(self.past, chars)
        if self.best is None or measured < self.best[0]:
            self.best = (measured, chars)
        return measured <= self.target + SLACK_TOKENS

    def inside(self, guess: int) -> int:
        """`guess` when it lies inside the bracket, else the bracket's middle."""
        upper = self.past if self.past is not None else guess + 1
        return guess if self.short < guess < upper else (self.short + upper) // 2


# ── Checking the cache ──


async def _verify(model, tools, rules: str, system: str,
                  found: Calibration) -> tuple[str, Calibration]:
    """`system` when a new conversation gets a whole block of it from the
    cache, else `rules` alone: an unverified filling only costs tokens.

    `found` carries the key, the filling and the block; its token counts
    come from this check.
    """
    # A different message, as a new conversation sends: the block must come from the cache.
    check = await _probe(model, tools, system, "Wie spät ist es?")
    verified = check.cached_tokens >= found.block
    result = Calibration(found.key, found.fill_chars, found.block, check.prompt_tokens,
                         check.cached_tokens, verified)
    if not verified:
        _log.warning("calibration: a new conversation got %s of %s tokens from the cache; "
                     "filling dropped", check.cached_tokens, check.prompt_tokens)
        return rules, result
    _log.info("calibration: shared part %s -> %s tokens, %s from the cache",
              found.static_tokens, check.prompt_tokens, check.cached_tokens)
    return system, result


# ── Probing ──


async def _probe(model, tools: list[dict], system: str, message: str):
    """One request with the shared part and a short message; one token back."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": message}]
    return (await model.probe(messages, tools)).usage
