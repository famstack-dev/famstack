"""One turn of the agent: the loop pi runs, sized for a local model.

Copied from pi's `runLoop` (`packages/agent/src/agent-loop.ts`), which the
Claude and OpenAI agent SDKs and Qwen-Agent agree with:

1. Send the conversation to the model.
2. A reply without tool calls is the answer. The turn ends.
3. Otherwise run every tool call in the reply. Append the results in call
   order, and go to 1. Calls that only read run at the same time. One
   call that changes something makes them all run in order.
4. A reply cut off by the output limit may carry truncated arguments.
   Because of this, its tool calls are answered with an error instead of
   run (pi: `failToolCallsFromTruncatedMessage`).
5. A failing tool is an answer for the model, never an exception. The
   record marks its result as an error.
6. The answer reaches the plugins once (`Plugin.answer_ready`). This
   happens when the reply is complete and asks for no tool, after every
   rewrite. Text written next to a command was spoken before the command
   ran. It could claim what then failed ("Donuts are on the list").
   A rewrite after speaking made the house hear the answer twice.
   Every call streams, because the record times the first token.
7. With a `reporter`, the runtime tells the failures
   (`familiar.toolbox.changes`). The model confirms what worked. A failure the model did not
   repair is the answer, with the command's reason. The model's text is
   then neither spoken nor sent, because the model once claimed a failed
   add as done.

   A change that worked is the model's to confirm, in its
   answer. The runtime does not tell it too. When it did, the model said it
   again every time. Confirming after a tool result is what the model was
   trained to do.

   Sometimes the model's text is not the answer: a failure, the
   cap, a stuck round or a failed turn. The runtime then tells the
   changes that worked as well. It does the same when the text is empty.

   Each failure is in the answer once. Sometimes all calls of a round
   repeat a failure with the same reason. That round ends the turn
   (`Changes.stuck`), because the model would only repeat it up to the cap. A change
   the stack refuses because several items fit its name ends the turn the same
   way, with the runtime's question as the answer. Left to the model, it
   picked one of the items in the same turn. That later success counted
   as the repair.

   Without a reporter, the model's text is the whole answer.
8. Some replies have no tool calls and their text is only command lines.
   Such text is the call the model meant (`Tools.written`,
   `familiar.loop.written_commands`). It runs as a call to `stack`. The conversation keeps it as that call, never as
   answer text.
   Kept as text, the model read its own command line as an answer and
   wrote it again in every later turn of the room.

   A line
   can echo one already run, in this turn or as the conversation's last
   change before it. Such a line does not run again and is not posted.
   The model repeats what it just did as its answer, and a "Thanks!" would
   add the item again. The turn answers with nothing, or what the runtime told.
9. With a `reporter`, an answer can claim or promise a change in a turn
   whose commands changed nothing. It goes back to the model once, with a
   note from the runtime (`Changes.disprove`, `CLAIM_NOTE`). The person gets
   only the next answer, whatever it says.
10. A follow-up message in a conversation with earlier tool results gets a
   note from the runtime (`EARLIER_RESULTS_NOTE`). Someone else may have
   changed a list since, and the model would answer from the old result.
   The note comes after the message, because then nothing earlier moves.

    talk = Conversation.open(folder, "!kitchen:simpson")
    talk.say("Marge", "Put donuts on the shopping list.")
    result = await run_turn(model, tools, prompt, talk, Turn(person="marge", room="!kitchen:simpson",
                            language="en"), plugins=plugins, reporter=reporter)
    result.told, result.answer     # ([], "Donuts are on the shopping list now.")
    result.spoken                  # True with voice mode: the bot marks the chat 🔊

The result is channel-neutral: the Matrix bot builds its message from
`TurnResult.text` and marks it spoken (principle 5: the loop knows no
channel).

A turn has a cap, because each model call costs seconds on the family's
server. pi has no cap. The OpenAI Agents SDK stops at 10, Qwen-Agent at
20. At the cap the turn ends with a plain answer instead of an error.

A model call that breaks off is asked once more, plainly
(`familiar.loop.model_call`). A call that does
not answer within `timeout` counts as broken off. A turn with a
`deadline` gives each call only the time left before it. Thus the turn
ends while the channel still waits for it.

A second failure ends the turn with `TurnFailed`, which carries what the
turn did before. No model confirms the changes that worked. The runtime
tells them, and the channel delivers them.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace

from ..kernel import LANGUAGES, Plugins, Turn, TurnFailed, TurnResult
from ..model import Model, Reply
from ..sessions import NOTE_HEAD, Conversation, Prompt, starts_turn
from ..toolbox import Changes, Reporter, Result, Tools
from .model_call import call_model, details_of
from .written_commands import as_meant

__all__ = ["CAP_ANSWER", "CLAIM_NOTE", "EARLIER_RESULTS_NOTE", "MAX_CALLS", "TRUNCATED", "StepHook",
           "already_told", "run_turn"]

MAX_CALLS = 8

# What the turn answers at the cap, in the turn's language (`phrases/<language>.toml`).
CAP_ANSWER = LANGUAGES.text("cap", "en")

TRUNCATED = ("Error: your reply was cut off by the output limit, so this call was "
             "not run. Send it again, shorter.")

# What the model reads when its answer claims a change that no command made.
CLAIM_NOTE = (f"{NOTE_HEAD}no command changed anything in this turn, but your answer says that "
              "something was or will be changed. If the person asked for a change or reported "
              "one, call the tool now. If your answer only reports what a list or the calendar "
              "holds, or an earlier change, write it again unchanged. In any other case, write "
              "only your answer to the person again, without saying so. Do not mention this note.)")

# What the model reads after a follow-up message, once the conversation has tool results.
EARLIER_RESULTS_NOTE = (f"{NOTE_HEAD}someone else may have changed the lists, the calendar and the "
                        "cards since your earlier answers. If this message is about one of them, "
                        "call the tool and read it again now, before you answer. Do not answer "
                        "from an earlier result. Do not mention this note.)")

# Called after each model reply that asked for tools, with the reply and
# the results.
StepHook = Callable[[Reply, list[str]], Awaitable[None]]


async def run_turn(model: Model, tools: Tools, prompt: Prompt, conversation: Conversation,
                   turn: Turn, *, on_step: StepHook | None = None,
                   plugins: Plugins | None = None, reporter: Reporter | None = None,
                   told: Sequence[str] = (), max_calls: int = MAX_CALLS,
                   timeout: float | None = None, deadline: float | None = None) -> TurnResult:
    """Answer the last message of `conversation`, appending everything said.

    With a `reporter`, the runtime tells the failures (point 7).

    `told` are sentences the runtime tells before the model answers (a
    courtesy, `familiar.presence.courtesy`). They are said at once, first in
    the answer. The message's context should carry `already_told(told)`.
    `timeout` bounds each model call, in seconds. `deadline`
    (`time.monotonic`) bounds the whole turn. Raises `TurnFailed` when the model fails twice in a row or
    the deadline passes.

        talk.say("Marge", "Put donuts on the shopping list.")
        result = await run_turn(model, tools, prompt, talk, turn, reporter=reporter)
        result.text        # "Donuts are on the shopping list now."
    """
    plugins = plugins or Plugins()
    result = TurnResult(answer="", told=list(told))
    changes = reporter.turn(turn.language) if reporter else None
    await plugins.agent_start(turn)
    for sentence in told:
        await plugins.told(sentence, turn)
    try:
        return await _turn(model, tools, prompt, conversation, turn, result, plugins,
                           on_step, max_calls, changes, timeout, deadline)
    except Exception as e:
        # No model confirms what the turn did: it is told, and the channel delivers it
        # with the failure.
        worked = changes.confirmations() if changes else []
        for sentence in worked:
            await plugins.told(sentence, turn)
        result.told += worked
        raise TurnFailed(result) from e
    finally:
        if changes:
            result.changes = changes.record()
        await plugins.agent_end(result, turn)


def already_told(sentences: Sequence[str]) -> str:
    """The note that tells the model what the runtime already told the person.

    It goes in the message's context, for a courtesy (`familiar.presence.courtesy`).
    It once also went in a tool's result, after a change the runtime had
    told. The model said the change again anyway, every time on the test
    machine. A change that worked is therefore the model's to confirm, and
    no note follows it.

    >>> already_told(["Coffee is on the Shopping list."])
    '(They already heard this from the runtime: Coffee is on the Shopping list. Your answer comes after it: do not say it again, in any words. Write only what they need next, or nothing.)'
    """
    return (f"(They already heard this from the runtime: {' '.join(sentences)} Your answer "
            "comes after it: do not say it again, in any words. Write only what they need "
            "next, or nothing.)")


# ── The turn, step by step ──────────────────────────────────────────────────

async def _turn(model, tools, prompt, conversation, turn, result, plugins, on_step,
                max_calls, changes: Changes | None, timeout: float | None,
                deadline: float | None) -> TurnResult:
    _say_results_may_be_old(conversation, turn)
    sent_back = False
    for call in range(1, max_calls + 1):
        conversation.saw(prompt.system, prompt.tool_list)
        reply = as_meant(await call_model(model, prompt, conversation, timeout, deadline), tools,
                         conversation)
        result.calls += 1
        result.usage.append(reply.usage)
        conversation.append(reply.message, details=details_of(model, reply))
        if not reply.tool_calls:
            # The last call's answer stays: with no call left, the cap would replace it.
            if not sent_back and call < max_calls and changes and changes.disprove(reply.text):
                sent_back = True
                conversation.append({"role": "user", "content": CLAIM_NOTE + turn.reminder},
                                    injected=f"{conversation.namespace}.claim-check")
                continue
            await _answer(result, reply.text, changes, plugins, turn)
            return result
        if await _round(reply, tools, conversation, turn, plugins, changes, on_step):
            # The sentences only, because the reasons are in the results above.
            # Usage text kept as the bot's own words is what the model would copy next.
            failures = " ".join(f.sentence for f in changes.unrepaired())
            return await _end(result, failures,
                              "ambiguous-name" if changes.asking else "repeated-failure",
                              changes, plugins, turn, conversation)
    return await _end(result, LANGUAGES.text("cap", turn.language), "call-cap", changes,
                      plugins, turn, conversation)


def _say_results_may_be_old(conversation: Conversation, turn: Turn) -> None:
    """Append `EARLIER_RESULTS_NOTE` after a message that follows earlier tool results.

    A message answered again after a restart can have its note already. Then
    the note is the last message, which starts no turn, and none is added."""
    *earlier, last = conversation.messages
    if starts_turn(last) and any(m["role"] == "tool" for m in earlier):
        conversation.append({"role": "user", "content": EARLIER_RESULTS_NOTE + turn.reminder},
                            injected=f"{conversation.namespace}.earlier-results")


async def _round(reply: Reply, tools: Tools, conversation: Conversation, turn: Turn,
                 plugins: Plugins, changes: Changes | None, on_step: StepHook | None) -> bool:
    """Run the reply's calls and append their results; whether the round is stuck:
    every line it ran failed again as before (`Changes.stuck`), or a name fit
    several items, which the person is asked (`Changes.asking`). A call that
    could not run counts as one line that is no repeat."""
    await plugins.tool_execution_start(_as_read(reply, tools), turn)
    results = await _results(reply, tools, turn)
    if changes:
        changes.round()
    texts = [plugins.tool_result(c.name, r.text, turn) for c, r in zip(reply.tool_calls, results)]
    for ran in results:
        _note(ran, changes)
    # Each result asks for the language. A list in a text room asks to be shown
    # whole. The results stay in call order: a chat template may pair them with
    # the calls by position.
    for call, ran, text in zip(reply.tool_calls, results, texts):
        whole = not turn.voice_room and not ran.error and tools.shows_whole(call.name,
                                                                          call.arguments)
        conversation.append({"role": "tool", "tool_call_id": call.id,
                             "content": text + (turn.whole if whole else turn.reminder)},
                            details={"isError": ran.error})
    if on_step:
        await on_step(reply, [r.text for r in results])
    return bool(changes) and (changes.asking
                              or changes.stuck(sum(len(r.parts) or 1 for r in results)))


async def _end(result: TurnResult, text: str, why: str, changes: Changes | None,
               plugins: Plugins, turn: Turn, conversation: Conversation) -> TurnResult:
    """End the turn before the model answered: `text` closes the conversation as
    the runtime's message, and the answer is made as for a reply. No model
    confirms the changes that worked, so the runtime tells them."""
    conversation.append({"role": "assistant", "content": text},
                        details={"provider": conversation.namespace, "model": why})
    await _answer(result, text, changes, plugins, turn, by_model=False)
    return result


def _note(ran: Result, changes: Changes | None) -> None:
    """Note each line the call ran, for the turn's end and its record."""
    for line, part in ran.parts if changes else ():
        if not part.noop:
            changes.ran(line, not part.error, part.text, loose=part.loose)


async def _answer(result: TurnResult, text: str, changes: Changes | None, plugins: Plugins,
                  turn: Turn, *, by_model: bool = True) -> None:
    """The turn's answer: the model's text, rewritten and spoken by the plugins.
    It confirms the changes that worked; the runtime does not tell them.

    A failure the model did not repair is the answer instead of its text:
    the runtime tells the changes that worked, then each failure's sentence,
    and the result keeps the command's reason. The changes that worked are
    told too when the model gave no answer (`by_model` False: the cap, a
    stuck round) or an empty one (a reply that only echoed a command),
    because nothing else confirms them.
    """
    result.failed = changes.unrepaired() if changes else []
    if changes and (result.failed or not by_model or not text.strip()):
        worked = changes.confirmations()
        for sentence in worked:
            await plugins.told(sentence, turn)
        result.told += worked
    for failure in result.failed:
        await plugins.told(failure.sentence, turn)
    result.answer = await plugins.message_end("" if result.failed else text, turn)
    result.spoken = await plugins.answer_ready(result.answer, turn)


def _as_read(reply: Reply, tools: Tools) -> Reply:
    """The reply as the plugins read it: each call as the `stack` line it runs.

    The model often writes a call as named fields under the tool's name
    (`stack memory find` with `{"words": "kerzen"}`); a status line and
    voice mode read the line it runs. The conversation keeps the call as
    the model wrote it, so the next request sends the same bytes."""
    calls = []
    for call in reply.tool_calls:
        line = tools.line(call.name, call.arguments or {})
        calls.append(replace(call, name=tools.tool, arguments={"command": line}) if line else call)
    return replace(reply, tool_calls=tuple(calls))


async def _results(reply: Reply, tools: Tools, turn: Turn) -> list[Result]:
    if reply.cut_off:
        return [Result(TRUNCATED, error=True) for _ in reply.tool_calls]
    if any(tools.changes(c.name, c.arguments) for c in reply.tool_calls):
        return [await tools.call(c.name, c.arguments, turn) for c in reply.tool_calls]
    return list(await asyncio.gather(*(tools.call(c.name, c.arguments, turn)
                                       for c in reply.tool_calls)))
