"""A stack can refuse an item name because several items fit it. That ends the
turn. The runtime asks the person which one and names the stack's choices. The
model does not get to pick (`Changes.asking`). The person's next message is a normal
turn that ticks the item they chose.

Whole turns through the loop with a scripted model and stack, as in
`test_agent_changes`: "Milk is done" on a list with Oat milk, Almond milk
and Milk 2%. The model changes items with the `change_list` tool. A scripted
lists service makes a tick, an untick or a remove. It answers with data. With `all` it
changes every name.

Every other change is a command line.
"""

from __future__ import annotations

import json

import pytest

from . import test_agent_changes as changes
from .test_agent_changes import Model, Stack, VOICE

from stacklets.agent.familiar.household import list_tool
from stacklets.agent.familiar.sessions import Conversation

# The stack's own refusal, as famstack pins it in
# `tests/memory/unit/test_memory_list_cli.py`.
# A tick has the same line, worded from the service's data.
LINE = "'Milk' matches several items: \"Oat milk\"; \"Almond milk\"; \"Milk 2%\". " \
       "Name the item more exactly. If every one is meant, add --all to tick every one."
AMBIGUOUS = (f"✗  {LINE}", 1)
QUESTION = "Which one do you mean by Milk: Oat milk, Almond milk or Milk 2%?"
SAID = "Milk 2% is ticked off."


def _list(action: str, *items: str, **fields) -> str:
    """The scripted model's `change_list` call on the groceries."""
    return "? change_list " + json.dumps({"action": action, "list": "groceries", "items": items, **fields})


PICK = _list("tick", "Milk 2%")


def _choices(*names: str) -> list[dict]:
    return [{"name": name, "section": "Dairy", "id": f"id-{n}"} for n, name in enumerate(names)]


_DID = {"tick": "ticked off {} on", "untick": "reopened {} on", "remove": "removed {} from"}


class Lists:
    """The lists service: changes every item but those with a name in `unclear`. `down` fails for these items.
    `refused` is its one answer, when given."""

    def __init__(self, *, unclear: dict[str, list[dict]] | None = None, down: tuple[str, ...] = (),
                 refused: str = ""):
        self.refused = refused
        self.unclear = {"Milk": _choices("Oat milk", "Almond milk", "Milk 2%")} if unclear is None else unclear
        self.down = down
        self.asked: list[tuple[str, list[str], str]] = []

    async def change(self, request, *, person, audience):
        items = request["items"]
        self.asked.append((request["list"], items, person))
        if set(items) & set(self.down):
            raise OSError("the store is down")
        if self.refused:
            return {"refused": self.refused}
        unclear = {} if request.get("all") else self.unclear
        ticked = [item for item in items if item not in unclear]
        ambiguous = {item: unclear[item] for item in items if item in unclear}
        did = _DID[request["action"]].format("; ".join(ticked) or "Bread")
        return {"action": request["action"],
                **({"said": f"{did} Groceries",
                    "after": [{"list": "groceries", "changed": True}]} if ticked or not items else {}),
                **({"ambiguous": ambiguous} if ambiguous else {})}


async def _turn(model: Model, stack: Stack | None = None, lists: Lists | None = None, **how):
    stack = stack or Stack()
    return await changes._turn(model, stack, typed=[list_tool(stack, lists or Lists(), "stack")], **how)


@VOICE
class TestAnAmbiguousNameEndsTheTurnWithTheQuestion:
    async def test_a_model_that_would_pick_never_gets_to(self, voice):
        lists = Lists()
        outcome, said, _ = await _turn(Model(_list("tick", "Milk"), PICK, SAID), lists=lists,
                                       voice=voice, message="Stacky, milk is done")

        assert lists.asked == [("groceries", ["Milk"], "marge")]
        assert outcome.calls == 1 and outcome.text == QUESTION
        assert said == ([QUESTION] if voice else [])

        stack = Stack(memory_list_move=AMBIGUOUS)
        outcome, said, _ = await _turn(Model(_list("move", "Milk", to="market"), PICK, SAID), stack,
                                       voice=voice, message="Stacky, move the milk")

        assert stack.lines == ["memory list move groceries Milk --to market --as marge"]
        assert outcome.calls == 1 and outcome.text == QUESTION
        assert said == ([QUESTION] if voice else [])

    @pytest.mark.parametrize("verb, hint", [
        ("untick", " If every one is meant, set all to untick every one."), ("remove", "")])
    async def test_an_untick_and_a_remove_ask_with_the_sentence_of_a_tick(self, voice, verb, hint):
        """Only a remove has no hint for every one, because a removed item is gone."""
        lists = Lists()
        outcome, said, _ = await _turn(Model(_list(verb, "Milk"), PICK, SAID), lists=lists,
                                       voice=voice, message=f"Stacky, {verb} the milk")

        assert lists.asked == [("groceries", ["Milk"], "marge")]
        assert outcome.calls == 1 and outcome.text == QUESTION and said == ([QUESTION] if voice else [])
        assert outcome.changes[0]["line"] == f"memory list {verb} groceries Milk"
        assert outcome.changes[0]["reason"] == LINE.split(" If every one")[0] + hint

    async def test_the_record_keeps_the_refusal_as_a_failed_change(self, voice):
        outcome, _, _ = await _turn(Model(_list("tick", "Milk"), SAID), voice=voice,
                                    message="Stacky, milk is done")

        assert [c["ok"] for c in outcome.changes] == [False]
        assert outcome.changes[0]["sentence"] == QUESTION

    async def test_the_question_is_asked_in_german_too(self, voice):
        outcome, _, _ = await _turn(Model(_list("tick", "Milk"), SAID), voice=voice, language="de", message="Stacky, Milk ist erledigt")

        assert outcome.text == ("Was genau meinst du mit Milk: "
                                "Oat milk, Almond milk oder Milk 2%?")

    async def test_a_change_that_worked_earlier_is_told_before_the_question(self, voice):
        outcome, _, _ = await _turn(
            Model(f"{_list('tick', 'Bread')}\n{_list('tick', 'Milk')}", SAID),
            voice=voice, message="Stacky, bread and milk are done")

        assert outcome.told and "Bread" in outcome.told[0]
        assert outcome.text == f"{outcome.told[0]}\n\n{QUESTION}"

    async def test_next_to_another_failure_the_question_is_still_asked(self, voice):
        outcome, _, _ = await _turn(
            Model(f"{_list('tick', 'Milk')}\n{_list('tick', 'Coffee')}", SAID),
            lists=Lists(down=("Coffee",)), voice=voice, message="Stacky, milk and coffee are done")

        assert QUESTION in outcome.text and "Coffee" in outcome.text
        assert "the store is down" not in outcome.text, "the person reads no error text"

    async def test_a_read_that_fits_several_things_is_the_models_to_handle(self, voice):
        outcome, _, _ = await _turn(
            Model("$ memory find Milk", "There are three."), Stack(memory_find=AMBIGUOUS),
            voice=voice, message="Stacky, find milk")

        assert outcome.calls == 2 and outcome.text == "There are three."


@VOICE
class TestATickThatLeftOneNameOpen:
    """The service ticks the clear names and gives the unclear one with its items."""

    TICK = _list("tick", "Bread", "Milk", "Eggs")

    async def test_the_person_sees_the_receipt_and_one_question(self, voice):
        lists = Lists()

        outcome, said, _ = await _turn(Model(self.TICK, PICK, SAID), lists=lists, voice=voice,
                                       message="Stacky, bread, milk and eggs are done")

        assert outcome.calls == 1 and len(lists.asked) == 1
        assert outcome.text == f"Bread and Eggs are ticked off.\n\n{QUESTION}"
        assert said == (["Bread and Eggs are ticked off.", QUESTION] if voice else [])

    async def test_the_record_keeps_the_receipt_and_the_question(self, voice):
        outcome, _, _ = await _turn(Model(self.TICK, SAID), voice=voice,
                                    message="Stacky, bread, milk and eggs are done")

        assert [(c["ok"], c["sentence"]) for c in outcome.changes] == [
            (True, "Bread and Eggs are ticked off."), (False, QUESTION)]
        assert outcome.changes[1]["reason"] == LINE.replace("add --all", "set all")

    async def test_two_unclear_names_are_both_asked(self, voice):
        unclear = {**Lists().unclear, "Lisa's yoghurt": _choices("A", "B")}
        outcome, _, _ = await _turn(
            Model(_list("tick", "Milk", "Lisa's yoghurt"), SAID), lists=Lists(unclear=unclear), voice=voice,
            message="Stacky, milk and Lisa's yoghurt are done")

        assert outcome.text == f"{QUESTION} Which one do you mean by Lisa's yoghurt: A or B?"

    async def test_both_ticks_every_item_the_name_fits_in_one_call(self, voice):
        lists, talk = Lists(), Conversation(None)
        await _turn(Model(self.TICK, SAID), lists=lists, voice=voice, talk=talk,
                    message="Stacky, bread, milk and eggs are done")

        outcome, _, _ = await _turn(Model(_list("tick", "Milk", all=True), "All three are done."),
                                    lists=lists, voice=voice, message="all of them", talk=talk)

        assert lists.asked[-1] == ("groceries", ["Milk"], "marge")
        assert outcome.failed == [] and outcome.text == "All three are done.\n\n✓ Milk is ticked off."

    @pytest.mark.parametrize("names", [("Bread", "Milk"), ("Milk", "Bread")])
    @pytest.mark.parametrize("verb, receipt", [("tick", "Bread is ticked off."), ("untick", "Bread is open again.")])
    async def test_only_the_clear_name_is_told_in_any_order(self, voice, verb, receipt, names):
        outcome, _, _ = await _turn(Model(_list(verb, *names), SAID), voice=voice, message="Stacky, bread and milk")

        assert outcome.text == f"{receipt}\n\n{QUESTION}"


@VOICE
class TestAChangeOfAWholeList:
    """`all` without an item names only the list. The person reads a sentence, not the command."""

    async def _told(self, action, voice, language="en", refused=""):
        outcome, _, _ = await _turn(Model(_list(action, all=True), "Done."), lists=Lists(refused=refused),
                                    voice=voice, language=language, message="bought all")
        return outcome.text

    @pytest.mark.parametrize("action, receipt", [
        ("tick", "Everything on the Shopping list is ticked off."),
        ("untick", "Everything on the Shopping list is open again."),
    ])
    async def test_the_receipt_is_a_sentence(self, voice, action, receipt):
        assert await self._told(action, voice) == f"Done.\n\n✓ {receipt}"

    async def test_the_receipt_is_in_german_too(self, voice):
        told = await self._told("tick", voice, "de")

        assert told == "Done.\n\n✓ Auf der Liste Shopping ist alles abgehakt."

    @pytest.mark.parametrize("action, sentence", [
        ("tick", "I could not tick off the items on the Shopping list."),
        ("untick", "I could not reopen the items on the Shopping list."),
    ])
    async def test_a_failure_names_the_list_and_the_reason(self, voice, action, sentence):
        told = await self._told(action, voice, refused="the list changed twice; try again")

        assert sentence in told and "the list changed twice" in told


@VOICE
class TestTheNextMessageAnswersTheQuestion:
    async def test_the_chosen_item_is_ticked(self, voice):
        lists, talk = Lists(), Conversation(None)
        await _turn(Model(_list("tick", "Milk"), SAID), lists=lists, voice=voice,
                    message="Stacky, milk is done", talk=talk)

        outcome, _, _ = await _turn(Model(PICK, SAID), lists=lists, voice=voice, message="the 2% one",
                                    talk=talk)

        assert lists.asked[-1] == ("groceries", ["Milk 2%"], "marge")
        assert outcome.failed == [] and outcome.answer == SAID

    async def test_an_exact_name_ticks_at_once(self, voice):
        outcome, _, _ = await _turn(Model(_list("tick", "Oat milk"), "Done."), voice=voice, message="Stacky, oat milk is done")

        assert outcome.failed == [] and outcome.answer == "Done."
