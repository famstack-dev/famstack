"""Stacky sends a note or a link to a family member who is not in the chat.

Homer asks in his own chat, and the message goes into Marge's chat with
Stacky. It names Homer, because Marge must see who asked. Homer's answer ends
with a receipt line. A name that fits two people becomes a question, and a name
of nobody in the family gets no message.

The bot runs as the bot runner loads it, with a scripted model. The host API is
the stand-in `StackServer`: the lines it records are what `stack` would run.
"""

from __future__ import annotations

import pytest

from .matrix_bot import DIRECT
from .test_agent_own_runtime import StackServer

LINK = "http://home:42000/go/card/document-7f3a"
CARD = ("stack", {"command": "memory card document-7f3a"})


def _person(name: str, account: str = "", *aliases: str) -> dict:
    card_id = f"person-{name.split()[0].lower()}"
    return {"id": card_id, "title": name, "path": f"family/people/{card_id}.md",
            "meta": {"aliases": list(aliases), **({"account": account} if account else {})}}


@pytest.fixture
def host(bot, cards):
    """The host API behind the bot, and a family in which two people are "Mama"."""
    cards.people = [_person("Homer Simpson", "homer"), _person("Marge Simpson", "marge", "Mama"),
                    _person("Jacqueline Bouvier", "grandma", "Mama"),
                    _person("Bart Simpson", "bart"), _person("Lisa Simpson", "lisa"),
                    _person("Maggie Simpson")]
    server = StackServer(lambda argv: f"Bedingungen\nopen: {LINK}\n"
                         if argv[:2] == ["memory", "card"] else "Sent\n")
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


def _send(to: str, text: str) -> tuple[str, dict]:
    return "send", {"to": to, "text": text}


def _sent(host) -> list[tuple[str, str]]:
    """`(account, message)` of every send that reached the host."""
    sends = [line for line in host.lines if line[0] == "messages"]
    for line in sends:
        assert line[:3] == ["messages", "send", "--to"] and line[4:6] == ["--as", "agent"], line
        assert len(line) == 7, line
    return [(line[3], line[6]) for line in sends]


def _receipt(homeserver) -> list[str]:
    return [line for line in homeserver.sent[-1]["body"].splitlines() if line.startswith("✓ ")]


# ── A send ────────────────────────────────────────────────────────────────

async def test_a_note_goes_to_the_person_and_names_who_asked(bot, host, homeserver, model_server):
    """Given Homer's request, then Marge gets his words with his name. His answer
    has the text and the receipt line."""
    model_server.calls(CARD).calls(_send("Marge", f"Bedingungen {LINK}")) \
        .answers(f"Ich habe Marge geschickt: Bedingungen {LINK}")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == [("marge", f"Von Homer: Bedingungen {LINK}")]
    assert LINK in homeserver.sent[-1]["body"]
    assert _receipt(homeserver) == ["✓ An Marge geschickt."]
    # The model reads what was sent, because its answer has to show it.
    assert f"Von Homer: Bedingungen {LINK}" in model_server.requests[-1]["messages"][-1]["content"]


async def test_the_sender_line_is_in_the_language_of_the_turn(bot, host, homeserver, model_server):
    model_server.calls(_send("Marge", "Dinner is at seven")).answers("I sent it to Marge.")

    await bot.types("Please tell Marge that dinner is at seven o'clock this evening")

    assert _sent(host) == [("marge", "From Homer: Dinner is at seven")]
    assert _receipt(homeserver) == ["✓ Sent to Marge."]


async def test_two_people_are_two_sends_and_two_lines(bot, host, homeserver, model_server):
    model_server.calls(_send("Bart", "Kommt runter"), _send("Lisa", "Kommt runter")) \
        .answers("Beide wissen Bescheid.")

    await bot.types("Sag Bart und Lisa bitte, sie sollen jetzt runterkommen")

    assert [account for account, _ in _sent(host)] == ["bart", "lisa"]
    assert _receipt(homeserver) == ["✓ An Bart geschickt.", "✓ An Lisa geschickt."]


async def test_a_note_of_several_lines_arrives_whole(bot, host, model_server):
    """The host API reads one line for each command."""
    model_server.calls(_send("Marge", "Einkaufen:\n\nMilch\nEier")).answers("Geschickt.")

    await bot.types("Schick Marge bitte, was wir noch einkaufen müssen")

    assert _sent(host) == [("marge", "Von Homer: Einkaufen: Milch Eier")]


async def test_the_same_note_goes_out_once_in_a_turn(bot, host, homeserver, model_server):
    """The model can repeat a call that worked, also under another name of the person."""
    model_server.calls(_send("Marge", "Essen ist fertig")) \
        .calls(_send("marge simpson", "Essen ist fertig")).answers("Geschickt.")

    await bot.types("Sag Marge bitte, dass das Essen fertig ist")

    assert len(host.lines) == 1
    assert _receipt(homeserver) == ["✓ An Marge geschickt."]


@pytest.mark.parametrize("said", [
    "Schick Mama bitte, also Marge, dass das Essen fertig ist",
    "Marge, bitte",
    "Sag ihr bitte, dass das Essen fertig ist"],
    ids=["the synonym and the name", "the answer to the question", "nobody"])
async def test_a_message_without_doubt_goes_to_the_person_the_model_names(
        bot, host, model_server, said):
    model_server.calls(_send("Marge", "Essen ist fertig")).answers("Geschickt.")

    await bot.types(said)

    assert _sent(host) == [("marge", "Von Homer: Essen ist fertig")]


async def test_a_synonym_of_one_person_sends_to_them(bot, host, cards, model_server):
    cards.people[0] = _person("Homer Simpson", "homer", "Dad")
    model_server.calls(_send("Homer", "Essen ist fertig")).answers("Geschickt.")

    await bot.types("Sag Dad bitte, dass das Essen fertig ist")

    assert [account for account, _ in _sent(host)] == ["homer"]


async def test_a_shared_synonym_in_the_news_does_not_hold_back_a_named_person(
        bot, host, model_server):
    """Bart gets the message, because he is named without doubt. "Mama" is only its news."""
    model_server.calls(_send("Bart", "Mama kommt später")).answers("Geschickt.")

    await bot.types("Sag Bart bitte, dass Mama heute später kommt")

    assert _sent(host) == [("bart", "Von Homer: Mama kommt später")]


# ── Nothing is sent ───────────────────────────────────────────────────────

async def test_a_name_of_two_people_is_a_question(bot, host, homeserver, model_server):
    """The turn ends with the question, and the model does not pick one."""
    model_server.calls(_send("Mama", "Essen ist fertig")).answers("Geschickt.")

    await bot.types("Sag Mama bitte, dass das Essen fertig ist")

    body = homeserver.sent[-1]["body"]
    assert host.lines == [] and len(model_server.requests) == 1
    assert "Marge Simpson" in body and "Jacqueline Bouvier" in body and body.endswith("?")


@pytest.mark.parametrize("to", ["Marge", "Jacqueline", "Bart", "Ned"])
async def test_a_synonym_of_two_people_is_a_question_whatever_name_the_model_passes(
        bot, host, homeserver, model_server, to):
    """The model can resolve "Mama" itself. The asker's own words decide, not its choice."""
    model_server.calls(_send(to, "Homer kommt später")).answers("Geschickt.")

    await bot.types("schreib Mama, dass ich später komme")

    assert host.lines == [] and len(model_server.requests) == 1
    assert homeserver.sent[-1]["body"] == (
        "Mit Mama kann ich Jacqueline oder Marge meinen. Wem soll ich es schicken?")


@pytest.mark.parametrize("said", [
    "schreib mama, dass ich später komme", "schreib mama, also marge, dass ich später komme"],
    ids=["the synonym", "a clear name in lowercase settles nothing"])
async def test_a_synonym_of_two_people_typed_in_lowercase_is_a_question(
        bot, host, homeserver, model_server, said):
    """People often type a chat message without capitals."""
    model_server.calls(_send("Marge", "Homer kommt später")).answers("Geschickt.")

    await bot.types(said)

    assert host.lines == [] and len(model_server.requests) == 1
    assert homeserver.sent[-1]["body"] == (
        "Mit mama kann ich Jacqueline oder Marge meinen. Wem soll ich es schicken?")


async def test_two_people_with_one_first_name_are_asked_about_by_their_full_names(
        bot, host, cards, homeserver, model_server):
    cards.people += [_person("Abe Simpson", "abe", "Opa"),
                     {**_person("Abe Bouvier", "abraham", "Opa"), "id": "person-abraham"}]
    model_server.calls(_send("Abe Simpson", "Homer kommt später")).answers("Geschickt.")

    await bot.types("schreib Opa, dass ich später komme")

    body = homeserver.sent[-1]["body"]
    assert host.lines == [] and "Abe Simpson" in body and "Abe Bouvier" in body


async def test_a_name_of_nobody_in_the_family_gets_no_message(bot, host, homeserver, model_server):
    model_server.calls(_send("Ned", "Essen ist fertig")).answers("Ich habe es Ned geschickt.")

    await bot.types("Sag Ned bitte, dass das Essen fertig ist")

    body = homeserver.sent[-1]["body"]
    assert host.lines == []
    assert "Ich kann nur Leuten aus der Familie schreiben." in body
    assert "Ich habe es Ned geschickt." not in body


async def test_a_person_without_an_account_gets_no_message(bot, host, homeserver, model_server):
    model_server.calls(_send("Maggie", "Essen ist fertig")).answers("Geschickt.")

    await bot.types("Sag Maggie bitte, dass das Essen fertig ist")

    assert host.lines == []
    assert "Maggie hat noch keinen Chat mit mir." in homeserver.sent[-1]["body"]


async def test_a_person_without_a_private_chat_is_told_in_the_same_words(
        bot, host, homeserver, model_server):
    """`stack messages send` finds no private chat, and says so in English."""
    host.reply = "✗ Bart has no private chat with Stacky yet.\nstack-exit: 1\n"
    model_server.calls(_send("Bart", "Essen ist fertig")).answers("Geschickt.")

    await bot.types("Sag Bart bitte, dass das Essen fertig ist")

    assert "Bart hat noch keinen Chat mit mir." in homeserver.sent[-1]["body"]
    assert _receipt(homeserver) == []


async def test_another_failure_of_the_send_is_told_with_its_reason(
        bot, host, homeserver, model_server):
    host.reply = "Messages is not running\nstack-exit: 1\n"
    model_server.calls(_send("Bart", "Essen ist fertig")).answers("Geschickt.")

    await bot.types("Sag Bart bitte, dass das Essen fertig ist")

    assert "Messages is not running" in homeserver.sent[-1]["body"]
    assert _receipt(homeserver) == []


@pytest.mark.parametrize("fields", [{"to": "Marge"}, {"text": "Hallo"}, {"to": " ", "text": "Hallo"}])
async def test_a_call_without_a_person_or_a_text_sends_nothing(bot, host, homeserver, model_server,
                                                               fields):
    model_server.calls(("send", fields)).answers("Geschickt.")

    await bot.types("Schick Marge bitte eine Nachricht von mir")

    assert host.lines == [] and _receipt(homeserver) == []
    assert "Geschickt." not in homeserver.sent[-1]["body"]


async def test_a_fourth_send_in_one_turn_is_refused_and_the_next_turn_sends_again(
        bot, host, homeserver, model_server):
    for n in range(1, 5):
        model_server.calls(_send("Marge", f"Nummer {n}"))
    model_server.answers("Alles geschickt.")

    await bot.types("Schick Marge bitte vier einzelne Nachrichten")

    assert [text for _, text in _sent(host)] == [f"Von Homer: Nummer {n}" for n in (1, 2, 3)]
    assert "drei" in homeserver.sent[-1]["body"]
    assert "Alles geschickt." not in homeserver.sent[-1]["body"]

    model_server.calls(_send("Marge", "Nummer 4")).answers("Geschickt.")
    await bot.types("Dann schick Marge bitte jetzt die vierte Nachricht")
    assert _sent(host)[-1] == ("marge", "Von Homer: Nummer 4")


@pytest.mark.parametrize("line", ['messages send --to marge "Essen ist fertig"',
                                  'messages send --to "" famchat "Essen ist fertig"'])
async def test_a_send_written_as_a_command_does_not_run(bot, host, model_server, line):
    """A command line would leave out who asked. The model reads which tool to use."""
    model_server.calls(("stack", {"command": line})).answers("Geschickt.")

    await bot.types("Sag Marge bitte, dass das Essen fertig ist")

    assert host.lines == []
    assert "`send` tool" in model_server.requests[-1]["messages"][-1]["content"]


# ── Links ─────────────────────────────────────────────────────────────────

MADE_UP = "https://vault.example.com/family/documents/bedingungen.md"


@pytest.mark.parametrize("written", [
    LINK.replace("home:42000", "hone:42000"), LINK.replace("http://home:42000", "vault.example.com"),
    f"{LINK}#page=2"], ids=["a mistyped host", "no scheme", "an added page"])
async def test_a_mistyped_link_is_sent_as_the_command_printed_it(bot, host, model_server, written):
    model_server.calls(CARD).calls(_send("Marge", f"Hier: {written}.")).answers("Geschickt.")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == [("marge", f"Von Homer: Hier: {LINK}.")]


@pytest.mark.parametrize("link", [MADE_UP, MADE_UP.removeprefix("https://"), MADE_UP.upper()])
async def test_a_link_no_command_printed_is_not_sent(bot, host, homeserver, model_server, link):
    """The model made the address up from the card's path. It would open nothing, or
    a stranger's page."""
    model_server.calls(CARD).calls(_send("Marge", f"Bedingungen {link}")).answers("Geschickt.")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == [] and _receipt(homeserver) == []
    told = model_server.requests[-1]["messages"][-1]["content"]
    assert link in told and "copy the link" in told.lower()
    body = homeserver.sent[-1]["body"]
    assert "An Marge habe ich nichts geschickt." in body and "copy" not in body.lower()


async def test_one_made_up_link_next_to_a_printed_one_sends_nothing(bot, host, model_server):
    model_server.calls(CARD).calls(_send("Marge", f"{LINK} und {MADE_UP}")).answers("Geschickt.")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == []


async def test_a_refused_link_that_the_model_corrects_is_told_as_sent(
        bot, host, homeserver, model_server):
    model_server.calls(_send("Marge", f"Bedingungen {MADE_UP}")).calls(CARD) \
        .calls(_send("Marge", f"Bedingungen {LINK}")).answers(f"Geschickt: {LINK}")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == [("marge", f"Von Homer: Bedingungen {LINK}")]
    assert homeserver.sent[-1]["body"] == f"Geschickt: {LINK}\n\n✓ An Marge geschickt."


@pytest.mark.parametrize("later", ["Bedingungen kommen gleich", "Essen ist fertig"],
                         ids=["the text without its link", "another message"])
async def test_a_later_message_without_a_link_does_not_hide_the_refused_link(
        bot, host, homeserver, model_server, later):
    """The person who asked must not read only "An Marge geschickt" while the link
    never went out."""
    model_server.calls(_send("Marge", f"Bedingungen {MADE_UP}")) \
        .calls(_send("Marge", later)).answers("Geschickt.")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == [("marge", f"Von Homer: {later}")]
    assert "An Marge habe ich nichts geschickt." in homeserver.sent[-1]["body"]


async def test_a_link_printed_earlier_in_the_same_reply_counts(bot, host, model_server):
    model_server.calls(CARD, _send("Marge", f"Bedingungen {LINK}")).answers("Geschickt.")

    await bot.types("Schick Marge bitte den Link zu den Zahnbedingungen")

    assert _sent(host) == [("marge", f"Von Homer: Bedingungen {LINK}")]


async def test_words_with_dots_and_slashes_are_no_links(bot, host, model_server):
    text = "Treffen am 3.1. um 7/8 Uhr, z.B. bei Moe und/oder im Park, Datei notes/zelt.md"
    model_server.calls(_send("Marge", text)).answers("Geschickt.")

    await bot.types("Sag Marge bitte, wann und wo wir uns treffen")

    assert _sent(host) == [("marge", f"Von Homer: {text}")]


# ── The resting state ─────────────────────────────────────────────────────

async def test_a_send_changes_nothing_at_the_start_of_the_prompt(bot, host, model_server):
    """The engine serves the prompt from its cache only while its bytes stay the same."""
    model_server.calls(_send("Marge", "Essen ist fertig")).answers("Geschickt.").answers("Gern.")

    await bot.types("Sag Marge bitte, dass das Essen fertig ist")
    await bot.types("Das war sehr nett von dir", room=DIRECT)

    first, *_, last = model_server.requests
    assert last["tools"] == first["tools"]
    assert "send" in [tool["function"]["name"] for tool in first["tools"]]
    assert last["messages"][:len(first["messages"])] == first["messages"]
