"""The archivist finds its own earlier events in an encrypted room.

The homeserver sees every event of an encrypted room as `m.room.encrypted`,
whatever it holds, and the client decrypts a page it reads. After the bot
runner starts the archivist again, two things come from that history alone:
whether the archivist greeted the room, and the topic binding it posted. The
tests start a second bot on the same homeserver (`ChatRoom.restarts`) and
read what the room shows: one welcome, one binding.
"""

from __future__ import annotations

import pytest

from tests.archivist_chat import BOT_ID, MARGE, ChatRoom, ModelAnswers
from tests.memory.unit.instance import running_memory


PEOPLE = {"family/people/marge.md": "---\ntype: person\ncard_id: person-marge\ntitle: Marge Simpson\n---\n"}


@pytest.fixture
def memory(tmp_path, monkeypatch):
    with running_memory(tmp_path / "data", PEOPLE, seeded_by="memory-bot", seeded_as="seed") as memory:
        monkeypatch.setenv("MEMORY_VAULT_DIR", str(memory.vault))
        monkeypatch.setenv("LANGUAGE", "en")
        yield memory


def bot_events(chat: ChatRoom, kind: str) -> list:
    return [e for e in chat.homeserver.events.values() if e.sender == BOT_ID and e.type == kind]


@pytest.mark.parametrize("encrypted", [True, False])
async def test_a_restart_does_not_greet_the_room_again(tmp_path, memory, httpserver, encrypted):
    """Given a room the archivist greeted, when it starts again and Marge writes,
    then the room holds one welcome, encrypted or not."""
    chat = ChatRoom(tmp_path, memory, httpserver, ModelAnswers({}), encrypted=encrypted, greeted=False)
    try:
        await chat.says(MARGE, "hello")
        assert len(bot_events(chat, "m.room.message")) == 1
        chat.restarts()
        await chat.says(MARGE, "hello again")
        assert len(bot_events(chat, "m.room.message")) == 1
    finally:
        await chat.close()


@pytest.mark.parametrize("encrypted", [True, False])
async def test_a_restart_reads_the_topic_binding_it_posted(tmp_path, memory, httpserver, encrypted):
    """Given a topic room with a binding, when the archivist starts again, then it
    reads that binding and posts no second one."""
    chat = ChatRoom(tmp_path, memory, httpserver, ModelAnswers({}), encrypted=encrypted)
    chat.room.name = "Topic: Quilt for Lisa"
    try:
        first = await chat.bot._rooms.topic_binding(chat.room, MARGE)
        chat.restarts()
        again = await chat.bot._rooms.topic_binding(chat.room, MARGE)
        assert first is not None and again == first
        assert len(bot_events(chat, "dev.famstack.capture")) == 1
    finally:
        await chat.close()


async def test_a_binding_far_back_is_still_read(tmp_path, memory, httpserver):
    """Given an encrypted topic room where the archivist sent 40 events after its
    binding, when it starts again, then it reads that binding and posts no second one."""
    chat = ChatRoom(tmp_path, memory, httpserver, ModelAnswers({}), encrypted=True)
    chat.room.name = "Topic: Quilt for Lisa"
    try:
        first = await chat.bot._rooms.topic_binding(chat.room, MARGE)
        for n in range(40):
            chat.homeserver.add(f"$other-{n}", BOT_ID, {"msgtype": "m.notice", "body": f"answer {n}"})
        chat.restarts()
        again = await chat.bot._rooms.topic_binding(chat.room, MARGE)
        assert first is not None and again == first
        assert len(bot_events(chat, "dev.famstack.capture")) == 1
    finally:
        await chat.close()
