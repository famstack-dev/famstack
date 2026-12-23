"""The `Speaker` port on the Mac: `stack ai say --no-wait` on the room speaker.

`MacSpeaker` implements `familiar.Speaker`. Voice mode and `aloud` give it
each sentence to say (`familiar.presence`). It returns once playback
starts. Then the next sentence can synthesize while this one plays.

    speaker = MacSpeaker(api)
    await speaker.say("On it.", "en")

The language chooses the voice for short phrases such as fillers. A
two-word phrase is too short for the speech server to tell its language.
"""

from __future__ import annotations

import re
import time

from loguru import logger

from .stack_api import StackAPI

__all__ = ["MacSpeaker"]

# How `ai say` names the voice it speaks with: "Speaking as stacky-de...".
_SPOKE_AS = re.compile(r"Speaking as (\S+?)\.{3}")


class MacSpeaker:
    """The `Speaker` port: `stack ai say` on the Mac, returning once playback starts.

    Returning on start lets the next sentence synthesize while this one plays.
    Passing `language` chooses the voice for short phrases such as fillers.

        speaker = MacSpeaker(api)
        await speaker.say("Will do.", "en")
    """

    def __init__(self, api: StackAPI):
        self.api = api

    async def say(self, text: str, language: str) -> None:
        """Speak `text` in `language` on the Mac speaker. Raises on non-zero exit."""
        started = time.monotonic()
        logger.info("[agent] aloud: speaking {} chars", len(text))
        output, code = await self.api.run(
            ["ai", "say", "--no-wait", *(["--language", language] if language else []), text])
        if code:
            raise RuntimeError(output.strip() or f"ai say exited {code}")
        voice = _SPOKE_AS.search(output)
        logger.info("[agent] aloud: playing after {:.1f} s, language {}, voice {}",
                    time.monotonic() - started, language or "(its own)",
                    voice.group(1) if voice else "(not reported)")
