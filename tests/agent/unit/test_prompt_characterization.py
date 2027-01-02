"""Characterization of every byte that reaches the model.

oMLX keeps the start of a prompt in its cache only while its bytes stay
identical. A changed byte costs the family a full prefill (~30 s). These
parts must keep their bytes: the system prompt, the tool schemas, the
message format and the message order.

These tests pin the exact `messages` and `tools` sent to the model. They
compare them with a committed snapshot, across four scripted turns:

- a text turn with a list read;
- a photo turn;
- a voice message in a voice room;
- a reminder turn.
"""

from __future__ import annotations

import json
from pathlib import Path

from .paths import STACKY  # noqa: F401
from stack.ai.language import written_in
from .test_agent_contract import (
    COMMANDS,
    DOCS,
    DM,
    KITCHEN,
    Channel,
    Context,
    NoLists,
    Runner,
    ScriptedModel,
    Speaker,
)

from stacklets.agent.familiar import Message, Ports, Settings, build_agent

SNAPSHOT = Path(__file__).parent / "fixtures" / "prompt_characterization.json"
# Fixed timestamp: Thursday, 2026-10-29 23:30:00+01:00 (Europe/Berlin).
AT = 1_793_313_000.0
# Minimal 1x1 PNG data URL, as MatrixChannel.resolve produces.
PHOTO_DATA_URL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class _PhotoChannel(Channel):
    """Channel that resolves a `photo` marker into a fixed data URL."""

    async def resolve(self, message: Message, *, new_thread: bool) -> Message:
        resolved = await super().resolve(message, new_thread=new_thread)
        if resolved.photo:
            from dataclasses import replace

            return replace(resolved, photos=(PHOTO_DATA_URL,))
        return resolved


class _BriefContext(Context):
    """Context source with deterministic shared facts and sender brief."""

    async def message_context(self, message: Message):
        return [f"You are speaking with {message.sender.split(':')[0].lstrip('@')}."]


async def _record_requests(tmp_path: Path) -> dict:
    model = ScriptedModel(
        # Turn 1: text turn with a tool call, then answer.
        "$ memory list show groceries",
        "Auf der Einkaufsliste stehen Milch und Eier.",
        # Turn 2: photo turn.
        "Das ist ein kleines rotes Quadrat.",
        # Turn 3: voice message in a voice room.
        "Milch steht schon drauf.",
        # Turn 4: reminder turn with typed tool call, then confirmation.
        ("remind", {"action": "add", "text": "Kuchen aus dem Ofen", "in_minutes": 4}),
        "Ich erinnere dich in 4 Minuten an den Kuchen.",
    )
    runner = Runner(
        memory_list_show=("Groceries: 2 open\n- [ ] Milch\n- [ ] Eier", 0),
        core_schedule_add=("Added remind-marge-123456: Kuchen aus dem Ofen, next Thu 2026-10-29 23:34", 0),
    )
    speaker = Speaker()
    channel = _PhotoChannel()
    context = _BriefContext(
        "- person-marge: Marge Simpson",
        "- list groceries: Groceries",
    )
    ports = Ports(
        model=model,
        commands=runner,
        lists=NoLists(),
        context=context,
        channel=channel,
        speaker=speaker,
        detect_language=written_in,
    )
    settings = Settings(
        records=tmp_path,
        profile=STACKY,
        name="Stacky",
        tool="stack",
        namespace="famstack",
        language="de",
        timezone="Europe/Berlin",
        plugins=("personality", "aloud"),
        commands=COMMANDS,
        command_docs=DOCS,
    )
    agent = build_agent(settings, ports)

    # Turn 1: text message in a direct chat (text room).
    await agent.answer(Message(
        room=DM, sender="@marge:simpson", text="Was steht auf der Einkaufsliste?",
        audience=("marge",), event_id="$e1", at=AT,
    ))
    # Turn 2: photo message in the same direct chat.
    await agent.answer(Message(
        room=DM, sender="@marge:simpson", text="Was ist auf diesem Foto?",
        audience=("marge",), photo="mxc://simpson/photo1", event_id="$e2", at=AT + 60,
    ))
    # Turn 3: voice message in a voice room.
    await agent.answer(Message(
        room=KITCHEN, sender="@marge:simpson", text="Brauchen wir noch Milch?",
        audience=("homer", "marge"), spoken=True, voice_room=True,
        room_name="Kitchen", event_id="$e3", at=AT + 120,
    ))
    # Turn 4: reminder request in the direct chat.
    await agent.answer(Message(
        room=DM, sender="@marge:simpson", text="Erinnere mich in 4 Minuten an den Kuchen im Ofen.",
        audience=("marge",), event_id="$e4", at=AT + 180,
    ))
    return {"requests": model.requests, "tool_lists": model.tool_lists}


async def test_requests_sent_to_the_model_stay_byte_identical(tmp_path):
    recorded = await _record_requests(tmp_path)
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert recorded["tool_lists"] == expected["tool_lists"]
    assert recorded["requests"] == expected["requests"]
