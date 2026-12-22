"""A diary card keeps the changes people made to it when the compile rebuilds it (ADR-026).

A card's record holds its changes. The compile rebuilds a card from its
messages. Then it applies those changes in order. A person's title or a
chat correction therefore survives a new reply or a rebuild.

Each test drives the compile as the admin runs it (`./stack memory
diary`), with the room on the stand-in Synapse. A correction goes through
the bot runner's `correct` command, as the archivist calls it. The
stand-in model gives a corrected card back as it was shown, with the date
"2026-10-03" when the correction says "Saturday". The family is the
Simpsons.
"""

# ruff: noqa: F811  (the imported fixtures are used as test parameters)
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import re

import pytest

from tests.memory.unit.test_memory_diary_compile import (  # noqa: F401  (fixtures)
    ENTRIES, LISA, Model, bot_command, bot_runner, brain, commits_since, diary, head, memory, room,
)

SATURDAY = "2026-10-03"


class SaturdayModel(Model):
    """The stand-in model. A correction that says "Saturday" moves the date.

    A correction that says "well" changes no field: it keeps the description "A note."."""

    async def complete(self, role, prompt: str, **kw) -> str:
        answer = await super().complete(role, prompt, **kw)
        if prompt.startswith("A family member corrected an entry") and "Saturday" in prompt:
            return json.dumps({**json.loads(answer), "date": SATURDAY})
        if prompt.startswith("A family member corrected an entry") and "well" in prompt:
            return json.dumps({**json.loads(answer), "description": "A note."})
        return answer


@pytest.fixture
def model() -> Model:
    return SaturdayModel()


def bot_command_runs(bot_command, model, *args: str) -> dict:
    """The compile in the bot runner, as the archivist asks for its report with `--json`."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        asyncio.run(bot_command.run(model, list(args)))
    return json.loads(out.getvalue()) if args else {}


def the_card(memory, about: str = "") -> tuple[str, dict, dict]:
    """The one diary card, or the one whose words hold `about`: its path, its fields and its record."""
    from stack.frontmatter import parse
    [(path, text)] = [(p, t) for p, t in memory.pages(ENTRIES).items() if about in t]
    return path, parse(text), json.loads(memory.forgejo.file(path.removesuffix(".md") + ".json"))


def lisa_retitles(memory, title: str, about: str = "") -> None:
    """Lisa changes the card's title on its page: the card and a change in its record."""
    path, _, record = the_card(memory, about)
    text = memory.pages(ENTRIES)[path]
    record["changes"] = [{"by": "lisa", "at": "2026-10-02T10:00:00Z", "via": "page",
                          "ops": [{"op": "set", "field": "title", "value": title}]}]
    memory.edited_in_forgejo(
        {path: re.sub(r"^title: .*$", f"title: {title}", text, flags=re.M)
         .replace("# " + text.split("\n# ", 1)[1].splitlines()[0], "# " + title, 1),
         path.removesuffix(".md") + ".json": json.dumps(record, indent=2) + "\n"},
        by="lisa", subject="a title on the page")


def test_a_reply_rewrites_the_entry_and_keeps_the_title_a_person_set(memory, room, diary):
    """Given Lisa changed an entry's title.
    When a reply arrives and the diary compiles.
    Then the card holds the reply and Lisa's title.
    And her change is still in its record."""
    line = room.says("marge", LISA)
    diary.runs()
    lisa_retitles(memory, "Lisa's big concert")

    room.answers("homer", line, "She was the best one on stage.")
    diary.runs()

    path, fields, record = the_card(memory)
    assert fields["title"] == "Lisa's big concert"
    assert "She was the best one on stage." in memory.pages(ENTRIES)[path]
    assert [c["by"] for c in record["changes"]] == ["lisa"]


def test_a_correction_in_chat_survives_the_rebuild_under_its_new_day(memory, room, diary):
    """Given an entry corrected in chat ("That was on Saturday").
    When the diary is rebuilt.
    Then the card sits under the new day with the corrected fields.
    And its record names the words said and the reply."""
    room.says("marge", LISA)
    diary.runs()
    path, _, _ = the_card(memory)
    entry_id = path.removesuffix(".md").rsplit("-", 1)[-1]
    diary.runs("correct", entry_id, "--by", "marge", "--event", "$fix1:simpson",
               "--text", "That was on Saturday.")

    diary.runs("--rebuild")

    path, fields, record = the_card(memory)
    assert "2026-10-03" in path and str(fields["date"]) == SATURDAY
    [change] = record["changes"]
    assert (change["by"], change["via"], change["said"], change["source"]) == (
        "marge", "chat", "That was on Saturday.", "$fix1:simpson")
    assert {"op": "set", "field": "date", "value": SATURDAY} in change["ops"]


def test_a_night_with_nothing_new_writes_no_card_and_makes_no_commit(memory, room, diary):
    """Given a card with a change of Lisa's.
    When nothing is new in the room and the diary compiles.
    Then no card is written and no commit is made."""
    room.says("marge", LISA)
    diary.runs()
    lisa_retitles(memory, "Lisa's big concert")
    mark = head(memory)

    diary.runs()

    assert commits_since(memory, mark) == []


def test_a_run_on_a_close_marker_keeps_a_persons_title_and_removes_no_card(memory, room, diary):
    """Given a card with a title Lisa set, and then a new memory ended by "--".
    When the archivist runs the compile with `--since-filed`.
    Then the new memory gets its card and the report removes no card.
    And Lisa's card keeps her title and her change in its record."""
    line = room.says("marge", LISA)
    diary.runs()
    room.files_the_card(line)
    lisa_retitles(memory, "Lisa's big concert")
    room.says("marge", "Maggie said her first word today.")
    room.says("marge", "--")

    report = json.loads(diary.runs("--json", "--since-filed").strip().splitlines()[-1])

    assert [c["state"] for c in report["cards"]] == ["new"]
    assert report["removed"] == []
    assert len(memory.pages(ENTRIES)) == 2
    _, fields, record = the_card(memory, "concert")
    assert fields["title"] == "Lisa's big concert"
    assert [c["by"] for c in record["changes"]] == ["lisa"]


def test_an_entry_gone_from_the_room_keeps_a_card_a_person_changed_and_the_report_names_it(
        memory, room, bot_command, model):
    """Given a card with a change of Lisa's.
    When its only message is deleted in the room and the diary compiles.
    Then the card and its record stay, with Lisa's title.
    And the report names the entry as kept, not as removed."""
    room.says("marge", LISA)
    room.says("homer", "We built a treehouse in the backyard.")
    bot_command_runs(bot_command, model)
    lisa_retitles(memory, "Lisa's big concert", about="saxophone")
    lisa_path, _, _ = the_card(memory, "saxophone")
    room.events.pop(0)

    answer = bot_command_runs(bot_command, model, "--json")

    assert lisa_path in memory.pages(ENTRIES)
    assert memory.forgejo.file(lisa_path.removesuffix(".md") + ".json") is not None
    assert "Lisa's big concert" in memory.pages(ENTRIES)[lisa_path]
    assert [r["title"] for r in answer["kept"]] == ["Lisa's big concert"]
    assert answer["removed"] == []


def test_a_correction_that_changes_no_field_is_applied_once_when_it_arrives_twice(memory, room, diary, model):
    """Given an entry corrected in chat with words that change no field.
    When the same reply is delivered again.
    Then the model reads the correction once.
    And the record holds one change for the reply, with no operations."""
    room.says("marge", LISA)
    diary.runs()
    path, _, _ = the_card(memory)
    entry_id = path.removesuffix(".md").rsplit("-", 1)[-1]
    asked = ("correct", entry_id, "--by", "marge", "--event", "$prose:simpson",
             "--text", "She played it very well.")
    diary.runs(*asked)

    diary.runs(*asked)

    assert len(model.corrections) == 1
    _, _, record = the_card(memory)
    [change] = record["changes"]
    assert (change["source"], change["ops"]) == ("$prose:simpson", [])


def test_a_rebuild_of_an_entry_with_an_empty_change_writes_the_same_card(memory, room, diary):
    """Given an entry whose record holds a change with no operations.
    When the diary is rebuilt.
    Then the card is the same as before the rebuild."""
    room.says("marge", LISA)
    diary.runs()
    path, _, _ = the_card(memory)
    entry_id = path.removesuffix(".md").rsplit("-", 1)[-1]
    diary.runs("correct", entry_id, "--by", "marge", "--event", "$prose:simpson",
               "--text", "She played it very well.")
    before = memory.pages(ENTRIES)[path]

    diary.runs("--rebuild")

    assert memory.pages(ENTRIES) == {path: before}
