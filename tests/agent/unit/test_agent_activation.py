"""When the family agent answers a message in a room.

In a direct chat, always. In a room with several people, only when the
message is for it. These messages are for it:

- a message that names it, or a command;
- a message inside its thread, or a reply to it;
- the answer to the question it asked last.

These are the rules the nanobot agent learned in daily use. A decision
model can stand in front of them.
"""

from __future__ import annotations



from stacklets.agent.familiar.agent.activation import (  # noqa: E402
    WINDOW_SECONDS,
    Activation,
    Verdict,
    asks,
)
from stacklets.agent.familiar.kernel.types import Message  # noqa: E402

KITCHEN, HOMER, MARGE = "!kitchen", "@homer:simpson", "@marge:simpson"


class Homeserver:
    """What Matrix and the conversations would answer: which events the agent
    sent (the channel), which threads it has a conversation in."""

    def __init__(self, agents_events=(), threads=()):
        self.agents_events, self.threads = set(agents_events), set(threads)
        self.lookups = 0

    async def sent_by_agent(self, room, event_id):
        self.lookups += 1
        return event_id in self.agents_events

    def exists(self, key):
        self.lookups += 1
        return key.partition("/")[2] in self.threads


def _family(**kw) -> Message:
    return Message(**{"room": KITCHEN, "sender": HOMER, "text": "We need milk",
                      "audience": ("homer", "marge", "lisa"), "at": 100.0, **kw})


async def _answers(message: Message, homeserver: Homeserver | None = None,
                   activation: Activation | None = None) -> bool:
    activation = activation or Activation.default(*[homeserver or Homeserver()] * 2)
    return (await activation.decide(message)).respond


class TestWhoIsSpokenTo:

    async def test_a_direct_chat_is_always_for_the_agent(self):
        assert await _answers(_family(audience=("homer",)))

    async def test_in_a_family_room_a_message_without_the_name_is_not(self):
        assert not await _answers(_family())

    async def test_the_name_or_a_mention_is(self):
        assert await _answers(_family(named=True))

    async def test_a_command_is_for_the_bot(self):
        assert await _answers(_family(text="!memory list show market"))

    async def test_an_excited_message_is_no_command(self):
        assert not await _answers(_family(text="!!! We won"))

    async def test_a_voice_message_is_held_to_its_transcript(self):
        """A voice message has no pill. What was said must name the agent."""
        assert await _answers(_family(spoken=True, named=True, text="Stacky, milk please"))
        assert not await _answers(_family(spoken=True, text="I will be there soon"))


class TestAConversationAlreadyGoing:

    async def test_a_thread_on_the_agents_answer_needs_no_name(self):
        assert await _answers(_family(thread="$answer"), Homeserver(agents_events={"$answer"}))

    async def test_a_thread_the_agent_posted_in_needs_no_name(self):
        assert await _answers(_family(thread="$filing"), Homeserver(threads={"$filing"}))

    async def test_another_bots_thread_stays_its_own(self):
        """The archivist answers a filing in a thread under it. That is its conversation."""
        assert not await _answers(_family(thread="$filing"), Homeserver())

    async def test_a_known_thread_is_not_looked_up_again(self):
        homeserver = Homeserver(agents_events={"$answer"})
        activation = Activation.default(homeserver, homeserver)
        await activation.decide(_family(thread="$answer"))
        before = homeserver.lookups

        await activation.decide(_family(thread="$answer", text="and the eggs?"))

        assert homeserver.lookups == before

    async def test_a_reply_to_the_agents_message_is_for_the_agent(self):
        assert await _answers(_family(reply_to="$answer"), Homeserver(agents_events={"$answer"}))

    async def test_a_reply_to_a_person_is_not(self):
        assert not await _answers(_family(reply_to="$marges"), Homeserver())


class TestAnAnswerToTheAgentsQuestion:
    """The agent asks before acting on anything unclear. The answer rarely
    repeats its name ("Yes, those can go.")."""

    def _asked_homer(self) -> Activation:
        activation = Activation.default(Homeserver(), Homeserver())
        activation.agent_said(KITCHEN, to=HOMER, text="Should those go too?", at=100.0)
        return activation

    async def test_the_person_asked_answers_without_the_name(self):
        assert await _answers(_family(text="Yes", at=130.0), activation=self._asked_homer())

    async def test_only_their_first_message_counts(self):
        activation = self._asked_homer()
        await activation.decide(_family(text="Yes", at=130.0))

        assert not await _answers(_family(text="and one more thing", at=140.0), activation=activation)

    async def test_someone_else_still_needs_the_name_and_the_question_stays_open(self):
        activation = self._asked_homer()

        assert not await _answers(_family(sender=MARGE, at=110.0), activation=activation)
        assert await _answers(_family(text="Yes", at=120.0), activation=activation)

    async def test_an_answer_long_after_is_not_one(self):
        late = 100.0 + WINDOW_SECONDS + 1
        assert not await _answers(_family(text="Yes", at=late), activation=self._asked_homer())

    async def test_another_room_is_another_conversation(self):
        assert not await _answers(_family(room="!garage", at=110.0), activation=self._asked_homer())

    async def test_whatever_the_agent_says_next_closes_it(self):
        activation = self._asked_homer()
        activation.agent_said(KITCHEN, to=HOMER, text="Done.", at=105.0)

        assert not await _answers(_family(text="Yes", at=110.0), activation=activation)

    def test_a_message_that_asks_anything_opens_a_question(self):
        assert asks("The party list still has 2 open items. Should those go too?")
        assert asks("Which one, the oat milk or the whole milk? 🥛")
        assert asks("Which list should the batteries go on?\n\n- **Drugstore**\n- **Hardware store**\n\n"
                    "Just tell me which one suits you.")
        assert not asks("Milk is on the shopping list now.")
        assert not asks("On the shopping list:\n- Milk\n- Eggs")
        assert not asks("The page is famstack.dev/go?list=market")


class TestADecisionModelCanStandInFront:

    async def test_a_sure_trigger_of_its_own_decides(self):
        class Model:
            name = "decision-model"

            async def decide(self, message, facts):
                return Verdict(True, self.name, confidence=0.97)

        activation = Activation([Model(), *Activation.default(Homeserver(), Homeserver()).triggers], Homeserver())

        verdict = await activation.decide(_family())

        assert verdict == Verdict(True, "decision-model", 0.97)

    async def test_an_unsure_one_leaves_it_to_the_rules(self):
        class Model:
            name = "decision-model"

            async def decide(self, message, facts):
                return Verdict(True, self.name, confidence=0.6)

        activation = Activation([Model(), *Activation.default(Homeserver(), Homeserver()).triggers], Homeserver())

        assert (await activation.decide(_family())) == Verdict(False, "none")
