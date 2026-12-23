"""The adapter's clients of the AI server: the engine's model and the photo reader.

Both talk to the one OpenAI-compatible address that `stack up agent`
renders (`OPENAI_URL`, `OPENAI_KEY`), through one client. The model for
the agent's role comes from the stack's model table (`ROLE`).

    models = ModelClients.from_env(Path("/data/agent/familiar/stacky"))
    models.model       # familiar's OpenAIModel, for the engine's turns
    models.vision      # the stack's LLM, which knows whether the model reads photos

The photo reader keeps what it learned about the model in
`model-capabilities.json` in the records. Because of this, a restart does
not ask again.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from openai import AsyncOpenAI
from stack.ai.client import LLM, ModelCapabilities
from stack.ai.models import resolve_model

from ..familiar import OpenAIModel

__all__ = ["ROLE", "ModelClients"]

ROLE = "agent-bot/agent"


@dataclass(frozen=True)
class ModelClients:
    """The engine's model and the photo reader, over one client of the AI server.

        ModelClients.from_env(records).model.model    # "gemma-4-12b", from the model table
    """

    model: OpenAIModel
    vision: LLM

    @classmethod
    def from_env(cls, records: Path) -> ModelClients:
        """Both clients for the address and key in the environment. Makes no request."""
        client = AsyncOpenAI(base_url=os.environ.get("OPENAI_URL", "").rstrip("/"),
                             api_key=os.environ.get("OPENAI_KEY") or "none",
                             timeout=300.0, max_retries=1)
        return cls(OpenAIModel(client, resolve_model(ROLE)),
                   LLM(client, capabilities=ModelCapabilities(
                       path=records / "model-capabilities.json")))
