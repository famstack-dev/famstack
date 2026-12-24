"""A stack can refuse an item name because several items fit it. That ends the
turn. The runtime asks the person which one and names the stack's choices. The
model does not get to pick (`Changes.asking`). The person's next message is a normal
turn that ticks the item they chose.

Whole turns through the loop with a scripted model and stack, as in
`test_agent_changes`: "Milk is done" on a list with Oat milk, Almond milk
and Milk 2%.
"""

from __future__ import annotations

import pytest

from stack.cards.list_pick import NotOneItem, item_for
from stack.lists import read_list

from .test_agent_changes import Model, Stack, VOICE, _turn  # noqa: E402

from stacklets.agent.familiar.sessions import Conversation  # noqa: E402

# The stack's own refusal, as famstack pins it in
# `tests/memory/unit/test_memory_list_cli.py`.
LINE = "'Milk' matches several items: Oat milk; Almond milk; Milk 2%. Name the item more exactly."
AMBIGUOUS = (f"✗  {LINE}", 1)
QUESTION = "Which one do you mean by Milk: Oat milk, Almond milk or Milk 2%?"
PICK = "$ memory list tick groceries 'Milk 2%'"
SAID = "Milk 2% is ticked off."


class _Milk(Stack):
    """Refuses the bare name "Milk" only; every other name works."""

    async def run(self, argv, *, person="", audience=()):
        self.sent(argv, person)
        return AMBIGUOUS if "Milk" in argv else ("ticked", 0)


@VOICE
class TestAnAmbiguousNameEndsTheTurnWithTheQuestion:
    async def test_a_model_that_would_pick_never_gets_to(self, voice):
        for verb in ["tick", "remove", "move"]:
            line = f"memory list {verb} groceries Milk" + (" --to market" if verb == "move" else "")
            stack = Stack(**{f"memory_list_{verb}": AMBIGUOUS})

            outcome, said, _ = await _turn(Model(f"$ {line}", PICK, SAID), stack, voice=voice,
                                           message="Stacky, milk is done")

            assert stack.lines == [f"{line} --as marge"]
            assert outcome.calls == 1 and outcome.text == QUESTION
            assert said == ([QUESTION] if voice else [])

    async def test_the_record_keeps_the_refusal_as_a_failed_change(self, voice):
        outcome, _, _ = await _turn(Model("$ memory list tick groceries Milk", SAID),
                                    Stack(memory_list_tick=AMBIGUOUS), voice=voice,
                                    message="Stacky, milk is done")

        assert [c["ok"] for c in outcome.changes] == [False]
        assert outcome.changes[0]["sentence"] == QUESTION

    async def test_the_question_is_asked_in_german_too(self, voice):
        outcome, _, _ = await _turn(Model("$ memory list tick groceries Milk", SAID),
                                    Stack(memory_list_tick=AMBIGUOUS), voice=voice, language="de",
                                    message="Stacky, Milk ist erledigt")

        assert outcome.text == ("Was genau meinst du mit Milk: "
                                "Oat milk, Almond milk oder Milk 2%?")

    async def test_a_change_that_worked_earlier_is_told_before_the_question(self, voice):
        outcome, _, _ = await _turn(
            Model("$ memory list tick groceries Bread\n$ memory list tick groceries Milk", SAID),
            _Milk(), voice=voice, message="Stacky, bread and milk are done")

        assert outcome.told and "Bread" in outcome.told[0]
        assert outcome.text == f"{outcome.told[0]}\n\n{QUESTION}"

    async def test_next_to_another_failure_the_question_is_still_asked(self, voice):
        class _Mixed(Stack):
            async def run(self, argv, *, person="", audience=()):
                self.sent(argv, person)
                return AMBIGUOUS if "Milk" in argv else ("✗ the store is down", 1)

        outcome, _, _ = await _turn(
            Model("$ memory list tick groceries Milk\n$ memory list tick groceries Coffee", SAID),
            _Mixed(), voice=voice, message="Stacky, milk and coffee are done")

        assert QUESTION in outcome.text and "Coffee" in outcome.text

    async def test_a_read_that_fits_several_things_is_the_models_to_handle(self, voice):
        outcome, _, _ = await _turn(
            Model("$ memory find Milk", "There are three."), Stack(memory_find=AMBIGUOUS),
            voice=voice, message="Stacky, find milk")

        assert outcome.calls == 2 and outcome.text == "There are three."


def refusal(name: str, *items: str) -> tuple[str, int]:
    """What the stack answers to a tick of `name` on Groceries with `items` open."""
    page = "---\ntype: list\ntitle: Groceries\n---\n\n" + "".join(f"- [ ] {i}\n" for i in items)
    with pytest.raises(NotOneItem) as refused:
        item_for(read_list(page, path="family/lists/groceries.md"), name, "tick")
    return f"✗  {refused.value}", 1


@VOICE
class TestANameInsideOneItemEndsTheTurnWithTheQuestion:
    """The list holds "Eier" and "pickled eggs", and the family says "eggs". The
    refusals come from the stack's own code. Its text and the runtime's reading of
    it thus cannot drift apart."""

    async def test_a_model_that_would_retry_with_the_item_never_gets_to(self, voice):
        """Given a model that retries with "pickled eggs". When the stack refuses "eggs".
        Then nothing more runs. The person is asked about the pickled eggs."""
        for verb in ["tick", "untick", "remove", "move"]:
            line = f"memory list {verb} groceries eggs" + (" --to market" if verb == "move" else "")
            stack = Stack(**{f"memory_list_{verb}": refusal("eggs", "Eier", "pickled eggs")})
            retry = f"$ memory list {verb} groceries 'pickled eggs'"

            outcome, said, _ = await _turn(Model(f"$ {line}", retry, "Done."), stack, voice=voice,
                                           message="Stacky, tick off eggs")

            assert stack.lines == [f"{line} --as marge"]
            assert outcome.calls == 1
            assert outcome.text == "I found no eggs on the list. Do you mean pickled eggs?"
            assert said == ([outcome.text] if voice else [])

    async def test_the_question_is_asked_in_german_too(self, voice):
        outcome, _, _ = await _turn(Model("$ memory list tick groceries Milch", "Erledigt."),
                                    Stack(memory_list_tick=refusal("Milch", "Hafermilch")),
                                    voice=voice, language="de", message="Stacky, Milch ist erledigt")

        assert outcome.text == "Milch habe ich nicht auf der Liste gefunden. Meinst du Hafermilch?"

    async def test_one_unclear_item_of_several_says_that_none_is_changed(self, voice):
        """The stack refuses the whole line. The clear items stay open too, and the
        person cannot see that from a question about one name."""
        inside = refusal("eggs", "Milk", "Bread", "pickled eggs")
        several = refusal("eggs", "Milk", "Bread", "pickled eggs", "quail eggs")
        for refused, language, asked in [
            (inside, "en", "Nothing is changed yet for Milk, Bread and eggs. "
                           "I found no eggs on the list. Do you mean pickled eggs?"),
            (several, "en", "Nothing is changed yet for Milk, Bread and eggs. "
                            "Which one do you mean by eggs: pickled eggs or quail eggs?"),
            (inside, "de", "Für Milk, Bread und eggs ist noch nichts geändert. "
                           "eggs habe ich nicht auf der Liste gefunden. Meinst du pickled eggs?"),
        ]:
            outcome, said, _ = await _turn(
                Model("$ memory list tick groceries Milk Bread eggs", "Done."),
                Stack(memory_list_tick=refused), voice=voice, language=language,
                message="Stacky, I got milk, bread and eggs")

            assert outcome.calls == 1 and outcome.text == asked
            assert said == ([asked] if voice else [])

    async def test_an_apostrophe_in_a_name_does_not_hide_the_question(self, voice):
        """The stack puts a name with an apostrophe in double quotes."""
        for items, asked in [
            (("Present for Bart's friend",),
             "I found no Bart's on the list. Do you mean Present for Bart's friend?"),
            (("Bart's cap", "Bart's socks"),
             "Which one do you mean by Bart's: Bart's cap or Bart's socks?"),
        ]:
            outcome, _, _ = await _turn(Model("$ memory list tick groceries \"Bart's\"", "Done."),
                                        Stack(memory_list_tick=refusal("Bart's", *items)),
                                        voice=voice, message="Stacky, Bart's is done")

            assert outcome.calls == 1 and outcome.text == asked

    async def test_a_name_no_item_has_is_the_models_to_repair(self, voice):
        """A misspelt name fits nothing. The model picks from the open items."""
        stack = Stack(memory_list_tick_groceries_Skir=refusal("Skir", "Skyr"))
        outcome, _, _ = await _turn(
            Model("$ memory list tick groceries Skir", "$ memory list tick groceries Skyr", "Done."),
            stack, voice=voice, message="Stacky, Skir is done")

        assert stack.lines[-1] == "memory list tick groceries Skyr --as marge"
        assert outcome.calls == 3


@VOICE
class TestTheNextMessageAnswersTheQuestion:
    async def test_the_chosen_item_is_ticked(self, voice):
        stack, talk = _Milk(), Conversation(None)
        await _turn(Model("$ memory list tick groceries Milk", SAID), stack, voice=voice,
                    message="Stacky, milk is done", talk=talk)

        outcome, _, _ = await _turn(Model(PICK, SAID), stack, voice=voice, message="the 2% one",
                                    talk=talk)

        assert stack.lines[-1] == "memory list tick groceries Milk 2% --as marge"
        assert outcome.failed == [] and outcome.text == SAID

    async def test_an_exact_name_ticks_at_once(self, voice):
        stack = _Milk()

        outcome, _, _ = await _turn(Model("$ memory list tick groceries 'Oat milk'", "Done."),
                                    stack, voice=voice, message="Stacky, oat milk is done")

        assert outcome.failed == [] and outcome.text == "Done."
