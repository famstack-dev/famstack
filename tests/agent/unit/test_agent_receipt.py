"""A turn that changed something ends with a receipt, one line for each change.

The model's text only claims what happened. The receipt comes from the
commands that worked, and stands under that text in the chat. The house does
not hear it, and the model never reads it.

Whole turns run through the loop with a scripted model and stack, as in
`test_agent_changes`. The thread test runs the bot as the bot runner loads it.
"""

from __future__ import annotations

import pytest

from .matrix_bot import AGENT, DIRECT
from .test_agent_changes import ADD, REFUSED, VOICE, Model, Stack, _turn
from .test_agent_matrix import _in_thread

TICK = "$ memory list tick groceries"
DONE = "All done."


def _receipt(outcome) -> list[str]:
    """The receipt's lines in the message the chat shows."""
    return [line for line in outcome.text.splitlines() if line.startswith("✓ ")]


@VOICE
async def test_a_tick_that_worked_is_under_the_models_text_and_not_spoken(voice):
    outcome, said, _ = await _turn(Model(f"{TICK} Eier", "Ist erledigt."), Stack(), voice=voice,
                                   language="de", message="Eier haben wir")

    assert outcome.text == "Ist erledigt.\n\n✓ Eier ist abgehakt."
    if voice:
        assert said == ["Ist erledigt."]


@pytest.mark.parametrize("commands, lines", [
    (f"{TICK} Eggs\n{TICK} Milk", ["✓ Eggs and Milk are ticked off."]),
    (f"{TICK} Eggs\n{ADD}", ["✓ Eggs is ticked off.", "✓ Coffee is on the Shopping list."]),
    ("$ hue on kitchen", ["✓ hue on kitchen"]),
    ("$ stack hue on kitchen", ["✓ hue on kitchen"]),
    ("$ hue on kitchen\n$ hue on hall", ["✓ hue on kitchen", "✓ hue on hall"]),
    ("$ memory list add Coffee --topic groceries\n$ memory list add Nails --topic hardware",
     ["✓ memory list add Coffee --topic groceries", "✓ memory list add Nails --topic hardware"]),
    ("$ memory list move groceries Eggs --to market", ["✓ memory list move groceries Eggs --to market"]),
    ("$ memory list create camping --title Camping", ["✓ memory list create camping --title Camping"]),
    ("$ memory list set groceries --title Food", ["✓ memory list set groceries --title Food"]),
    ("$ memory list reset camping", ["✓ memory list reset camping"]),
    ('$ ai say "Dinner is ready"', []),
], ids=["two items of one list", "two kinds of change", "no sentence of its own",
        "the tool's name in front", "two without a sentence", "a list the sentence cannot name",
        "a moved item", "a new list", "a list's details", "a reset list",
        "an empty sentence"])
async def test_each_change_that_worked_has_its_line(commands, lines):
    outcome, _, _ = await _turn(Model(commands, DONE), Stack(), voice=False)

    assert _receipt(outcome) == lines


@VOICE
@pytest.mark.parametrize("replies, message", [
    (["Ticked eggs.", "Ticked eggs."], "Thanks"),
    (["$ memory find eggs", "Two cards."], "Find the eggs"),
    (["Hello Marge."], "Hello"),
], ids=["a claim without a command", "only a read", "no command"])
async def test_a_turn_without_a_change_has_no_receipt(replies, message, voice):
    outcome, _, _ = await _turn(Model(*replies), Stack(), voice=voice, message=message)

    assert outcome.text == replies[-1]


@pytest.mark.parametrize("read", [
    "kettle status", "hue status", "hue status kitchen", "memory history groceries",
    "core schedule log remind-homer-8753b8",
], ids=["a command without an entry", "a read entry", "words the read entry does not take",
        "a folder's history", "a schedule's log"])
async def test_a_read_has_no_line_next_to_a_change(read):
    """Given a turn that reads and changes, then only the change is listed. A tick on a
    read tells the person that something changed."""
    outcome, _, _ = await _turn(Model(f"$ {read}\n$ hue on kitchen", DONE), Stack(), voice=False)

    assert _receipt(outcome) == ["✓ hue on kitchen"]


async def test_a_repaired_failure_has_no_line_of_its_own():
    stack = Stack(memory_list_add_shopping=("✗ no list has had 'shopping'", 1))

    outcome, _, _ = await _turn(Model("$ memory list add shopping Coffee", ADD, DONE), stack,
                                voice=False)

    assert outcome.text == f"{DONE}\n\n✓ Coffee is on the Shopping list."


async def test_a_failure_replaces_the_answer_and_tells_each_change_once():
    stack = Stack(memory_list_add_groceries_Batteries=REFUSED)

    outcome, _, _ = await _turn(Model(f"{ADD}\n$ memory list add groceries Batteries", DONE),
                                stack, voice=False)

    assert _receipt(outcome) == [] and DONE not in outcome.text
    assert outcome.text.count("Coffee is on the Shopping list.") == 1


async def test_the_model_never_reads_the_receipt():
    _, _, talk = await _turn(Model(f"{TICK} Eggs", DONE), Stack(), voice=False)

    assert talk.messages[-1]["content"] == DONE
    assert not any("✓" in (m.get("content") or "") for m in talk.messages)


async def test_a_thread_on_an_answer_starts_without_its_receipt(bot, homeserver, model_server):
    homeserver.events["$root"] = {
        "type": "m.room.message", "sender": AGENT, "event_id": "$root",
        "origin_server_ts": 1_760_000_000_000, "content": {
            "msgtype": "m.text",
            "body": "Both are done.\n\n✓ Eggs is ticked off.\n\n✓ hue on kitchen"}}
    model_server.answers("Yes.")

    await bot.bot._dispatch(DIRECT, _in_thread(DIRECT, 1_760_000_004_000, "really?", "$root"))

    answers = [m["content"] for m in model_server.requests[-1]["messages"]
               if m["role"] == "assistant"]
    assert answers == ["Both are done."]
