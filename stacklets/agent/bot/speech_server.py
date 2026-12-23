"""famstack's speech server, as the chat's voice messages use it.

`SpeechServer` turns a text into Ogg Opus audio, in the voice for its
language. The address and the key come from the environment that `stack
up agent` renders (`SPEECH_URL`, `SPEECH_KEY`, else the AI server's), and
the voices from `SPEECH_VOICES_JSON`.

    server = SpeechServer.from_env()
    audio = await server.synthesize("Hello Homer", "en", http)   # b"OggS..."

A server without the voice for a language answers HTTP 404. Then the
house voice speaks, because a voice message in the house voice is better
than none.
"""

from __future__ import annotations

import json
import os

import aiohttp
from loguru import logger
from stack.ai.language import language_code
from stack.ai.voice import Voice, speech_request, speech_server, voice_for, voices

__all__ = ["SPEECH_TIMEOUT_SECONDS", "SpeechServer", "house_language"]

# How long a voice message may take to synthesize before giving up.
SPEECH_TIMEOUT_SECONDS = 90


class SpeechServer:
    """The speech server's address and key, and the one request a voice message needs.

        server = SpeechServer(("http://stack-ai-speech:8000", ""))
        await server.synthesize("Dinner is ready.", "en", http)
    """

    def __init__(self, address: tuple[str, str]):
        self.address = address

    @classmethod
    def from_env(cls) -> SpeechServer:
        """The speech server the environment names, else the AI server."""
        return cls(speech_server(
            {"speech_url": os.environ.get("SPEECH_URL", ""),
             "speech_key": os.environ.get("SPEECH_KEY", "")},
            os.environ.get("OPENAI_URL", ""),
            os.environ.get("OPENAI_KEY", ""),
        ))

    async def synthesize(self, text: str, language: str, http: aiohttp.ClientSession) -> bytes:
        """Synthesize `text` as Ogg Opus, falling back to the house voice on HTTP 404.

        Raises on any other HTTP error and on an empty answer.
        """
        table = voices(json.loads(os.environ.get("SPEECH_VOICES_JSON") or "null"))
        voice, house = voice_for(table, language), voice_for(table, house_language())
        try:
            return await self._audio(text, voice, http)
        except aiohttp.ClientResponseError as e:
            if e.status != 404 or voice == house:
                raise
            logger.info("[agent] speech server has no {}: the house voice speaks", voice.model)
            return await self._audio(text, house, http)

    async def _audio(self, text: str, voice: Voice, http: aiohttp.ClientSession) -> bytes:
        """Request Ogg Opus bytes from the speech server; raise on failure or empty body."""
        url, key = self.address
        async with http.post(
                f"{url}/v1/audio/speech",
                timeout=aiohttp.ClientTimeout(total=SPEECH_TIMEOUT_SECONDS),
                json=speech_request(text, voice, response_format="opus"),
                headers={"Authorization": f"Bearer {key}"} if key else None) as resp:
            resp.raise_for_status()
            audio = await resp.read()
        if not audio:
            raise RuntimeError("the speech server sent no audio")
        return audio


def house_language() -> str:
    """The household's two-letter language code from `LANGUAGE`, or "".

        house_language()     # "de" with LANGUAGE=de
    """
    return language_code(os.environ.get("LANGUAGE", ""))
