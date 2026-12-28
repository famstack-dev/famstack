"""One turn of a chat in which the model may call tools.

    llm = LLM.from_env(max_retries=0)
    reply = await ask_with_tools(llm, messages, TOOLS, model="Qwen3.6-35B", max_tokens=1500)
    reply.calls       # (ToolCall(id="call-0", name="search", arguments='{"query": "notice"}'),)
    messages.append(reply.message)
    messages.append(reply.calls[0].result("page 47: ..."))

`LLM.complete` and `LLM.converse` return text only. This module sends the same
request through the same client and also returns the calls. The caller runs the
tools and decides when the loop ends. An error of the server is one of the
client's typed errors (`LLMError`).

Container only, like `stack.ai.client`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .client import LLM, LLMUnavailableError

__all__ = ["Reply", "ToolCall", "ask_with_tools"]


@dataclass(frozen=True)
class ToolCall:
    """A call the model asks for. `arguments` is JSON as the model wrote it, and it can be broken."""

    id: str
    name: str
    arguments: str

    def result(self, text: str) -> dict:
        """The message that tells the model what the call gave."""
        return {"role": "tool", "tool_call_id": self.id, "content": text}


@dataclass(frozen=True)
class Reply:
    """What the model answered: a text, or calls, or both."""

    text: str
    calls: tuple[ToolCall, ...] = ()

    @property
    def message(self) -> dict:
        """The reply as the chat's next message."""
        said: dict = {"role": "assistant", "content": self.text}
        if self.calls:
            said["tool_calls"] = [{"id": c.id, "type": "function",
                                   "function": {"name": c.name, "arguments": c.arguments}}
                                  for c in self.calls]
        return said


async def ask_with_tools(llm: LLM, messages: list[dict], tools: list[dict], *,
                         model: str, max_tokens: int) -> Reply:
    """The model's next reply to `messages`. With no `tools` it can only answer.

    `model` is the server's name for it, because the caller has already chosen one.
    The temperature is 0: the same document and question should give the same answer.
    """
    settings: dict = {"max_tokens": max_tokens, "temperature": 0}
    if tools:
        settings["tools"] = tools
    response = await llm._create(model, messages, settings)
    # A server that has begun to answer can only report an error in the body, with HTTP 200.
    if not response.choices:
        reason = (response.model_extra or {}).get("error")
        raise LLMUnavailableError(f"{model} gave no answer: {str(reason)[:200]}")
    said = response.choices[0].message
    return Reply(said.content or "", tuple(
        ToolCall(c.id, c.function.name, c.function.arguments or "") for c in said.tool_calls or ()))
