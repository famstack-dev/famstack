"""The diary month's AI text, written as one conversation (`stacklets.memory.aibox`).

Driven through `aibox.write_due` on a vault of diary cards written the way the
compile writes them (`diary_cards.py`), with an AI that records the messages
it gets. What to assert: what the AI is sent (the instructions, the entries,
one turn for new ones, a fresh start), what is kept and shown, who may be
quoted, and the resting states (no call, no change to the store file).
"""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

import pytest

from stacklets.memory import aibox
from stacklets.memory.aibox.kinds import diary_entries
from stacklets.memory.bot.diary.card import Card, files
from stacklets.memory.bot.diary.pages import month_digest
from stacklets.memory.graph import load_graph
from tests.memory.unit.diary_cards import with_parts
from stacklets.memory.bot.diary.entries import Entry
from stacklets.memory.bot.diary.sources import sources_of_parts


class FakeAI:
    """Records the messages of each call and answers with the next scripted text."""

    def __init__(self, *answers: str, fail: bool = False):
        self.calls: list[list[dict]] = []
        self.answers = list(answers) or ["Bart turned eleven."]
        self.fail = fail

    async def converse(self, role, messages, **kwargs):
        self.calls.append([dict(m) for m in messages])
        if self.fail:
            raise RuntimeError("the AI server is down")
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def _entry_files(entry_id: str, body: str, *, on: str = "2026-11-03", sender: str = "homer",
                 bucket: str = "family") -> dict[str, str]:
    entry = with_parts(Entry(on=date.fromisoformat(on), confidence="sent", basis="", kind="text",
                             sender=sender, body=body, at=1_700_000_000_000 + len(entry_id),
                             event_ids=[f"${entry_id}"]))
    card = Card(entry_id=entry_id, on=entry.on, kind="text", sources=sources_of_parts(entry.parts, media={}),
                title=body[:20], card_id=f"diary-{entry_id}", confidence="sent")
    return files(card, bucket=bucket)


def _vault(tmp_path: Path, *cards: dict[str, str]):
    for card in cards:
        for rel, text in card.items():
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text(text, encoding="utf-8")
    return load_graph(tmp_path)


def _november(n: int, **kw) -> list[dict[str, str]]:
    return [_entry_files(f"n{i}", f"Entry number {i} about the grill.", on=f"2026-11-{i + 1:02d}", **kw)
            for i in range(n)]


def _store(tmp_path: Path, summaries: Path | None = None) -> aibox.BoxStore:
    return aibox.BoxStore(tmp_path / "state" / "boxes.json", summaries).load()


def _async(answer):
    """`answer` as the awaitable `write_due` asks."""
    async def ask() -> bool:
        return answer()
    return ask


def _write(graph, ai, store, kinds=None, quiet=None) -> int:
    async def always() -> bool:
        return True

    return asyncio.run(aibox.write_due(kinds or [aibox.DIARY_MONTH], graph, ai, store, quiet or always))


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setenv("STACK_TODAY", "2026-11-29")


def test_a_month_without_a_text_is_written_from_its_instructions_and_all_its_entries(tmp_path):
    graph = _vault(tmp_path, *_november(5))
    ai, store = FakeAI("Bart turned eleven."), _store(tmp_path)

    assert _write(graph, ai, store) == 1

    [messages] = ai.calls
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "diary page for 2026-11" in messages[0]["content"]
    assert all(f"Entry number {i} about the grill." in messages[1]["content"] for i in range(5))
    shown = aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store)
    assert (shown.text, shown.written, shown.newer) == ("Bart turned eleven.", "2026-11-29", 0)


def test_new_entries_are_one_more_turn_and_the_answer_replaces_the_text(tmp_path):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(5)), FakeAI("First."), store)
    graph = _vault(tmp_path, _entry_files("late1", "A late memo about pie.", on="2026-11-20"),
                   _entry_files("late2", "Another late memo about hats.", on="2026-11-21"))
    ai = FakeAI("Second.")

    _write(graph, ai, store)

    [messages] = ai.calls
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[2]["content"] == "First."
    assert "late memo about pie" in messages[3]["content"] and "late memo about hats" in messages[3]["content"]
    assert "Entry number 0" not in messages[3]["content"]
    assert aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store).text == "Second."


@pytest.mark.parametrize("change", ["edited", "deleted"])
def test_a_changed_or_deleted_entry_starts_the_conversation_again(tmp_path, change):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(5)), FakeAI("First."), store)
    if change == "edited":
        _vault(tmp_path, _entry_files("n2", "Entry number 2, corrected.", on="2026-11-03"))
    else:
        for path in tmp_path.rglob("*n2*"):
            path.unlink()
    ai = FakeAI("Again.")

    _write(load_graph(tmp_path), ai, store)

    [messages] = ai.calls
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "Entry number 0" in messages[1]["content"] and "Entry number 4" in messages[1]["content"]


def test_new_instructions_start_every_box_of_that_kind_again(tmp_path):
    graph = _vault(tmp_path, *_november(4))
    instructions = tmp_path / "month.md"
    instructions.write_text("Write about {key} in {language}. People: {people}.", encoding="utf-8")
    kind = aibox.BoxKind("diary-month", instructions, 3, aibox.DIARY_MONTH.group)
    store = _store(tmp_path)
    _write(graph, FakeAI("First."), store, [kind])
    instructions.write_text("Write about {key} in two lines.", encoding="utf-8")
    ai = FakeAI("Second.")

    _write(graph, ai, store, [kind])

    [messages] = ai.calls
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == "Write about 2026-11 in two lines."


def test_an_entry_in_a_persons_own_folder_is_in_no_message_and_not_counted_as_newer(tmp_path):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(4)), FakeAI("First."), store)
    graph = _vault(tmp_path, _entry_files("secret", "A surprise for Marge.", on="2026-11-25",
                                          sender="bart", bucket="bart"))
    ai = FakeAI("Second.")

    assert _write(graph, ai, store) == 0
    assert ai.calls == []
    assert aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store).newer == 0
    assert "surprise" not in json.dumps([e.body for e in diary_entries(graph)])


def test_a_month_with_two_readable_entries_has_no_call_and_no_box(tmp_path):
    graph = _vault(tmp_path, *_november(2), _entry_files("own", "Private.", on="2026-11-09", bucket="bart"))
    ai, store = FakeAI(), _store(tmp_path)

    assert _write(graph, ai, store) == 0
    assert ai.calls == [] and aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store) is None


def test_the_wikis_paragraph_for_an_unchanged_month_is_kept_without_a_call(tmp_path):
    graph = _vault(tmp_path, *_november(4))
    month = diary_entries(graph)
    summaries = tmp_path / "summaries.json"
    summaries.write_text(json.dumps({"summaries": {
        "2026-11": {"digest": month_digest(month), "text": "The wiki wrote this.", "prompt": "x"},
        "2026-10": {"digest": "stale", "text": "Never used.", "prompt": "x"}}}), encoding="utf-8")
    ai, store = FakeAI(), _store(tmp_path, summaries)

    assert _write(graph, ai, store) == 1

    assert ai.calls == []
    assert aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store).text == "The wiki wrote this."
    # The text carried over starts a conversation that a new entry can continue.
    more = _vault(tmp_path, _entry_files("late", "A late memo.", on="2026-11-20"))
    _write(more, ai, store)
    assert [m["role"] for m in ai.calls[0]] == ["system", "user", "assistant", "user"]


def test_a_month_whose_entries_changed_since_the_wiki_wrote_is_written_fresh(tmp_path):
    graph = _vault(tmp_path, *_november(4))
    summaries = tmp_path / "summaries.json"
    summaries.write_text(json.dumps({"summaries": {"2026-11": {"digest": "old", "text": "Old."}}}),
                         encoding="utf-8")
    ai, store = FakeAI("Fresh."), _store(tmp_path, summaries)

    _write(graph, ai, store)

    assert len(ai.calls) == 1
    assert aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store).text == "Fresh."


@pytest.mark.parametrize("ai", [FakeAI(fail=True), None])
def test_an_ai_that_fails_or_is_off_leaves_the_kept_text_as_it_was(tmp_path, ai):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(4)), FakeAI("First."), store)
    graph = _vault(tmp_path, _entry_files("late", "A late memo.", on="2026-11-20"))

    assert _write(graph, ai, store) == 0

    shown = aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store)
    assert (shown.text, shown.newer) == ("First.", 1)


def test_a_second_kind_with_its_own_instructions_is_written_without_a_change_to_the_package(tmp_path):
    graph = _vault(tmp_path, *_november(4))
    instructions = tmp_path / "year.md"
    instructions.write_text("Say how {key} went.", encoding="utf-8")
    kind = aibox.BoxKind("diary-year", instructions, 3, lambda g: {"2026": diary_entries(g)})
    ai, store = FakeAI("The year."), _store(tmp_path)

    assert _write(graph, ai, store, [kind]) == 1

    assert ai.calls[0][0]["content"] == "Say how 2026 went."
    assert aibox.kept(kind, "2026", graph, store).text == "The year."


def test_nothing_new_makes_no_call_and_leaves_the_store_file_unchanged(tmp_path):
    graph = _vault(tmp_path, *_november(4))
    store = _store(tmp_path)
    _write(graph, FakeAI("First."), store)
    before = store.path.stat().st_mtime_ns, store.path.read_bytes()
    ai = FakeAI()

    assert _write(graph, ai, _store(tmp_path)) == 0

    assert ai.calls == []
    assert (store.path.stat().st_mtime_ns, store.path.read_bytes()) == before


def test_the_writer_stops_when_the_memory_is_not_quiet_any_more(tmp_path):
    graph = _vault(tmp_path, *_november(4), *[_entry_files(f"o{i}", f"October {i}.", on=f"2026-10-{i + 1:02d}")
                                              for i in range(4)])
    ai, store = FakeAI(), _store(tmp_path)
    answers = iter([True, False])

    assert _write(graph, ai, store, quiet=_async(lambda: next(answers))) == 1
    assert len(ai.calls) == 1


def test_a_private_entry_is_in_no_message_the_ai_gets(tmp_path):
    graph = _vault(tmp_path, *_november(3), _entry_files("secret", "SECRET-SURPRISE for Marge.",
                                                         on="2026-11-25", sender="bart", bucket="bart"))
    ai = FakeAI()

    assert _write(graph, ai, _store(tmp_path)) == 1

    assert "SECRET-SURPRISE" not in json.dumps(ai.calls)


def _delete_entry(tmp_path: Path, entry_id: str) -> None:
    for path in tmp_path.rglob(f"*{entry_id}*"):
        path.unlink()


@pytest.mark.parametrize("ai", [FakeAI("Again."), None])
def test_a_deleted_entrys_words_leave_the_store_with_or_without_an_AI(tmp_path, ai):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(5)), FakeAI("First."), store)
    _delete_entry(tmp_path, "n2")

    _write(load_graph(tmp_path), ai, store)

    stored = store.path.read_text(encoding="utf-8")
    assert "Entry number 2" not in stored and "First." not in stored
    shown = aibox.kept(aibox.DIARY_MONTH, "2026-11", load_graph(tmp_path), store)
    assert shown is None if ai is None else shown.text == "Again."


@pytest.mark.parametrize("left", [2, 0])
def test_a_month_below_the_least_loses_its_box(tmp_path, left):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(5)), FakeAI("First."), store)
    for i in range(left, 5):
        _delete_entry(tmp_path, f"n{i}")

    _write(load_graph(tmp_path), FakeAI("Never."), store)

    assert "First." not in store.path.read_text(encoding="utf-8")
    assert store.get("diary-month", "2026-11") is None


@pytest.mark.parametrize("ai", [FakeAI("Fresh."), None])
def test_an_edited_entry_drops_the_box_and_the_writer_writes_it_fresh(tmp_path, ai):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(5)), FakeAI("First."), store)
    _vault(tmp_path, _entry_files("n2", "Entry number 2, corrected.", on="2026-11-03"))

    _write(load_graph(tmp_path), ai, store)

    stored = store.path.read_text(encoding="utf-8")
    assert "First." not in stored and "Entry number 2," not in stored.replace("Entry number 2, corrected.", "")
    shown = aibox.kept(aibox.DIARY_MONTH, "2026-11", load_graph(tmp_path), store)
    if ai is None:
        assert shown is None
    else:
        assert shown.text == "Fresh." and len(ai.calls) == 1 and len(ai.calls[0]) == 2


def test_only_new_entries_keep_the_box_with_or_without_an_AI(tmp_path):
    store = _store(tmp_path)
    _write(_vault(tmp_path, *_november(5)), FakeAI("First."), store)
    graph = _vault(tmp_path, _entry_files("late", "A late memo.", on="2026-11-20"))

    _write(graph, None, store)

    shown = aibox.kept(aibox.DIARY_MONTH, "2026-11", graph, store)
    assert (shown.text, shown.newer) == ("First.", 1)
