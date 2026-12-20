"""A note keeps every correction made to it when it is filed again.

The correction can come from any surface. A correction of a note is
written into its record (ADR-026). A rebuild replays the record after the
model. A later correction by someone else therefore does not bring back
what an earlier one removed.

These tests start where a person does. One start is a change sent to the
curator's card endpoint (the page and the command send the same). The
other is a reply in the note's thread, given to the archivist as the bot
runner loads it. They assert what the memory holds afterwards: the card
and its record.

- a tag added at the endpoint, then removed by a reply, stays removed;
- the record holds both of those changes;
- a tag a reply added and the endpoint removed does not return when another reply changes the date;
- a recorded change stays after a date correction;
- a reply that changed no field is recorded, and a later page edit stays after another reply;
- a reply from before the update is not read again once the update recorded the note's replies.
"""

from __future__ import annotations

import json

import pytest

from stack.cards.record import changes_of
from stack.frontmatter import parse
from stacklets.memory.record_changes import record_changes
from tests.archivist_chat import MARGE, ChatRoom, ModelAnswers
from tests.memory.unit.instance import running_memory
from tests.memory.unit.simpsons_cards import VAULT

LISA, BART = "@lisa:simpson", "@bart:simpson"
PEOPLE = VAULT
FILED = {"title": "Camping trip", "persons": ["Marge"], "tags": [], "summary": "A trip."}
WORDS = ("We go camping on the first weekend of December, and somebody has to bring the big tent "
         "and the lamps from the shed.")


@pytest.fixture
def memory(tmp_path, monkeypatch):
    with running_memory(tmp_path / "data", PEOPLE, seeded_by="memory-bot", seeded_as="seed: the Simpsons") as memory:
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(memory.vault))
        monkeypatch.setenv("MEDIA_ARCHIVE_DIR", str(memory.media))
        monkeypatch.setenv("LANGUAGE", "en")
        yield memory


@pytest.fixture
async def room(tmp_path, memory, httpserver):
    chat = ChatRoom(tmp_path, memory, httpserver, ModelAnswers(FILED))
    yield chat
    await chat.close()


async def a_filed_note(chat) -> tuple[str, str]:
    """Marge's note, filed from the room: its path and card id."""
    await chat.says(MARGE, WORDS, event_id="$trip")
    path = chat.envelope(chat.notices()[-1])["data"]["vault_path"]
    return path, parse(chat.memory.text(path))["card_id"]


def edits_at_the_endpoint(memory, card_id: str, fields: dict, by: str) -> None:
    """A person's change sent to the curator, as the page and the command send it."""
    _, version = memory.api.card(card_id)
    try:
        memory.api.edit(card_id, fields, version=version, by=by)
    except Exception as e:
        raise AssertionError(getattr(e, 'errors', e))


def record_of(memory, path: str) -> dict:
    return json.loads(memory.text(path.removesuffix(".md") + ".json"))


def tags_of(memory, path: str) -> list[str]:
    return list(parse(memory.text(path)).get("tags") or [])


async def test_a_tag_added_at_the_endpoint_stays_removed_after_a_reply_removes_it(room, memory):
    """Given Marge added the tag `tent` at the endpoint. When Lisa replies "remove the tent tag".
    Then the note has no `tent`.

    Its record holds both changes in order."""
    room.memory = memory
    path, card_id = await a_filed_note(room)
    edits_at_the_endpoint(memory, card_id, {"tags": ["tent"]}, "marge")
    room.model.corrections.append({"tags": {"add": [], "remove": ["tent"]}})

    await room.says(LISA, "remove the tent tag", event_id="$fix", thread="$trip")

    assert "tent" not in tags_of(memory, path)
    first, second = changes_of(record_of(memory, path))
    assert (first.by, first.via) == ("marge", "command")
    assert (second.by, second.via, second.source) == ("lisa", "chat", "$fix")
    assert second.said == "remove the tent tag"


async def test_a_change_made_by_a_reply_and_undone_at_the_endpoint_stays_undone_after_another_reply(room, memory):
    """Given Lisa added `tent` by a reply and Marge removed it at the endpoint.
    When Bart replies with a new date. Then the date changes and `tent` stays off.

    Bart's change holds only the date."""
    room.memory = memory
    path, card_id = await a_filed_note(room)
    room.model.corrections.append({"tags": {"add": ["tent"], "remove": []}})
    await room.says(LISA, "add the tent tag", event_id="$add", thread="$trip")
    edits_at_the_endpoint(memory, card_id, {"tags": []}, "marge")
    room.model.corrections.append({"date": "2026-12-02"})

    await room.says(BART, "it was on 2 December", event_id="$date", thread="$trip")

    assert "tent" not in tags_of(memory, path)
    assert str(parse(memory.text(path))["date"]) == "2026-12-02"
    # The reply that a change already names is not sent to the model again.
    assert "add the tent tag" not in json.dumps(room.model.conversations[-1])
    *_, last = changes_of(record_of(memory, path))
    assert (last.by, last.source) == ("bart", "$date")
    assert [op["field"] for op in last.ops] == ["date"]


async def test_a_recorded_change_stays_after_a_date_correction(room, memory):
    """Given Marge's change of the title is recorded. When a reply corrects the date.
    Then the title is still hers."""
    room.memory = memory
    path, card_id = await a_filed_note(room)
    edits_at_the_endpoint(memory, card_id, {"title": "Tent weekend"}, "marge")
    room.model.corrections.append({"date": "2026-12-02"})

    await room.says(LISA, "it was on 2 December", event_id="$date", thread="$trip")

    fields = parse(memory.text(path))
    assert (fields["title"], str(fields["date"])) == ("Tent weekend", "2026-12-02")


async def test_a_reply_that_changed_no_field_is_not_read_again_and_a_later_title_stays(room, memory):
    """Given Lisa's reply changed only the note's text. When Marge then sets the title at the
    endpoint and Lisa replies again. Then the title is Marge's.

    The first reply is not sent to the model again: its change in the record has no operations."""
    room.memory = memory
    path, card_id = await a_filed_note(room)
    room.model.corrections.append({"clean": "We go camping in December. Bring the big tent."})
    await room.says(LISA, "it is the big tent, not the small one", event_id="$prose", thread="$trip")
    edits_at_the_endpoint(memory, card_id, {"title": "Tent weekend"}, "marge")
    room.model.corrections.append({"date": "2026-12-02"})

    await room.says(LISA, "it was on 2 December", event_id="$date", thread="$trip")

    assert parse(memory.text(path))["title"] == "Tent weekend"
    assert "not the small one" not in json.dumps(room.model.conversations[-1])
    prose, page, date = changes_of(record_of(memory, path))
    assert (prose.source, prose.ops) == ("$prose", ())
    assert (page.by, date.source) == ("marge", "$date")


async def test_a_reply_from_before_the_update_is_not_read_again_after_a_page_edit(room, memory):
    """Given Lisa added `tent` by a reply before the update. The record names no reply.
    When the update runs, Marge removes `tent` on the page and Bart replies with a new date.
    Then `tent` stays off, and Lisa's reply is not sent to the model again."""
    room.memory = memory
    path, card_id = await a_filed_note(room)
    room.model.corrections.append({"tags": {"add": ["tent"], "remove": []}})
    await room.says(LISA, "add the tent tag", event_id="$add", thread="$trip")
    side = path.removesuffix(".md") + ".json"
    before_the_update = {k: v for k, v in record_of(memory, path).items() if k != "changes"}
    memory.edited_in_forgejo({side: json.dumps(before_the_update, indent=2) + "\n"}, by="memory-bot")

    record_changes(memory.api, memory.vault)
    edits_at_the_endpoint(memory, card_id, {"tags": []}, "marge")
    room.model.corrections.append({"date": "2026-12-02"})
    await room.says(BART, "it was on 2 December", event_id="$date", thread="$trip")

    assert "tent" not in tags_of(memory, path)
    assert "add the tent tag" not in json.dumps(room.model.conversations[-1])
    update, page, date = changes_of(record_of(memory, path))
    assert (update.via, update.source, update.ops) == ("migration", "$add", ())
    assert (page.by, date.source) == ("marge", "$date")
