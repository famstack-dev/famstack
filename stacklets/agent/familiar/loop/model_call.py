"""One model call of a turn: streamed, timed, and asked once more when it breaks off.

Every call streams, because the record times the first token. Nothing of a
reply reaches anyone before it is complete (`familiar.loop.loop`, point 6).
The engine has broken off replies in the middle of a tool call. Therefore a
call that breaks off is asked once more, plainly. A second failure fails
the turn.

    reply = await call_model(model, prompt, talk, timeout=300.0, deadline=None)
    talk.append(reply.message, details=details_of(model, reply))
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..kernel import Pace
from ..model import Done, Model, Reply
from ..sessions import Conversation, Prompt, usage_record

__all__ = ["call_model", "details_of"]

# The log lines keep the loop's name, which the operators know.
_log = logging.getLogger("agent.loop")


async def call_model(model: Model, prompt: Prompt, conversation: Conversation,
                     timeout: float | None, deadline: float | None,
                     pace: Pace | None = None) -> Reply:
    """One model call, streamed so the engine's time to the first token is measured.

    The engine has broken off replies in the middle of a tool call ("500
    incomplete_tool_call"), streamed and plain. No tool has run by then,
    because tools run only once a reply is complete. For that reason, the
    call is asked once more, plainly. A second failure fails the turn. A
    call that takes longer than `timeout` seconds counts as broken off. A
    call that passes the turn's `deadline` counts too.

    With a `pace` in the background, each of the two calls first waits for
    the foreground turns. That wait does not count against `timeout`. The
    pace's own deadline then replaces `deadline`.
    """
    pace = pace or Pace()
    await pace.my_turn()
    try:
        return await asyncio.wait_for(_streamed(model, prompt, conversation),
                                      _time_left(timeout, pace.deadline or deadline))
    except Exception as e:
        _log.warning("the model server broke off a reply (%r); asking again", e)
        await pace.my_turn()
        return await asyncio.wait_for(
            model.reply(prompt.request(conversation), prompt.tool_list),
            _time_left(timeout, pace.deadline or deadline))


def details_of(model: Model, reply: Reply) -> dict:
    """What the record keeps about a model's message besides the message.

        details_of(model, reply)
        # {"provider": "openai-compatible", "model": "Qwen3.6-35B-A3B", "finish": "stop",
        #  "usage": {...}, "timing": {"firstTokenMs": 410, "totalMs": 2100}}
    """
    return {"provider": "openai-compatible", "model": model.model, "finish": reply.finish,
            "usage": usage_record(reply.usage),
            "timing": {"firstTokenMs": reply.usage.first_token_ms, "totalMs": reply.usage.total_ms}}


# ── Time and stream ──

def _time_left(timeout: float | None, deadline: float | None) -> float | None:
    """The time a model call may take: `timeout`, and no longer than the turn has left.

    >>> _time_left(300.0, None)
    300.0
    >>> _time_left(None, None) is None
    True
    """
    if deadline is None:
        return timeout
    left = max(deadline - time.monotonic(), 0.0)
    return left if timeout is None else min(timeout, left)


async def _streamed(model: Model, prompt: Prompt, conversation: Conversation) -> Reply:
    """The streamed reply, whole: nothing of it reaches anyone before it is complete."""
    async for event in model.stream(prompt.request(conversation), prompt.tool_list):
        if isinstance(event, Done):
            return event.reply
    raise RuntimeError("the stream ended without its reply")
