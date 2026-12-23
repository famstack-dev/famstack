"""The prompt every room shares at the start of every request.

The engine's cache serves a request from the bytes of the one before. The
system prompt and the tool list come first in every request. Therefore
they must be the same bytes in every room and every turn.

    prompt = Prompt(tools=tools.schemas, system="# Stacky\\n...")
    prompt.request(talk)       # [{"role": "system", ...}, *talk.messages]
    prompt.fingerprint         # names these bytes, as `Conversation.saw` records them
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .conversation import Conversation

__all__ = ["Prompt", "fingerprint"]


@dataclass(frozen=True)
class Prompt:
    """What every room shares at the start of every request.

    Qwen3.6's template renders `tools` at token 0. Because of this, every
    room and every turn must get the same list in the same order.

        prompt = Prompt(tools=tools.schemas, system="# Stacky\\n...")
        prompt.request(talk)       # [{"role": "system", ...}, *talk.messages]
    """

    tools: tuple[dict, ...]
    system: str

    def request(self, conversation: "Conversation") -> list[dict]:
        """The messages of the conversation's next request: this prompt, then its history."""
        return [{"role": "system", "content": self.system}, *conversation.messages]

    @property
    def tool_list(self) -> list[dict]:
        """The tools, as the request takes them."""
        return list(self.tools)

    @property
    def fingerprint(self) -> str:
        """Names this prompt and these tools: equal for equal bytes, as `saw` records them."""
        return fingerprint(self.system, self.tools)


def fingerprint(system: str, tools: Sequence[dict]) -> str:
    """Names a system prompt and a tool list: equal for equal bytes.

    A conversation records it when the model sees a new prompt
    (`Conversation.saw`). Two prompts that differ in one byte differ here.

        fingerprint("# Stacky", [])   # 16 hex digits, the same on every call
    """
    blob = json.dumps([system, list(tools)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]
