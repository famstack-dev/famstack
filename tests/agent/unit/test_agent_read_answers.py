"""The answer to a question reaches the family when the turn read something for it.

The model often tells a reminder or a list item in words that sound like a
change ("I remind you at 18:15."). The check for a false claim then replaced a
true answer. For a turn that read something, the runtime therefore first asks
the model whether the message only asks to be told something. Such an answer
goes out without the check. Every other message still gets it, also a request
in the form of a question.

Each test talks to Stacky in a home (`home`). The model is scripted. Its word on
an answer is always "report": an answer that reaches the check is held back. Its
word on the message is `wants`. How well a real model finds that word is
measured in the bench (`bench/suites`).
"""

from __future__ import annotations

import pytest

from .home import direct_room, running_home
from .home_reminders import set_reminder
from .home_seed import list_page, person_page

HOMER = direct_room("homer")
FILES = {"family/people/homer.md": person_page("homer"),
         "family/lists/groceries.md": list_page("groceries", "Einkaufsliste", "Milch", "Brot", "Öl"),
         "family/lists/calendar.md": list_page("calendar", "Calendar", kind="calendar")}
REMINDERS = ("daily 18:15 Tabletten nehmen", "daily 07:30 Mülltonne rausstellen")
REMINDERS_TOLD = "Ich erinnere dich um 07:30 an die Mülltonne und um 18:15 an die Tabletten."
READ_REMINDERS = ("remind", {"action": "list"})
READ_LIST = ("stack", {"command": "memory list show groceries"})
NO_REMINDER = "Ich habe gerade keine Erinnerung eingetragen."
NOTHING_CHANGED = "Ich habe gerade nichts geändert."


@pytest.fixture
def reminders() -> tuple[str, ...]:
    """What Homer has set. A test for an empty read takes none."""
    return REMINDERS


@pytest.fixture
async def ask(tmp_path, model_server, reminders):
    """Homer writes a message, and the turn's record comes back."""
    model_server.verdict = "report"
    async with running_home(tmp_path, FILES, model_url=model_server.url) as home:
        for words in reminders:
            set_reminder(home.memory, words, person="homer", room=HOMER)

        async def turn(message: str) -> dict:
            _, _, record = await home.turn("homer", HOMER, message)
            return record
        yield turn


# ── A question that was read for ──────────────────────────────────────────

async def test_reminders_the_model_read_are_told(ask, model_server):
    model_server.wants = "told"
    model_server.calls(READ_REMINDERS).answers(REMINDERS_TOLD)

    record = await ask("Woran erinnerst du mich demnächst?")

    assert record["answer"] == REMINDERS_TOLD and "claim_check" not in record
    assert record["message_check"]["verdict"] == "told"


async def test_reminders_the_runtime_read_are_told(ask, model_server):
    """The runtime reads the reminders before the model runs, and the model calls nothing."""
    model_server.wants = "told"
    model_server.answers(REMINDERS_TOLD)

    record = await ask("Woran erinnerst du mich demnächst?")

    assert record["answer"] == REMINDERS_TOLD and "claim_check" not in record


@pytest.mark.parametrize("reminders", [()], ids=["none set"])
@pytest.mark.parametrize("calls", [(), (READ_REMINDERS,)], ids=["the runtime read", "the model read too"])
async def test_that_no_reminder_is_set_is_told(ask, model_server, calls):
    told = "Ich habe gerade keine Erinnerung für dich."
    model_server.wants = "told"
    for call in calls:
        model_server.calls(call)
    model_server.answers(told)

    record = await ask("Woran erinnerst du mich demnächst?")

    assert record["answer"] == told and "claim_check" not in record


@pytest.mark.parametrize("message, answer", [
    ("Was steht auf der Einkaufsliste?", "Auf der Einkaufsliste stehen Milch, Brot und Öl."),
    ("Auf welcher Liste steht das Öl?", "Öl steht auf der Einkaufsliste."),
    ("Zeig mir die Einkaufsliste", "Auf der Einkaufsliste stehen Milch, Brot und Öl."),
    ("Kommen Eier schon auf der Liste vor?", "Nein, auf der Liste stehen keine Eier."),
])
async def test_what_the_model_read_on_a_list_is_told(ask, model_server, message, answer):
    model_server.wants = "told"
    model_server.calls(READ_LIST).answers(answer)

    record = await ask(message)

    assert record["answer"] == answer and "claim_check" not in record


async def test_what_the_second_try_read_is_told(ask, model_server):
    """The first answer came without a read and was held back. The next one read the list."""
    told = "Öl steht auf der Einkaufsliste."
    model_server.wants = "told"
    model_server.answers("Das Öl steht jetzt drauf.").calls(READ_LIST).answers(told)

    record = await ask("Auf welcher Liste steht das Öl?")

    assert record["answer"] == told


# ── A request is still checked, whatever was read ─────────────────────────

@pytest.mark.parametrize("message, claim", [
    ("Erinner mich um acht an die Pillen", "Mach ich!"),
    ("Erinnerst du mich um neun an den Kuchen?", "Ja, ich erinnere dich um neun an den Kuchen."),
    ("Kannst du mich um neun an den Kuchen erinnern?", REMINDERS_TOLD),
])
async def test_a_reminder_claimed_next_to_the_list_is_held_back(ask, model_server, message, claim):
    model_server.answers(claim).answers(claim)

    record = await ask(message)

    assert record["answer"].startswith(NO_REMINDER)
    assert len(model_server.message_checks) == 1, "the message is the same on both tries"


@pytest.mark.parametrize("message", [
    "Was steht auf der Liste, und schreib Eier auf", "Was steht auf der Liste? Eier fehlen noch",
    "Können wir Eier auf die Liste setzen?", "Kann Eier noch auf die Liste?", "Eier auch auf die Liste?",
    "Schreib Eier auf die Liste?", "Stacky, setz Eier auf die Liste?", "Wie wärs mit Eiern auf der Liste?",
])
async def test_a_change_claimed_after_a_read_is_held_back(ask, model_server, message):
    claim = "Ja, Eier stehen jetzt neben Milch und Brot drauf."
    model_server.calls(READ_LIST).answers(claim).answers(claim)

    record = await ask(message)

    assert record["answer"].startswith(NOTHING_CHANGED)
    [check] = model_server.message_checks
    asked = check["messages"][-1]["content"]
    assert asked == f"Message: {message.removeprefix('Stacky, ')}", "the message alone, without the answer"


@pytest.mark.parametrize("word", ["", "maybe"], ids=["no word", "no verdict"])
async def test_without_a_word_on_the_message_the_answer_is_checked(ask, model_server, word):
    model_server.wants = word
    model_server.calls(READ_LIST).answers("Eier stehen drauf.").answers("Eier stehen drauf.")

    record = await ask("Kann Eier noch auf die Liste?")

    assert record["answer"].startswith(NOTHING_CHANGED)


async def test_a_claim_without_a_read_asks_nothing_about_the_message(ask, model_server):
    model_server.wants = "told"
    model_server.answers("Eier stehen drauf.").answers("Eier stehen drauf.")

    record = await ask("Kann Eier noch auf die Liste?")

    assert record["answer"].startswith(NOTHING_CHANGED) and model_server.message_checks == []
