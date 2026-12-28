"""The template variables of the AI: `{ai_openai_url}` and the others from `[ai]`."""

from __future__ import annotations

import json

from .. import caddy
from ..ai.routes import AI_EXTERNAL, ai_off
from ..ai.server import openai_key
from ..ai.voice import speech_server, transcription_server, voice_table
from ..host_address import for_containers
from ..profile import speech_is_off


def ai_vars(stack) -> dict:
    """`[ai]`: the servers, their keys and the models.

    Without an AI (`AI_OFF`) every address and upstream is empty, because
    nothing may ask a server where nothing answers. The bots read the flag
    `{ai_off}`, never an empty address. An address that containers cannot use
    stays as it is (`stack.host_address`). A hand-edited `[ai]` then stops no
    command, and no client falls back to another server.
    """
    config = stack.config
    ai, off = config.get("ai", {}), ai_off(config)
    url = "" if off else stack._cfg("ai", "openai_url", "http://localhost:8000/v1")
    key = openai_key(ai, stack.secrets.get("", "AI_API_KEY"))
    heard = transcription_server(ai, url, key, ai_off=off, speech_off=speech_is_off(config))
    speech_url, speech_key = ("", "") if off else speech_server(ai, stack._cfg("ai", "openai_url"), key)
    model = stack._cfg("ai", "default")
    return {
        "ai_off":                "true" if off else "",
        "ai_openai_url":         url,
        "ai_openai_url_docker":  for_containers(url),
        "ai_openai_key":         key,
        "ai_whisper_url":        heard.url,
        "ai_whisper_url_docker": for_containers(heard.url),
        "ai_whisper_key":        heard.key,
        "ai_speech_url":         speech_url,
        "ai_speech_url_docker":  for_containers(speech_url),
        "ai_speech_key":         speech_key,
        # Where the proxy sends `openai.<domain>` and `stt.<domain>`.
        "ai_openai_upstream":    caddy.upstream(url),
        "ai_whisper_upstream":   caddy.upstream(heard.upstream),
        # `[ai.voices]` over the stack's own, as `stack.ai.voice.voices` reads them.
        "ai_speech_voices_json": json.dumps(voice_table(ai.get("voices"))),
        # Set only when the AI is served elsewhere: the ai stacklet's `remote`.
        "ai_remote_url":         url if stack._cfg("ai", "provider") == AI_EXTERNAL else "",
        # OpenAI's name. Other servers name their speech models and refuse
        # any other. whisper.cpp ignores it.
        "ai_whisper_model":      stack._cfg("ai", "whisper_model") or "whisper-1",
        "ai_language":           stack._cfg("ai", "language", "en"),
        "ai_default_model":      model,
        "ai_default_model_short": model.rsplit("/", 1)[-1],
        # A model per bot or task, as `stack.ai.models` reads it.
        "ai_models_json":        json.dumps(ai["models"]) if ai.get("models") else "",
    }
