"""Stacky still knows the chats it had while the familiar extension answered.

The extension kept Stacky's records in `<data>/familiar/stacky/`. The agent
stacklet reads them in `<data>/agent/stacky/`. Each test runs the agent's
start hook on a throwaway instance with a fabricated old folder, and reads
both folders afterwards.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from stack.hooks import StackContext
from stack.stack import Stack
from stack.stacklet_code import load

from stacklets.agent.familiar.sessions.conversation import Conversation

from .paths import FAMILIAR, FAMSTACK

KITCHEN = "!kitchen:simpson"
KITCHEN_FILE = "conversations/kitchen_simpson.jsonl"
# A conversation as the extension wrote it, and one from before it kept
# sessions: one plain message on each line.
SESSION = [
    {"type": "session", "version": 3, "id": "s1", "famstack": {"conversation": KITCHEN}},
    {"type": "message", "id": "m1", "parentId": None,
     "message": {"role": "user", "content": "Marge: Bart is allergic to shrimp"}},
]
PLAIN = [{"role": "user", "content": "Homer: The car is a Plymouth"}]


def _lines(entries: list[dict]) -> str:
    return "".join(json.dumps(entry) + "\n" for entry in entries)


EARLIER = {
    KITCHEN_FILE: _lines(SESSION),
    "conversations/garage_simpson.jsonl": _lines(PLAIN),
    "conversations-aside/kitchen_simpson.20261102-221500.jsonl": _lines(SESSION),
    "turns.jsonl": '{"room": "!kitchen:simpson"}\n',
}


def _write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


def _files(folder: Path) -> dict[str, str]:
    """Every file below `folder` with its text, {} when there is no folder."""
    return {str(p.relative_to(folder)): p.read_text() for p in folder.rglob("*") if p.is_file()}


class Instance:
    """A throwaway instance: the extension's folder, the agent's, and its start."""

    def __init__(self, root: Path):
        self.root, self.data = root, root / "data"
        self.old = self.data / "familiar" / "stacky"
        self.new = self.data / "agent" / "stacky"
        (root / ".stack").mkdir()
        (root / "stack.toml").write_text(f'[core]\ndata_dir = "{self.data}"\n')

    def start(self) -> list[str]:
        """Run the agent's start hook and return the lines it told the admin.

        The AI server does not answer, which is only a warning."""
        said: list[str] = []
        env = {"AGENT_DATA_DIR": str(self.data / "agent"),
               "AGENT_OPENAI_URL": "http://127.0.0.1:9/v1"}
        stack = Stack(FAMSTACK, self.data, instance_dir=self.root)
        load(FAMILIAR, FAMILIAR / "hooks" / "on_start.py").run(
            StackContext(stack, "agent", env, step_fn=said.append))
        return said


@pytest.fixture
def instance(tmp_path) -> Instance:
    return Instance(tmp_path)


@pytest.mark.parametrize("new_folder_exists", [False, True])
def test_the_first_start_copies_the_earlier_records_and_says_how_many(instance, new_folder_exists):
    _write(instance.old, EARLIER)
    if new_folder_exists:
        instance.new.mkdir(parents=True)

    said = instance.start()

    assert _files(instance.new) == EARLIER
    assert _files(instance.old) == EARLIER
    assert any(str(len(EARLIER)) in line and str(instance.old) in line for line in said)


def test_a_start_after_the_copy_says_nothing_about_it(instance):
    """Given copied chats and a new record since, the next start keeps both
    and tells the admin nothing."""
    _write(instance.old, EARLIER)
    instance.start()
    _write(instance.new, {"later.jsonl": "{}\n"})

    said = instance.start()

    assert not any(str(instance.old) in line for line in said)
    assert _files(instance.new) == {**EARLIER, "later.jsonl": "{}\n"}


@pytest.mark.parametrize("room, known", [
    (KITCHEN, "Marge: Bart is allergic to shrimp"),
    ("!garage:simpson", "Homer: The car is a Plymouth"),
])
def test_the_agent_reads_the_copied_chats(instance, room, known):
    _write(instance.old, EARLIER)

    instance.start()

    talk = Conversation.open(instance.new / "conversations", room, "famstack")
    assert [m["content"] for m in talk.messages] == [known]


def test_records_in_the_new_folder_stay_as_they_are(instance):
    kept = {KITCHEN_FILE: _lines([*SESSION, {"type": "custom", "id": "m2"}])}
    _write(instance.old, EARLIER)
    _write(instance.new, kept)

    said = instance.start()

    assert _files(instance.new) == kept
    assert _files(instance.old) == EARLIER
    assert any(str(instance.old) in line and str(instance.new) in line for line in said)


@pytest.mark.parametrize("old_folder_exists", [False, True])
def test_without_earlier_records_nothing_happens(instance, old_folder_exists):
    if old_folder_exists:
        instance.old.mkdir(parents=True)

    said = instance.start()

    assert not instance.new.exists()
    assert not any("familiar" in line for line in said)


def test_records_of_another_agent_are_not_taken(instance):
    _write(instance.data / "familiar" / "jeeves", EARLIER)

    instance.start()

    assert not instance.new.exists()


def test_a_copy_that_stops_ends_the_start_and_the_next_start_copies_everything(instance):
    _write(instance.old, EARLIER)
    unreadable = instance.old / "turns.jsonl"
    unreadable.chmod(0)

    with pytest.raises(RuntimeError, match="turns.jsonl"):
        instance.start()
    assert not instance.new.exists()

    unreadable.chmod(0o600)
    instance.start()
    assert _files(instance.new) == EARLIER


def test_what_a_killed_copy_left_does_not_reach_the_records(instance):
    _write(instance.old, EARLIER)
    _write(instance.data / "agent" / "stacky.partial", {KITCHEN_FILE: "{", "gone.jsonl": "{"})

    instance.start()

    assert _files(instance.new) == EARLIER
    assert not (instance.data / "agent" / "stacky.partial").exists()
