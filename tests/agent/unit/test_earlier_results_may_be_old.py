"""A follow-up message tells the model that earlier results may be old.

Another person can change a list between two questions of a conversation.
Without the note, the model answers from the result it read before. These
cases run whole turns through the loop with a scripted model and a scripted
stack. They pin what the model and the person read, and what the
room's conversation keeps.
"""

from __future__ import annotations

import json

from stacklets.agent.familiar.loop import EARLIER_RESULTS_NOTE
from stacklets.agent.familiar.sessions import Conversation

from .test_agent_changes import Model, Stack, _turn

SHOW = "$ memory list show groceries"
ASKED = "Do we still need skyr?"
OPEN = "Skyr is still on the list."


class Listening(Model):
    """The scripted model. It keeps the messages of each request."""

    def __init__(self, *replies: str):
        super().__init__(*replies)
        self.requests: list[list[dict]] = []

    async def stream(self, messages, tools):
        self.requests.append(list(messages))
        async for event in super().stream(messages, tools):
            yield event


def _notes(messages: list[dict]) -> list[str]:
    return [m["content"] for m in messages
            if m["role"] == "user" and m["content"].startswith(EARLIER_RESULTS_NOTE)]


async def _ask(talk: Conversation, *replies: str, message=ASKED, language="en"):
    model = Listening(*replies)
    outcome, _, _ = await _turn(model, Stack(memory_list_show=("- [ ] Skyr", 0)), voice=False,
                                message=message, language=language, talk=talk)
    return outcome, model.requests


async def test_the_first_message_has_no_note():
    """The results of the turn itself are fresh."""
    _, requests = await _ask(Conversation(None), SHOW, OPEN)

    assert len(requests) == 2 and [_notes(r) for r in requests] == [[], []]


async def test_a_follow_up_after_a_result_carries_the_note():
    """The note comes last, right after the person's message, and once a turn."""
    talk = Conversation(None)
    await _ask(talk, SHOW, OPEN)

    outcome, requests = await _ask(talk, SHOW, "No, there is some at home.")

    said, note = requests[0][-2:]
    assert said["content"] == f"Marge: {ASKED}" and _notes([note])
    assert [len(_notes(r)) for r in requests] == [1, 1]
    assert outcome.text == "No, there is some at home."


async def test_the_note_asks_for_the_language_of_the_message():
    """An English note must not turn the answer to a German message."""
    talk = Conversation(None)
    await _ask(talk, SHOW, OPEN)

    _, requests = await _ask(talk, "Ja.", message="Brauchen wir noch Skyr?", language="de")

    assert requests[0][-1]["content"].endswith("(Answer marge in German.)")


async def test_a_conversation_without_results_has_no_note():
    talk = Conversation(None)
    await _ask(talk, "Hello Marge.", message="Hello")

    _, requests = await _ask(talk, "You are welcome.", message="Thanks!")

    assert _notes(requests[0]) == []


async def test_the_note_is_kept_as_the_runtimes(tmp_path):
    """The file tells the note from what Marge typed. A conversation read
    again has the same messages, thus the engine's cache still serves it."""
    talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")
    await _ask(talk, SHOW, OPEN)
    await _ask(talk, SHOW, OPEN)

    [path] = tmp_path.glob("*.jsonl")
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    typed = [e for e in entries if e["type"] == "message" and e["message"]["role"] == "user"]
    [note] = [e for e in entries if e["type"] == "custom_message"]
    assert len(typed) == 2 and note["customType"] == "famstack.earlier-results"
    assert Conversation.open(tmp_path, "!kitchen:simpson", "famstack").messages == talk.messages
