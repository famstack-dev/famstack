"""Model client, model profiles and image preparation at the bottom of the stack.

This package talks to an OpenAI-compatible inference server, picks per-model
request options (`ModelProfile`) and resizes photos into JPEG data URLs for
vision turns.

    from familiar.model import Model, images, profile_for

    model = Model(client, "Qwen3.6-35B-A3B")
    profile = profile_for(model.model)
    data_url = images.as_data_url(photo_bytes)

This package exists to keep wire formats and model quirks isolated from the
engine. It imports no other `familiar` package. Other packages import only the
names listed in `__all__`.
"""

from __future__ import annotations

from .images import JPEG_QUALITY, LONG_SIDE, as_data_url
from .model import (
    PROBE_CALL_TOKENS,
    Done,
    Event,
    Model,
    Reply,
    TextDelta,
    ToolCall,
    Usage,
    answer_in,
)
from .model_profiles import PLAIN, PROFILES, ModelProfile, profile_for

__all__ = [
    "JPEG_QUALITY",
    "LONG_SIDE",
    "PLAIN",
    "PROBE_CALL_TOKENS",
    "PROFILES",
    "Done",
    "Event",
    "Model",
    "ModelProfile",
    "Reply",
    "TextDelta",
    "ToolCall",
    "Usage",
    "answer_in",
    "as_data_url",
    "profile_for",
]
