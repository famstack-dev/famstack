"""Prompt cache: calibration and room warm-up for local inference.

A local inference server reuses cached prompt prefixes only while their
leading bytes stay identical and align with cache blocks. This package fills
the shared prompt to a block boundary with stable context. It warms recent
conversations at start and compacts quiet conversations before warming them
again.

    from familiar.cache import PromptCache

    cache = PromptCache(model, base_prompt, records_dir, context=context,
                        busy=conversations.busy, namespace="famstack", tool="stack",
                        budget=16_000, limit=24_000, quiet=900)
    await cache.start()
    readiness = cache.ready(conversation)

This package exists because calibration and warm-up work together to keep the
first-token wait near two seconds instead of thirty. It depends only on
`familiar.sessions` at runtime and `familiar.kernel` for type annotations.
Other packages import only the names listed in `__all__`.
"""

from __future__ import annotations

from .calibration import MARGIN_TOKENS, SLACK_TOKENS, Calibration, calibrate, fill, key_of
from .prompt_cache import PromptCache
from .shared_context import CONTEXT_RETRY_SECONDS
from .warmup import RECENT_SECONDS, WARM_ROOMS, Readiness, Warmer, compaction_due, warm

__all__ = [
    "CONTEXT_RETRY_SECONDS",
    "MARGIN_TOKENS",
    "RECENT_SECONDS",
    "SLACK_TOKENS",
    "WARM_ROOMS",
    "Calibration",
    "PromptCache",
    "Readiness",
    "Warmer",
    "calibrate",
    "compaction_due",
    "fill",
    "key_of",
    "warm",
]
