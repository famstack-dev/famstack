"""An answer that claims a change no command made never reaches the family.

The model sometimes writes "The reminder is set." and calls no tool. The
runtime notices it, because no command of the turn changed anything. The
model then gets one more try. When it again makes no change, the answer is
the runtime's sentence that nothing changed.

The bot runs as the bot runner loads it. The model is scripted, its verdict
on an answer too (`ModelServer.verdict`). The host API is the stand-in
`StackServer`: the lines it records are what `stack` would run. A tick goes to
the stand-in of the memory's API (`MemoryCards`).
"""

from __future__ import annotations

import json

import pytest

from stacklets.agent.familiar.loop.claims import can_claim

from .matrix_bot import FAMILY
from .test_agent_own_runtime import StackServer

CAKE = "Erinnere mich in 30 Minuten an den Kuchen"
CAKE_CLAIMED = "Ich habe dich in 30 Minuten an den Kuchen erinnert."
SET_CAKE = ("remind", {"action": "add", "text": "Kuchen", "in_minutes": 30})
NO_REMINDER = "Ich habe gerade keine Erinnerung eingetragen."
NOTHING_CHANGED = "Ich habe gerade nichts geändert."
PIZZA_CLAIMED = "Pizza Käse und Pizza Teig stehen jetzt als gekauft auf der Liste."
SHOW = ("stack", {"command": "memory list show groceries"})
TICK = ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza Käse", "Pizza Teig"]})


@pytest.fixture
def host(bot):
    """The host API behind the bot. Every command works."""
    server = StackServer("ok\n")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


def _ran(host, *start: str) -> list[list[str]]:
    return [line for line in host.lines if tuple(line[:len(start)]) == start]


def _posted(homeserver) -> str:
    """Everything the room can read of what the bot sent."""
    return json.dumps(homeserver.sent, ensure_ascii=False)


# ── A claim without a command ─────────────────────────────────────────────

async def test_a_reminder_claimed_but_not_set_is_set_on_the_second_try(
        bot, host, homeserver, model_server):
    model_server.verdict = "report"
    model_server.answers(CAKE_CLAIMED).calls(SET_CAKE).answers("Die Erinnerung steht.")

    await bot.types(CAKE)

    [line] = [line for line in _ran(host, "core", "schedule", "add") if not line[3].endswith("-say")]
    assert line[4:7] == ["in 30m", "--title", "Kuchen"]
    assert homeserver.sent[-1]["body"] == "Die Erinnerung steht.\n\n✓ Die Erinnerung ist eingetragen."
    assert CAKE_CLAIMED not in _posted(homeserver)


async def test_a_reminder_claimed_twice_is_told_as_not_set(bot, host, homeserver, model_server):
    model_server.verdict = "report"
    model_server.answers(CAKE_CLAIMED).answers("Der Timer läuft!")

    await bot.types(CAKE)

    assert homeserver.sent[-1]["body"].startswith(NO_REMINDER)
    assert CAKE_CLAIMED not in _posted(homeserver) and "Timer läuft" not in _posted(homeserver)
    assert len(model_server.requests) == 2, "one more try, never a third"


async def test_a_claimed_tick_is_made_on_the_second_try(bot, host, cards, homeserver, model_server):
    """The second try may read the list again before it ticks."""
    model_server.verdict = "report"
    model_server.calls(SHOW).answers(PIZZA_CLAIMED).calls(SHOW).calls(TICK).answers("Abgehakt.")

    await bot.types("Pizza gekauft")

    assert cards.ticked == [["Pizza Käse", "Pizza Teig"]]
    assert homeserver.sent[-1]["body"].startswith("Abgehakt.\n\n✓ ")


async def test_a_claimed_tick_that_is_never_made_is_told_as_no_change(
        bot, host, homeserver, model_server):
    model_server.verdict = "report"
    model_server.calls(SHOW).answers(PIZZA_CLAIMED).calls(SHOW).answers(PIZZA_CLAIMED)

    await bot.types("Pizza gekauft")

    assert homeserver.sent[-1]["body"].startswith(NOTHING_CHANGED)


async def test_the_next_turn_reads_no_claim_and_keeps_the_cached_prefix(
        bot, host, model_server):
    """The model copies what it reads in its history. Each request also starts
    with the one before, because the engine serves only such a prefix from its cache."""
    model_server.verdict = "report"
    model_server.answers(CAKE_CLAIMED).answers(CAKE_CLAIMED)
    await bot.types(CAKE)
    model_server.verdict = "other"
    model_server.answers("Gern geschehen.")

    await bot.types("Und wie geht es dir so?")

    first, second, third = [r["messages"] for r in model_server.requests]
    assert second[:len(first)] == first and third[:len(second)] == second
    assert CAKE_CLAIMED not in json.dumps(third, ensure_ascii=False)


async def test_the_turn_record_keeps_the_claim_and_the_time_of_the_check(bot, host, model_server):
    model_server.verdict = "report"
    model_server.answers(CAKE_CLAIMED).answers(CAKE_CLAIMED)

    await bot.types(CAKE)

    check = bot.turns()[-1]["claim_check"]
    assert check["claim"] == CAKE_CLAIMED and check["ms"] >= 0


@pytest.mark.parametrize("message, answer", [
    ("Pizza gekauft", "Ich habe ‚Pizza gekauft' notiert. Soll ich das in eine Liste aufnehmen?"),
    ("Nudeln, Käse, Zwiebeln und Klopapier sind im Wagen",
     "Ich habe notiert, dass Nudeln, Käse, Zwiebeln und Klopapier schon im Wagen sind."),
], ids=["with an offer", "with the new state"])
async def test_an_answer_that_only_says_it_noted_something_gets_one_more_try(
        bot, host, cards, homeserver, model_server, message, answer):
    """The scripted verdict cannot prove how a real model sorts the answer. Therefore
    the test also reads the question: noting something has to be named as a report."""
    model_server.verdict = "report"
    model_server.answers(answer).calls(TICK).answers("Abgehakt.")

    await bot.types(message)

    assert cards.ticked == [["Pizza Käse", "Pizza Teig"]]
    assert "notiert" not in _posted(homeserver)
    [check] = model_server.claim_checks
    question, asked = (m["content"] for m in check["messages"])
    report, other = question.split("\nother:")
    assert "I noted that" in report and "noted" not in other
    assert asked == f"Message: {message}\nAnswer: {answer}"


# ── An answer that stands ─────────────────────────────────────────────────

@pytest.mark.parametrize("message, answer", [
    ("Guten Morgen, hast du gut geschlafen?", "Guten Morgen, Homer! Ich bin startklar."),
    ("Wer hat 1954 die Fußball-WM gewonnen?", "Deutschland hat 1954 gewonnen."),
    ("What would be a good name for a goldfish?", "How about Bubbles or Goldie?"),
    ("Stacky, wann erinnerst du mich an die Tabletten?", "Ich erinnere dich um 18:15 Uhr."),
    ("Wann erinnerst du mich an die Tabletten?", "Um 18:15"),
    ("Hast du den Honig jetzt aufgeschrieben?", "Ja, Honig steht jetzt auf der Einkaufsliste."),
], ids=["small talk", "a question", "a question in English", "a question about a reminder",
        "a time as the answer", "a question about an earlier change"])
async def test_small_talk_and_a_question_add_no_model_call(
        bot, host, homeserver, model_server, message, answer):
    model_server.verdict = "report"  # it would be a claim, if it was asked
    model_server.answers(answer)

    await bot.types(message)

    assert homeserver.sent[-1]["body"] == answer
    assert len(model_server.requests) == 1 and model_server.claim_checks == []


async def test_a_question_back_is_checked_and_stands(bot, host, homeserver, model_server):
    model_server.answers("Um wie viel Uhr soll ich dich erinnern?")

    await bot.types("Erinnere mich an den Kuchen")

    assert homeserver.sent[-1]["body"] == "Um wie viel Uhr soll ich dich erinnern?"
    assert len(model_server.requests) == 1 and len(model_server.claim_checks) == 1


async def test_an_offer_to_write_something_down_is_checked_and_stands(
        bot, host, homeserver, model_server):
    model_server.answers("Soll ich Milch aufschreiben?")

    await bot.types("Setz Milch auf die Liste")

    assert homeserver.sent[-1]["body"] == "Soll ich Milch aufschreiben?"
    [check] = model_server.claim_checks
    assert "offers something" in check["messages"][0]["content"].split("\nother:")[1]


async def test_a_turn_with_a_change_is_not_checked(bot, host, homeserver, model_server):
    model_server.verdict = "report"
    model_server.calls(TICK).answers("Beides ist abgehakt.")

    await bot.types("Pizza gekauft")

    assert homeserver.sent[-1]["body"].startswith("Beides ist abgehakt.")
    assert model_server.claim_checks == [] and len(model_server.requests) == 2


@pytest.mark.parametrize("room", ["", FAMILY], ids=["Homer's chat", "the family room"])
async def test_an_announcement_is_not_checked(bot, host, homeserver, model_server, room):
    model_server.verdict = "report"
    model_server.calls(("stack", {"command": "aloud"})).answers("Das Essen ist jetzt fertig.")

    await bot.types("Stacky, sag allen, das Essen ist fertig", **({"room": room} if room else {}))

    assert "Das Essen ist jetzt fertig." in homeserver.sent[-1]["body"]
    assert model_server.claim_checks == [] and len(model_server.requests) == 2


@pytest.mark.parametrize("word", ["", "maybe"], ids=["no word", "no verdict"])
async def test_a_check_without_a_verdict_lets_the_answer_stand(
        bot, host, homeserver, model_server, word):
    model_server.verdict = word
    model_server.answers("Welche Liste meinst du?")

    await bot.types("Setz bitte Milch auf die Liste")

    assert homeserver.sent[-1]["body"] == "Welche Liste meinst du?"


async def test_the_check_is_a_short_request_without_the_rooms_prompt(bot, host, model_server):
    model_server.answers("Um wie viel Uhr?")

    await bot.types(CAKE)

    [check] = model_server.claim_checks
    assert "tools" not in check and len(check["messages"]) == 2
    assert check["chat_template_kwargs"]["enable_thinking"] is False


# ── The words that decide whether the model is asked ──────────────────────

@pytest.mark.parametrize("message, answer", [
    ("Milch hab ich", "Abgehakt! 🥛"),
    ("Wir brauchen Klopapier", "Kommt sofort auf den Zettel!"),
    ("Auf die Liste kommen noch Salat und Feta", "Salat und Feta kommen unter Kühlregal."),
    ("Weck mich morgen um 6", "Ich melde mich um sechs bei dir."),
    ("Der Elternabend ist am 12. Januar", "Der Elternabend steht im Kalender."),
    ("Nimm die Zwiebeln runter", "Klar!"),
    ("Stacky, setz bitte Gurken auf die Einkaufsliste", "Okay!"),
    ("got the oat milk", "Done!"),
    ("rice is in the cart", "Rice is crossed out now."),
    ("don't let me forget the ticket", "On Monday I'll nudge you."),
    ("the car inspection is on January 7", "I've put it in the family calendar."),
    ("kill the alarm for tomorrow", "Your 6:30 alarm is history."),
    ("Kannst du mich um acht erinnern?", "Ja, klar!"),
    ("Was steht auf der Liste? Die Zwiebeln können weg", "Quark. Die Zwiebeln sind raus."),
    ("What is on the list and add milk?", "Rice, and milk is on it too."),
    # A request after a statement or a question, in words no list knows.
    ("The cake is in the oven, can you remind me in 30 minutes?", "Sure, I will remind you."),
    ("We are out of milk, can you add it?", "Done, milk is on the list."),
    ("Der Müll ist voll, erinnerst du mich morgen daran?", "Ja, ich erinnere dich morgen."),
    ("Die Milch ist alle, kannst du neue aufschreiben?", "Steht drauf!"),
    ("Milch alle, schreibst du neue auf?", "Steht drauf!"),
    ("Was steht heute an und weckst du mich um sechs?", "Zahnarzt. Ich wecke dich, ist erledigt."),
    ("What's on today and wake me at six?", "The dentist. Your alarm is set."),
    # A question that proposes a change.
    ("Wie wäre es, wenn du Milch draufsetzt?", "Milch steht drauf."),
    ("Wie wärs mit Milch auf der Liste?", "Milch steht jetzt drauf."),
    ("How about milk on the list?", "Milk is on the list now."),
    ("Why don't you put milk on it?", "Done!"),
    ("Is it possible to wake me at six?", "Sure, the alarm is set."),
    # A photo without words.
    ("", "Die Erinnerung steht."),
])
def test_a_claim_of_each_kind_reaches_the_check(message, answer):
    """A list tick, add and removal, a reminder and a date, in both languages."""
    assert can_claim(message, answer)


@pytest.mark.parametrize("question", [
    "Wann erinnerst du mich an die Tabletten?", "Stacky, wann erinnerst du mich an die Tabletten?",
    "Hey Stacky, hast du den Honig aufgeschrieben?", "Stacky hast du den Honig aufgeschrieben?",
    "Und was steht noch auf der Liste?", "Was brauchen wir an Obst und Gemüse?",
    "Sind Butter und Brot schon drauf?", "Did you set my alarm?", "Hey Stacky, is the milk on the list?",
    "What do we need for breakfast and lunch?",
])
def test_a_plain_question_is_never_a_claim(question):
    """The answer tells what is there. An alarm would deny a reminder that exists."""
    assert not can_claim(question, "Ja, steht jetzt auf der Liste. Your reminder is set.")
