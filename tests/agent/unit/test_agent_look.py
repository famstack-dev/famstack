"""The model looks at a card's picture: `memory look` in a turn.

The command's first line carries the picture as text. The engine takes it off.
It sends the picture in a message of its own after the tool results, because
the AI server drops a picture inside a tool result.

The tests run turns on an Agent with a scripted model and a command runner
with fixed answers. They read the model's next request and the conversation's
file. The last tests drive the Matrix bot, which knows whether its model sees.
"""

from __future__ import annotations

import base64
import io
import json

import pytest
from PIL import Image

from stacklets.agent.familiar.agent import Settings, build_agent
from stacklets.agent.familiar.kernel import Ports
from stacklets.agent.familiar.sessions import Conversation
from stacklets.memory.cli.look import PICTURE_LINE

from .matrix_bot import FAMILY
from .paths import STACKY
from .test_agent_contract import DM, Channel, Context, NoLists, Runner, ScriptedModel, _from_ann, _turns
from .test_agent_own_runtime import StackServer

CARD_LINE = "note-3f9a0c1b2d  note  2026-10-02  The kitchen  @a1b2c3d  links 0"
LOOK = "memory look note-3f9a0c1b2d"
LOOK_LINE = ("stack memory look <id> [<n>]", "Look at a picture of a card")


def _bytes(color: str, size: tuple[int, int] = (64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def _printed(picture: bytes, number: int = 1, card_line: str = CARD_LINE) -> str:
    """What the command prints for `picture`."""
    return (f"{PICTURE_LINE}image/png;base64,{base64.b64encode(picture).decode()}\n"
            f"{card_line}\nPicture {number} of 4.\n")


RED, GREEN = _printed(_bytes("red")), _printed(_bytes("green"), 2)


def _sees(sees: bool):
    async def answer() -> bool:
        return sees
    return answer


def _agent(tmp_path, model, runner, *, sees=True, channel=None, **settings):
    ports = Ports(model=model, commands=runner, lists=NoLists(), context=Context("Ann uses this server."),
                  channel=channel or Channel(), sees_pictures=_sees(sees))
    return build_agent(Settings(records=tmp_path, profile=STACKY, name="Stacky", tool="stack",
                                namespace="famstack", commands=(LOOK_LINE,), **settings), ports)


def _pictures(messages: list[dict]) -> list[dict]:
    return [m for m in messages if isinstance(m["content"], list)]


def _color(message: dict) -> tuple[int, int, int]:
    """The colour of the one picture in a message."""
    [url] = [b["image_url"]["url"] for b in message["content"] if b["type"] == "image_url"]
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB").getpixel((5, 5))


def _is(color: str, message: dict) -> bool:
    red, green, _blue = _color(message)
    return (red > 200) if color == "red" else (red < 50 and green > 80)


def _talk(tmp_path) -> Conversation:
    return Conversation.open(tmp_path / "conversations", DM, "famstack")


async def test_the_next_request_carries_the_picture_after_the_tool_result(tmp_path):
    """When the model looks at a card with a photo, then the tool result has the
    words alone. One message after it has the picture and a label.
    The prompt's start and the tool list are the ones of the request before."""
    model = ScriptedModel(f"$ {LOOK} 2", "A red wall.")
    agent = _agent(tmp_path, model, Runner(memory_look=(RED, 0)))

    result = await agent.answer(_from_ann("what is in the kitchen photo?"))

    before, after = model.requests
    assert after[:len(before)] == before
    assert model.tool_lists[0] == model.tool_lists[1]
    tool, picture = after[-2:]
    assert tool["role"] == "tool" and CARD_LINE in tool["content"] and "base64" not in tool["content"]
    assert picture["role"] == "user" and _is("red", picture)
    assert f"{LOOK} 2" in picture["content"][-1]["text"]
    assert result.text == "A red wall."


async def test_a_large_picture_is_shrunk(tmp_path):
    model = ScriptedModel(f"$ {LOOK}", "Red.")
    runner = Runner(memory_look=(_printed(_bytes("red", (3000, 2000))), 0))

    await _agent(tmp_path, model, runner).answer(_from_ann("look"))

    [picture] = _pictures(model.requests[1])
    url = picture["content"][0]["image_url"]["url"]
    assert max(Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).size) == 1280


async def test_the_picture_message_asks_for_the_answers_language(tmp_path):
    """Then the last words the model reads name the language, because it answers
    in the language of what it read last."""
    model = ScriptedModel(f"$ {LOOK}", "Rot.")
    agent = _agent(tmp_path, model, Runner(memory_look=(RED, 0)), language="de")

    await agent.answer(_from_ann("Was ist auf dem Foto?"))

    assert "German" in model.requests[1][-1]["content"][-1]["text"]


async def test_two_looks_in_one_call_follow_the_tool_result_in_order(tmp_path):
    """Given one call with a line for each picture, and a read between them. Then
    both pictures come after the tool result, in the order of the lines."""
    model = ScriptedModel(f"$ {LOOK} 1\nmemory find sink\n{LOOK} 2", "Red, then green.")
    runner = Runner(**{"memory_look_note-3f9a0c1b2d_1": (RED, 0), "memory_look": (GREEN, 0)})

    await _agent(tmp_path, model, runner).answer(_from_ann("compare them"))

    tool, first, second = model.requests[1][-3:]
    assert tool["role"] == "tool" and "base64" not in tool["content"]
    assert _is("red", first) and _is("green", second)


async def test_looks_in_several_calls_follow_the_last_tool_result(bot, model_server, looking):
    """Given two calls in one reply. Then their tool results stay together, as the
    chat format wants. The pictures follow in the order of the calls."""
    looking.reply = lambda argv: GREEN if argv[-1] == "2" else RED
    bot.sees_images()
    model_server.calls(("stack", {"args": [*LOOK.split(), "1"]}), ("stack", {"args": [*LOOK.split(), "2"]})) \
        .answers("Red and green.")

    await bot.types("compare the two photos")

    roles = [m["role"] for m in model_server.requests[1]["messages"][-4:]]
    first, second = model_server.requests[1]["messages"][-2:]
    assert roles == ["tool", "tool", "user", "user"]
    assert _is("red", first) and _is("green", second)


async def test_the_fourth_look_of_a_turn_does_not_run(tmp_path):
    """Given two looks and one that finds no picture. Then the fourth is refused,
    because each look counts. The next turn may look again."""
    model = ScriptedModel(f"$ {LOOK} 1\n{LOOK} 9", f"$ {LOOK} 2\n{LOOK} 3", "Enough.", f"$ {LOOK} 3", "Red.")
    runner = Runner(**{"memory_look_note-3f9a0c1b2d_9": ("This card has 4 pictures.", 1), "memory_look": (RED, 0)})
    agent = _agent(tmp_path, model, runner)

    await agent.answer(_from_ann("look at all of them"))
    assert runner.lines == [f"{LOOK} 1", f"{LOOK} 9", f"{LOOK} 2"]
    assert "I looked at 3 pictures already. Ask again." in model.requests[2][-2]["content"]

    await agent.answer(_from_ann("and the third?"))
    assert runner.lines[-1] == f"{LOOK} 3"
    assert _is("red", model.requests[4][-1])


async def test_the_picture_stays_before_the_words_that_end_a_turn_early(tmp_path):
    """Given a turn that ends at its cap of model calls. Then the runtime's closing
    words come after the last picture."""
    model = ScriptedModel(*[f"$ {LOOK}"] * 8)

    await _agent(tmp_path, model, Runner(memory_look=(RED, 0))).answer(_from_ann("look"))

    assert _talk(tmp_path).messages[-1]["role"] == "assistant"


# ── No picture ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sees, printed", [
    (False, RED),
    (True, _printed(b"a HEIC file")),
    (True, f"{PICTURE_LINE}image/png;base64\n{CARD_LINE}\n"),
])
async def test_a_picture_the_model_cannot_have_leaves_a_note(tmp_path, sees, printed):
    """Given a model without vision, or a file no library opens. Then a note stands
    in the picture's place, and the turn goes on."""
    model = ScriptedModel(f"$ {LOOK}", "I cannot see it.")

    result = await _agent(tmp_path, model, Runner(memory_look=(printed, 0)), sees=sees).answer(_from_ann("look"))

    tool = model.requests[1][-1]
    assert tool["role"] == "tool" and tool["content"].startswith("[") and CARD_LINE in tool["content"]
    assert "base64" not in json.dumps(model.requests[1])
    assert result.text == "I cannot see it."


@pytest.mark.parametrize("line, answer", [
    ("memory find kitchen", (RED, 0)),
    (LOOK, (f"{CARD_LINE}\n{RED}", 0)),
    (LOOK, (RED, 1)),
])
async def test_only_the_first_line_of_a_look_that_worked_is_a_picture(tmp_path, line, answer):
    model = ScriptedModel(f"$ {line}", "Nothing to see.")

    await _agent(tmp_path, model, Runner(memory=answer)).answer(_from_ann("look"))

    assert _pictures(model.requests[1]) == []


async def test_a_look_that_failed_is_an_answer_for_the_model(tmp_path):
    """Then the model's text is the answer, because a look changes nothing."""
    model = ScriptedModel(f"$ {LOOK} 90", "It has only 82.")
    runner = Runner(memory_look=("This card has 82 pictures.", 1))

    result = await _agent(tmp_path, model, runner).answer(_from_ann("page 90?"))

    assert "This card has 82 pictures." in model.requests[1][-1]["content"]
    assert result.text == "It has only 82."


async def test_a_typed_look_answers_with_the_words_alone(tmp_path):
    channel = Channel()
    agent = _agent(tmp_path, ScriptedModel(), Runner(memory_look=(RED, 0)), channel=channel)

    result = await agent.answer(_from_ann(f"!{LOOK}"))

    assert CARD_LINE in result.text and "base64" not in result.text
    assert _pictures(_talk(tmp_path).messages) == []


# ── The conversation afterwards ───────────────────────────────────────────

async def test_the_picture_is_only_in_the_conversation(tmp_path):
    model = ScriptedModel(f"$ {LOOK}", "Red.")

    result = await _agent(tmp_path, model, Runner(memory_look=(RED, 0))).answer(_from_ann("look"))

    assert "base64" not in json.dumps(_turns(tmp_path)) and "base64" not in result.text


async def test_the_conversation_loads_again_with_the_same_messages(tmp_path):
    """Given a restart. Then the next request starts with the bytes of the last one.
    The last person's message is still known, thus a repeat of it is not added twice."""
    model = ScriptedModel(f"$ {LOOK}", "Red.")
    await _agent(tmp_path, model, Runner(memory_look=(RED, 0))).answer(_from_ann("look", event_id="$asked"))

    talk = _talk(tmp_path)

    assert json.dumps(talk.messages[:-1]) == json.dumps(model.requests[1][1:])
    assert talk.last_event == "$asked"


async def test_the_digest_keeps_the_look_as_a_cards_read(tmp_path):
    """Given the conversation is loaded again and compacted. Then the look's turn names
    the card. No line says that a person sent the picture."""
    model = ScriptedModel(f"$ {LOOK}", "A red wall.", "Two.", "Three.")
    agent = _agent(tmp_path, model, Runner(memory_look=(RED, 0)))
    for text in ("what is in the photo?", "second", "third"):
        await agent.answer(_from_ann(text))

    talk = _talk(tmp_path)
    assert talk.compact(budget_tokens=10, tool="stack", keep_turns=3) is False
    assert talk.compact(budget_tokens=10, tool="stack", keep_turns=2) is True

    digest = talk.messages[0]["content"].splitlines()[1:]
    assert digest == ["- Ann asked: what is in the photo?", "  I answered: A red wall.",
                      "  Cards: note-3f9a0c1b2d@a1b2c3d"]


async def test_a_look_repeated_as_text_does_not_run_again(tmp_path):
    """Given the model writes the line it just ran as its answer. Then it is an echo,
    although the picture's message came between."""
    model = ScriptedModel(f"$ {LOOK}", f"stack {LOOK}")
    runner = Runner(memory_look=(RED, 0))

    await _agent(tmp_path, model, runner).answer(_from_ann("look"))

    assert runner.lines == [LOOK]


# ── The Matrix bot ────────────────────────────────────────────────────────

@pytest.fixture
def looking(bot):
    """The host API that the bot runs its commands through."""
    server = StackServer(reply=RED)
    bot.bot.api.host, bot.bot.api.port = "127.0.0.1", server.port
    yield server
    server.close()


@pytest.mark.parametrize("sees", [True, False])
async def test_the_bot_knows_whether_its_model_sees(bot, model_server, looking, homeserver, sees):
    bot.sees_images(sees)
    model_server.calls(("stack", {"args": LOOK.split()})).answers("Red.")

    await bot.types(f"Stacky, look at {LOOK}", room=FAMILY)

    last = model_server.requests[1]["messages"][-1]
    assert last["role"] == ("user" if sees else "tool")
    assert not any("base64" in json.dumps(sent) for sent in homeserver.sent)


async def test_named_fields_reach_the_command_as_its_words(bot, model_server, looking):
    """Given the model writes the number as a field. Then it is the picture's number
    and not an option, because the usage line names it."""
    bot.sees_images()
    model_server.calls(("stack memory look", {"id": "note-3f9a0c1b2d", "n": 3})).answers("Red.")

    await bot.types("page 3?")

    assert looking.lines == [[*LOOK.split(), "3"]]
