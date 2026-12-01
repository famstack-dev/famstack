"""The curator writes the AI boxes in quiet periods, never while someone asks the AI.

Driven as memory's test instance runs the curator: its own loop in a process
of its own (`RunningMemory.curators_loop`), with the model at its boundary
(`tests.model.Model`) answering the compile's calls and the boxes' calls.
A box's call is told from the wiki's by its instructions, which open with
"Write the opening paragraph of a family's diary page for <month>".

What to assert: which months the AI was asked for and when, in what order
against the wiki's own compile, what is kept, and the resting states.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import threading
import time
from datetime import date

import pytest

from stacklets.memory import aibox
from stacklets.memory.aibox.turns import Kept, fingerprint
from stacklets.memory.bot.curator import Vault
from stacklets.memory.bot.curator_boxes import Boxes
from stacklets.memory.bot.diary.card import Card, files
from stacklets.memory.bot.diary.entries import Entry
from stacklets.memory.bot.diary.sources import sources_of_parts
from stacklets.memory.graph import load_graph
from tests.model import Model

from .diary_cards import with_parts
from .curators_loop import ASKED_MARK
from .instance import clone_of, git, running_memory
from .simpsons_cards import ONTOLOGY, VAULT

_BOX = re.compile(r"opening paragraph of a family's diary page for (\d{4}-\d{2})")


def _entry_files(entry_id: str, body: str, on: str) -> dict[str, str]:
    entry = with_parts(Entry(on=date.fromisoformat(on), confidence="sent", basis="", kind="text",
                             sender="homer", body=body, at=1_700_000_000_000 + len(entry_id),
                             event_ids=[f"${entry_id}"]))
    card = Card(entry_id=entry_id, on=entry.on, kind="text", sources=sources_of_parts(entry.parts, media={}),
                title=body[:20], card_id=f"diary-{entry_id}", confidence="sent")
    return files(card, bucket="family")


def _month(month: str, n: int, tag: str = "") -> dict[str, str]:
    """`n` diary cards of the family in `month` (`2026-11`)."""
    found: dict[str, str] = {}
    for i in range(n):
        found.update(_entry_files(f"{tag}{month.replace('-', '')}x{i}", f"Entry {i} of {month} about the grill.",
                                  f"{month}-{i + 1:02d}"))
    return found


def _pushed_by_homer(memory, files_: dict[str, str]) -> None:
    homer = memory.forgejo.repo.parent / f"homer-{len(list(memory.forgejo.repo.parent.glob('homer-*')))}"
    clone_of(memory.forgejo, homer)
    for path, text in files_.items():
        (homer / path).parent.mkdir(parents=True, exist_ok=True)
        (homer / path).write_text(text, encoding="utf-8")
    git(homer, "add", ".")
    subprocess.run(["git", "-C", str(homer), "-c", "user.name=homer", "-c", "user.email=homer@simpson",
                    "commit", "-qm", "File a diary entry"], check=True, capture_output=True)
    git(homer, "push", "-q", "origin", "HEAD:main")


class Calls:
    """The model's answers, each told apart as a box's (its month) or the wiki's, in order.

    `overlap` is the most calls that were being answered at once: the model
    takes a moment per call, so two callers at the same time show.
    """

    def __init__(self, model: Model):
        self.order: list[tuple[str, str]] = []
        self.requests: list[tuple[str, list[dict]]] = []
        self.overlap = 0
        self.on_box = lambda month: None
        self.failing = False
        self._open = 0
        self._lock = threading.Lock()
        model.answering(self._answer)

    def _answer(self, messages: list[dict]) -> str:
        found = _BOX.search(messages[0]["content"]) if messages and messages[0]["role"] == "system" else None
        with self._lock:
            self._open += 1
            self.overlap = max(self.overlap, self._open)
            self.order.append(("box", found.group(1)) if found else ("wiki", ""))
            if found:
                self.requests.append((found.group(1), messages))
        try:
            if found:
                self.on_box(found.group(1))
                if self.failing:
                    raise RuntimeError("the model fails")
            time.sleep(0.05)
            return "The month had a lot to tell about the grill." if found else "A plain page."
        finally:
            with self._lock:
                self._open -= 1

    @property
    def boxes(self) -> list[str]:
        return [month for kind, month in self.order if kind == "box"]


def _kept(memory) -> dict:
    stored = memory.root / "memory" / "aibox" / "boxes.json"
    return json.loads(stored.read_text(encoding="utf-8"))["boxes"] if stored.exists() else {}


def test_a_new_entry_has_its_month_written_once_in_the_quiet_window(tmp_path, httpserver):
    """Given three entries in November, when the quiet window has passed, then November's text is
    written with one call, and the quiet window of the next turns asks nothing more."""
    model = Model(httpserver)
    calls = Calls(model)
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-11", 3)},
                        model=model.url) as memory:
        memory.curators_loop("turns", timeout=120)
        asked = len(calls.boxes)
        memory.curators_loop("turns", timeout=120)
        kept = _kept(memory)

    assert calls.boxes == ["2026-11"] and asked == 1
    assert kept["diary-month/2026-11"]["text"].startswith("The month had a lot to tell")


def test_the_night_writes_every_due_box_one_at_a_time(tmp_path, httpserver):
    """Given two months with entries, when the night runs, then each month's text is written,
    and the AI is never asked by two callers at once."""
    model = Model(httpserver)
    calls = Calls(model)
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-10", 3),
                                   **_month("2026-11", 3)}, model=model.url) as memory:
        memory.curators_loop("night", timeout=120)
        kept = _kept(memory)

    assert sorted(calls.boxes) == ["2026-10", "2026-11"]
    assert sorted(kept) == ["diary-month/2026-10", "diary-month/2026-11"]
    assert calls.overlap == 1


def test_the_boxes_come_after_the_wikis_own_compile(tmp_path, httpserver):
    """Given a new filing in November and October's box still to write, when the curator compiles
    the wiki with the model and then writes the boxes, then October's call comes after the
    compile's last call, and the AI is never asked by two callers at once. (A month the compile
    wrote a paragraph for is taken over without a call.)"""
    model = Model(httpserver)
    calls = Calls(model)
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-10", 3),
                                   **_month("2026-11", 3)}, model=model.url) as memory:
        memory.curators_loop("boot", timeout=60)
        _pushed_by_homer(memory, _entry_files("fresh", "A fresh entry about the grill.", "2026-11-20"))
        memory.curators_loop("turns", timeout=120)

    kinds = [kind for kind, _ in calls.order]
    assert calls.boxes == ["2026-10"] and "wiki" in kinds
    assert kinds.index("box") > len(kinds) - 1 - kinds[::-1].index("wiki")
    assert calls.overlap == 1


def test_a_filing_during_the_writing_stops_it_and_the_rest_waits_for_the_next_quiet_period(tmp_path, httpserver):
    """Given two months to write, when a filing for the second arrives while the first is written,
    then the writer stops after the first, and the second is written after the next quiet
    period with the new entry in it, not once before and once again after."""
    model = Model(httpserver)
    calls = Calls(model)
    late = _entry_files("late", "A late entry about the grill.", "2026-10-25")
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-09", 3),
                                   **_month("2026-10", 3)}, model=model.url) as memory:
        def filing_arrives(month: str) -> None:
            if month != "2026-09":
                return
            _pushed_by_homer(memory, late)
            # The answer waits until the curator has pulled the filing, as it does in its next turn.
            end = time.monotonic() + 20
            while time.monotonic() < end and git(memory.vault, "rev-parse", "HEAD") != memory.forgejo.head():
                time.sleep(0.05)

        calls.on_box = filing_arrives
        memory.curators_loop("turns", timeout=120)
        kept = _kept(memory)

    assert calls.boxes == ["2026-09"]
    assert len(kept["diary-month/2026-10"]["entries"]) == 4


def test_without_a_nightly_sweep_only_the_quiet_window_writes(tmp_path, httpserver):
    """Given no nightly sweep (`WIKI_NIGHTLY` empty, as the instance runs it), when the loop turns,
    then the quiet window wrote the box."""
    model = Model(httpserver)
    calls = Calls(model)
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-11", 3)},
                        model=model.url) as memory:
        memory.curators_loop("turns", timeout=120)

    assert calls.boxes == ["2026-11"]


def test_with_no_new_entry_neither_the_quiet_window_nor_the_night_asks_the_AI_for_boxes(tmp_path, httpserver):
    """Given every box written, when the loop turns and the night runs, then no call is for a box."""
    model = Model(httpserver)
    calls = Calls(model)
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-11", 3)},
                        model=model.url) as memory:
        memory.curators_loop("turns", timeout=120)
        written = len(calls.boxes)
        memory.curators_loop("night", timeout=120)

    assert written == 1 and len(calls.boxes) == 1


def test_a_compile_asked_for_at_once_during_the_writing_starts_when_the_writing_ends(tmp_path, httpserver):
    """Given a quiet window of an hour and a filing that stops the writing, when `stack memory sync`
    asks for a compile while a box is written, then the compile starts after that box, not an hour later."""
    model = Model(httpserver)
    calls = Calls(model)
    late = _entry_files("late", "A late entry about the grill.", "2026-10-25")
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-09", 3),
                                   **_month("2026-10", 3)}, model=model.url) as memory:
        asked = memory.root / "memory" / "curator" / ASKED_MARK

        def filing_arrives(month: str) -> None:
            if month != "2026-09":
                return
            _pushed_by_homer(memory, late)
            end = time.monotonic() + 20
            while time.monotonic() < end and git(memory.vault, "rev-parse", "HEAD") != memory.forgejo.head():
                time.sleep(0.05)
            # The writing goes on until a turn has asked for the compile, however slow the machine.
            end = time.monotonic() + 60
            while time.monotonic() < end and not asked.exists():
                time.sleep(0.05)

        calls.on_box = filing_arrives
        memory.curators_loop("forced", timeout=120, quiet_secs="3600")

    kinds = [kind for kind, _ in calls.order]
    assert kinds[0] == "box" and "wiki" in kinds[1:]


def test_the_curator_says_it_writes_the_boxes_in_the_night(tmp_path, httpserver):
    """Given the night, when a box is being written, then the progress file says "writing the AI boxes",
    as a waiting `stack memory wiki update --all` shows it."""
    model = Model(httpserver)
    calls = Calls(model)
    seen: list[str] = []
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-11", 3)},
                        model=model.url) as memory:
        progress = memory.root / "memory" / "curator" / "progress"
        calls.on_box = lambda month: seen.append(progress.read_text(encoding="utf-8"))
        memory.curators_loop("night", timeout=120)

    assert seen and "writing the AI boxes" in seen[0]


def test_a_failing_model_keeps_the_old_text_and_stops_nothing(tmp_path, httpserver):
    """Given a written box, when a new entry arrives and the model fails, then the curator goes on
    and the old text is kept."""
    model = Model(httpserver)
    calls = Calls(model)
    with running_memory(tmp_path, {**VAULT, "ontology.toml": ONTOLOGY, **_month("2026-11", 3)},
                        model=model.url) as memory:
        memory.curators_loop("turns", timeout=120)
        before = _kept(memory)["diary-month/2026-11"]["text"]
        calls.failing = True
        _pushed_by_homer(memory, _entry_files("fresh", "A fresh entry about the grill.", "2026-11-20"))
        memory.curators_loop("turns", timeout=120)
        after = _kept(memory)["diary-month/2026-11"]["text"]

    assert calls.boxes.count("2026-11") > 1 and after == before


@pytest.mark.parametrize("period", ["quiet window", "night"])
def test_without_an_AI_the_quiet_window_and_the_night_forget_a_deleted_entrys_words(tmp_path, monkeypatch,
                                                                                    period):
    """Given a kept box and an instance without an AI, when an entry is deleted, then the quiet window
    and the night each leave no box in the store, and no model is asked (there is none)."""
    monkeypatch.setenv("AIBOX_STATE_DIR", str(tmp_path / "aibox"))
    monkeypatch.setenv("DIARY_STATE_DIR", str(tmp_path / "diary"))
    vault = tmp_path / "vault"
    for path, text in _month("2026-11", 4).items():
        (vault / path).parent.mkdir(parents=True, exist_ok=True)
        (vault / path).write_text(text, encoding="utf-8")
    store = aibox.BoxStore.open()
    entries = aibox.DIARY_MONTH.group(load_graph(vault))["2026-11"]
    store.put("diary-month", "2026-11", Kept("Words of the month.", "2026-11-29",
                                             [fingerprint(e) for e in entries], "digest",
                                             [{"role": "system", "content": "x"}]))
    store.save()
    for path in vault.rglob("*202611x0*"):
        path.unlink()
    boxes = Boxes(Vault(vault), "family", with_model=False)

    async def run() -> None:
        if period == "night":
            await boxes.at_night("head")
        else:
            await boxes.when_quiet("head")
            await boxes._task

    asyncio.run(run())

    assert aibox.BoxStore.open().get("diary-month", "2026-11") is None
    assert "Words of the month." not in store.path.read_text(encoding="utf-8")
