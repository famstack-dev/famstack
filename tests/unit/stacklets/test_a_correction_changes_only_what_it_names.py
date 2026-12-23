"""A correction by reply changes only what it names; a question or a failed answer changes nothing.

Marge files a note that names Bart and replies in its thread "nicht Bart,
Lisa". The card then names Lisa, and its title, tags and text keep all
that did not name Bart. A photo whose day is corrected changes only its
date. A question in the thread changes nothing, and a model that answers
no object leaves the card as it is, with a reply that says so. Filing a
card asks no correction at all.

The tests start where the family does: Marge's message and reply in her
room, given to the archivist as the bot runner loads it (`ChatRoom`,
`tests/archivist_chat.py`), filed through the capture pipeline into the
real curator of memory's test instance. Only the model stands in, and
it answers the correction's steps (`stack.filing.correction.split`) as a
model would.
"""

from __future__ import annotations

import pytest

from stack.frontmatter import parse
from tests.archivist_chat import MARGE, PIXEL, ChatRoom, ModelAnswers
from tests.memory.unit.instance import running_memory

PEOPLE = {f"family/people/{pid}.md": f"---\ntype: person\ncard_id: person-{pid}\ntitle: {name}\n---\n"
          for pid, name in (("homer", "Homer Simpson"), ("marge", "Marge Simpson"),
                            ("bart", "Bart Simpson"), ("lisa", "Lisa Simpson"))}

TENT = ("Bart wants the big tent for the school trip next month. It costs 120 dollars at the "
        "camping shop in the mall, and the shop holds it until Friday if we call them first.")
TENT_FILED = {"title": "Bart's tent for the school trip", "persons": ["Bart"],
              "tags": ["camping", "school"], "summary": "The big tent for the trip."}
QUESTION_ANSWER = {"persons": {"add": [], "remove": []}, "title": None, "date": None,
                   "tags": {"add": [], "remove": []}, "content_fact_wrong": False, "fact_changes": []}


@pytest.fixture
def memory(tmp_path, monkeypatch):
    with running_memory(tmp_path / "data", PEOPLE, seeded_by="memory-bot",
                        seeded_as="seed: the Simpsons") as memory:
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(memory.vault))
        monkeypatch.setenv("MEDIA_ARCHIVE_DIR", str(memory.media))
        monkeypatch.setenv("LANGUAGE", "en")
        yield memory


@pytest.fixture
async def chat(tmp_path, memory, httpserver):
    room = ChatRoom(tmp_path, memory, httpserver, ModelAnswers(TENT_FILED))
    yield room
    await room.close()


def card_of(chat, memory, notice) -> tuple[dict, str]:
    """The frontmatter and the body of the card a notice links to, as Forgejo holds it."""
    text = memory.text(chat.envelope(notice)["data"]["vault_path"])
    return parse(text), text


async def test_not_bart_lisa_names_lisa_and_keeps_the_rest(chat, memory):
    """Given a note filed for Bart with the tags camping and school, when
    Marge replies "nicht Bart, Lisa", then the card names Lisa, its title
    follows, its tags stay, and its text names Lisa where it named Bart."""
    chat.model.corrections.append({
        "persons": {"add": ["Lisa"], "remove": ["Bart"]},
        "fact_changes": [{"old": "Bart", "new": "Lisa"}],
        "clean": TENT.replace("Bart", "Lisa")})
    await chat.says(MARGE, TENT, event_id="$tent")
    filed, _ = card_of(chat, memory, chat.notices()[-1])

    await chat.says(MARGE, "nicht Bart, Lisa", event_id="$fix", thread="$tent")

    head, text = card_of(chat, memory, chat.notices()[-1])
    assert head["persons"] == ["lisa"]
    assert head["title"] == "Lisa's tent for the school trip"
    assert head["tags"] == filed["tags"]
    assert "Lisa wants the big tent" in text
    assert "Bart wants" not in text.split("## Sources", 1)[0]


async def test_a_photos_date_correction_changes_only_its_date(chat, memory):
    """Given a photo filed as a card, when Marge says it was on another
    day, then only the card's date changes."""
    chat.model.corrections.append({"date": "2025-11-25"})
    await chat.sends_file(MARGE, PIXEL, "tent.png", msgtype="m.image", mimetype="image/png",
                          caption="The tent Bart wants", event_id="$photo")
    filed, _ = card_of(chat, memory, chat.notices()[-1])

    await chat.says(MARGE, "das war am Dienstag, 25.11.", event_id="$fix", thread="$photo")

    head, _ = card_of(chat, memory, chat.notices()[-1])
    assert str(head["date"]) == "2025-11-25"
    assert {k: v for k, v in head.items() if k not in ("date", "updated")} == \
        {k: v for k, v in filed.items() if k not in ("date", "updated")}


async def test_a_question_in_the_thread_changes_nothing(chat, memory):
    """Given the filed note, when Marge asks a question in its thread,
    then the card keeps its title, people, tags and text."""
    chat.model.corrections.append(QUESTION_ANSWER)
    await chat.says(MARGE, TENT, event_id="$tent")
    filed, filed_text = card_of(chat, memory, chat.notices()[-1])

    await chat.says(MARGE, "Is the shop open on Sunday?", event_id="$ask", thread="$tent")

    head, text = card_of(chat, memory, chat.notices()[0])
    assert {k: head[k] for k in ("title", "persons", "tags")} == \
        {k: filed[k] for k in ("title", "persons", "tags")}
    assert text.split("## Sources", 1)[0] == filed_text.split("## Sources", 1)[0]


async def test_a_broken_answer_leaves_the_card_and_says_it_was_not_changed(chat, memory):
    """Given the filed note, when the model answers Marge's correction
    with no object, then the card gets no commit and the reply says the
    card was not changed."""
    chat.model.corrections.append({})
    await chat.says(MARGE, TENT, event_id="$tent")
    commits = memory.new_commits()

    await chat.says(MARGE, "nicht Bart, Lisa", event_id="$fix", thread="$tent")

    assert memory.new_commits() == commits, "the card is not rewritten"
    assert "The card was not changed" in chat.notices()[-1].body


async def test_filing_a_card_asks_no_correction(chat, memory):
    """Given no reply in the thread, when Marge's note is filed, then the
    model is asked no correction."""
    await chat.says(MARGE, TENT, event_id="$tent")

    assert chat.model.conversations == []
