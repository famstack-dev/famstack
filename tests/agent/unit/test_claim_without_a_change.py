"""An answer that claims a change no command made goes back to the model once.

Without thinking, the model often says "Skyr is ticked" and calls nothing.
These cases run whole turns through the loop with a scripted model and a
scripted stack. They pin what the person reads, what ran, and what the
room's conversation keeps.
"""

from __future__ import annotations

import json

import pytest

from stacklets.agent.familiar.loop import CLAIM_NOTE
from stacklets.agent.familiar.sessions import Conversation
from stacklets.agent.familiar.toolbox.claims import claims_change

from .test_agent_changes import ADD, REFUSED, VOICE, Model, Stack, _turn

TICK = "$ memory list tick groceries Skyr"
BOUGHT = "I bought the skyr."
CLAIM = "Skyr is ticked."


def _notes(talk: Conversation) -> list[str]:
    return [m["content"] for m in talk.messages
            if m["role"] == "user" and m["content"].startswith(CLAIM_NOTE)]


@VOICE
class TestAClaimWithoutAChange:
    async def test_goes_back_and_the_command_then_runs(self, voice):
        """Given a claim and no call, then the note makes the model tick the item.
        The person reads and hears only the answer after it."""
        stack = Stack(memory_list_tick=("ticked Skyr", 0))

        outcome, said, talk = await _turn(Model(CLAIM, TICK, "Skyr is off the list now."), stack,
                                          voice=voice, message=BOUGHT)

        assert stack.lines == ["memory list tick groceries Skyr --as marge"]
        assert outcome.text == "Skyr is off the list now."
        assert len(_notes(talk)) == 1
        if voice:
            assert said == ["Skyr is off the list now."]

    async def test_that_starts_with_the_verb_goes_back(self, voice):
        stack = Stack()

        outcome, said, talk = await _turn(
            Model("Ticked eggs on the groceries list.", "Which eggs do you mean?"), stack,
            voice=voice, message="I got the eggs.")

        assert outcome.text == "Which eggs do you mean?" and outcome.calls == 2
        assert stack.lines == [] and len(_notes(talk)) == 1
        if voice:
            assert said == ["Which eggs do you mean?"]

    async def test_goes_back_once_only(self, voice):
        """Given a second false claim, then it goes out as it is."""
        stack = Stack()

        outcome, said, talk = await _turn(Model(CLAIM, "Skyr is ticked off.", "Never asked."), stack,
                                          voice=voice, message=BOUGHT)

        assert outcome.text == "Skyr is ticked off." and outcome.calls == 2
        assert stack.lines == [] and len(_notes(talk)) == 1
        if voice:
            assert said == ["Skyr is ticked off."]

    async def test_a_german_promise_goes_back_too(self, voice):
        stack = Stack(memory_list_add=("added Butter", 0))

        outcome, _, _ = await _turn(
            Model("Ich setze Butter auf die Liste.", "$ memory list add groceries Butter",
                  "Butter steht auf der Liste."), stack,
            voice=voice, message="Wir brauchen Butter.", language="de")

        assert stack.lines == ["memory list add groceries Butter --as marge"]
        assert outcome.text == "Butter steht auf der Liste."

    async def test_after_a_read_goes_back(self, voice):
        """A command that only read is no change."""
        stack = Stack(memory_list_show=("- [ ] Skyr", 0))

        outcome, _, _ = await _turn(Model("$ memory list show groceries", CLAIM, TICK, "All good."),
                                    stack, voice=voice, message=BOUGHT)

        assert len(stack.lines) == 2 and outcome.text == "All good."


class TestATurnThatStaysAsItIs:
    async def test_with_a_change(self):
        outcome, _, talk = await _turn(Model(ADD, "Coffee is on the shopping list now."), Stack(),
                                       voice=False)

        assert outcome.text == "Coffee is on the shopping list now."
        assert outcome.calls == 2 and _notes(talk) == []

    async def test_with_a_change_that_failed(self):
        """The claim reaches nobody, because the runtime tells the failure."""
        outcome, _, talk = await _turn(Model(ADD, "Coffee is added."), Stack(memory_list_add=REFUSED),
                                       voice=False)

        assert [f.ok for f in outcome.failed] == [False]
        assert outcome.calls == 2 and _notes(talk) == []

    async def test_with_an_answer_that_claims_nothing(self):
        outcome, _, talk = await _turn(Model("Skyr is still on the list."), Stack(), voice=False,
                                       message="Do we need skyr?")

        assert outcome.text == "Skyr is still on the list."
        assert outcome.calls == 1 and _notes(talk) == []

    async def test_with_a_list_read_out_after_a_read(self):
        """A sentence that says what a list holds answers a question, so it is no claim."""
        stack = Stack(memory_list_show=("- [ ] Eier\n- [ ] Äpfel", 0))

        outcome, _, talk = await _turn(
            Model("$ memory list show markt", "Eier und Äpfel stehen auf der Markt-Liste."), stack,
            voice=False, message="Was steht auf der Markt-Liste?", language="de")

        assert stack.lines == ["memory list show markt"]
        assert outcome.text == "Eier und Äpfel stehen auf der Markt-Liste."
        assert outcome.calls == 2 and _notes(talk) == []


class TestTheNoteOnRecord:
    async def _reopened(self, tmp_path) -> tuple[list[dict], Conversation]:
        """The file's entries of a turn with a note, and its conversation read again."""
        talk = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")
        await _turn(Model(CLAIM, TICK, "Skyr is off the list."), Stack(), voice=False,
                    message=BOUGHT, talk=talk)
        [path] = tmp_path.glob("*.jsonl")
        entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        reopened = Conversation.open(tmp_path, "!kitchen:simpson", "famstack")
        assert reopened.messages == talk.messages  # the engine's cache holds after a restart
        return entries, reopened

    async def test_is_not_the_persons_message(self, tmp_path):
        entries, _ = await self._reopened(tmp_path)

        typed = [e for e in entries if e["type"] == "message" and e["message"]["role"] == "user"]
        [note] = [e for e in entries if e["type"] == "custom_message"]
        assert len(typed) == 1 and note["customType"] == "famstack.claim-check"

    async def test_is_no_turn_when_the_history_is_compacted(self, tmp_path):
        """The digest names what the person asked and the last answer to it,
        neither the note nor the false claim."""
        _, talk = await self._reopened(tmp_path)
        talk.say("Marge", "Thanks!")

        assert talk.compact(budget_tokens=0, tool="stack", keep_turns=1)

        digest = talk.messages[0]["content"].splitlines()[1:]
        assert digest == [f"- Marge asked: {BOUGHT}", "  I answered: Skyr is off the list."]


@pytest.mark.parametrize("answer", [
    "Skyr is ticked.", "I've added milk to the list.", "I moved the eggs.", "Done!",
    "Butter is now on the shopping list.", "Donuts are on the shopping list now.",
    "The reminder is set.", "I’ll add butter to the list.", "No problem, milk is removed.",
    "Skyr ist abgehakt. Gibt es noch etwas?", "Ich habe Butter hinzugefügt.", "Notiert!",
    "Der Termin am 24.12. ist um 15 Uhr eingetragen.", "Eier sind verschoben.",
    "Butter steht jetzt auf der Einkaufsliste.", "Dann streiche ich den Skyr.",
    "Kein Problem, ich trag ihn wieder auf die Liste.", "Ich werde dich morgen erinnern.",
    # A question, an offer or a denial next to the claim does not hide it.
    "I've added the dentist on Tuesday at 10. Anything else?",
    "I've added it for May 5. Anything else?", "I've set it for 15:00. Anything else?",
    "I'll add it for Tuesday at 10. Anything else?",
    "Ich habe den Zahnarzt am 2. Juni eingetragen. Noch etwas?",
    "Skyr ist abgehakt, noch etwas?", "Skyr ist abgehakt, soll ich noch etwas tun?",
    "Ist notiert, noch etwas?", "I've ticked it off, anything else?",
    "Skyr is ticked off, let me know if you need anything else.",
    "Skyr is ticked off, if you need anything else, let me know.",
    "Ich habe Butter hinzugefügt, sag Bescheid, wenn noch was fehlt.",
    "Ich setze Butter auf die Liste, sag Bescheid, wenn noch was fehlt.",
    "Milch ist nicht dabei, Butter ist notiert.", "Skyr is ticked off - anything else?",
    "Ich habe Butter, Eier, Brot und zwei Liter Milch hinzugefügt.",
    # Short forms without "I have" or "is".
    "Eggs ticked on the groceries list.", "Ticked eggs on the groceries list.",
    "Ticked basmati rice, eggs and toilet paper on the groceries list.",
    "Basmati rice, eggs and toilet paper ticked off on the groceries list.",
    "Added milk to the groceries list.", "Removed olive oil from the groceries list.",
    "Moved the apples to the market list.", "Ticked off basmati rice, eggs and toilet paper.",
    "Abgehakt: Eier auf der Einkaufsliste.", "Eier auf der Einkaufsliste abgehakt.",
    "Olivenöl von der Einkaufsliste entfernt.", "Basmatireis, Eier und Milch auf der Liste Groceries abgehakt.",
    "Äpfel auf die Markt-Liste verschoben.",
])
def test_the_plain_forms_are_claims(answer):
    assert claims_change(answer)


@pytest.mark.parametrize("answer", [
    "", "Hello Marge.", "Shall I add butter to the list?", "Skyr is still on the list.",
    "I have not added it.", "Once I know the day, I'll add it to the calendar.",
    "Homer noted that on 2 June.", "Skyr is already ticked off.", "I'll have a look.",
    "Soll ich die auf die Einkaufsliste setzen?", "Skyr steht noch auf der Liste.",
    "Ich habe nichts geändert.", "Homer hat das am 2. Juni notiert.",
    "Ich trage es ein, sobald ich den Tag weiß.", "Dinkelmehl ist bereits abgehakt.",
    "Diese Woche steht nichts im Kalender.", "Ich kann es auf die Liste setzen.",
    "Soll ich den Termin am 2. Juni eintragen?", "Ist Skyr abgehakt, oder brauchen wir ihn noch?",
    "Which ones are done, and which are not?", "Skyr ist abgehakt?",
    "Soll ich Butter, Milch und Eier auf die Liste setzen?",
    "Wenn der Termin eingetragen ist, sage ich Bescheid.", "I'll add it if you tell me the day.",
    "I'll add it, once I know the day.", "Falls du magst, setze ich Butter auf die Liste.",
    # What a list holds, and what someone else did.
    "Milch steht auf der Einkaufsliste.", "Ticked items stay on the groceries list.",
    "There are three eggs ticked on the groceries list.", "Ticked on the groceries list: eggs.", "Ticked off by Homer: eggs.",
    "Homer added milk to the groceries list.", "Homer hat Eier auf der Einkaufsliste abgehakt.",
    "Abgehakt sind Eier und Milch auf der Einkaufsliste.",
    # A condition with a list of things in it covers the promise after it.
    "If you give me the day, time and place, I'll add it.",
    "Wenn du mir Tag, Uhrzeit und Ort sagst, trage ich es ein.",
    "Once I have the date, the time and the place, I'll add it.",
    "Und ist der Termin eingetragen, oder noch nicht?",
    "Eier und Äpfel stehen auf der Markt-Liste.", "Eggs and apples are on the market list.",
])
def test_states_questions_and_denials_are_no_claims(answer):
    assert not claims_change(answer)
