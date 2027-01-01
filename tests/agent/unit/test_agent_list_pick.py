"""A person picks one of several items, and exactly that item ends up ticked.

A scripted model makes the calls that real models made. The bot, the host API
and the family's memory are the real ones.

- A pick after a tick of several items opens the others again in one step.
- After a question that ticked nothing, the pick ticks one item.
- A message that says more than the pick changes only what the model's call says.
- A call the model does not repair is told in a sentence for the person, without the tool's error text.
"""

from __future__ import annotations

import pytest

from .home import running_home
from .home_seed import list_page
from .test_agent_list_tool import (  # noqa: F401  (homeserver, memory and stacky are fixtures)
    GROCERIES,
    NOT_CHANGED,
    SEED,
    _asks,
    _open,
    _read_back,
    _ticked,
    homeserver,
    memory,
    stacky,
)

NATUR, ERDBEER = "Joghurt natur", "Joghurt Erdbeer"


@pytest.fixture
async def home(tmp_path, model_server):
    seed = {**SEED, GROCERIES: list_page("groceries", "Groceries", "Milch", NATUR, ERDBEER, "Brot", "Öl")}
    async with running_home(tmp_path, seed, model_url=model_server.url) as home:
        yield home


def _call(action: str, *items: str, **fields) -> tuple[str, dict]:
    return "change_list", {"action": action, "list": "groceries", "items": list(items), **fields}


async def _both_ticked(stacky, model_server) -> None:  # noqa: F811
    await _asks(stacky, model_server, _call("tick", NATUR, ERDBEER), text="Stacky, Joghurt ist erledigt.")


# ── After a tick of several ───────────────────────────────────────────────

@pytest.mark.parametrize("calls", [
    pytest.param([_call("untick", ERDBEER), _call("untick", NATUR), _call("tick", NATUR), _call("tick", ERDBEER)],
                 id="unticks and ticks in turn"),
    pytest.param([_call("tick", NATUR, all=True)], id="only ticks the picked one"),
    pytest.param([_call("untick", NATUR, ERDBEER), _call("tick", NATUR)], id="reopens both"),
    pytest.param([_call("remove", ERDBEER)], id="removes the other one"),
])
@pytest.mark.parametrize("text", ["Stacky, den natur.", "nur den Joghurt natur bitte", "I meant the natur one"])
async def test_the_picked_item_stays_ticked_and_the_other_one_is_open(
        stacky, memory, model_server, homeserver, calls, text):  # noqa: F811
    await _both_ticked(stacky, model_server)
    turn = await _asks(stacky, model_server, *calls, text=text)

    assert _ticked(memory) == [NATUR] and _open(memory) == ["Milch", ERDBEER, "Brot", "Öl"]
    assert [c["line"] for c in turn["changes"]] == [
        f"memory list untick groceries '{ERDBEER}'", f"memory list tick groceries '{NATUR}'"]
    receipt = homeserver.sent[-1]["body"].split("✓ ")[1:]
    assert len(receipt) == 2 and ERDBEER in receipt[0] and NATUR in receipt[1]


async def test_the_model_reads_which_item_is_ticked_and_which_is_open(
        stacky, memory, model_server):  # noqa: F811
    await _both_ticked(stacky, model_server)
    await _asks(stacky, model_server, _call("tick", NATUR), text="den natur")

    assert f"Ticked: {NATUR}. Open again: {ERDBEER}." in _read_back(model_server)


async def test_a_tick_of_the_bare_word_with_all_can_be_picked_from_too(
        stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _call("tick", "Joghurt", all=True), text="Joghurt ist erledigt")
    await _asks(stacky, model_server, _call("tick", ERDBEER), text="den Erdbeer")

    assert _ticked(memory) == [ERDBEER]


# ── After a question ──────────────────────────────────────────────────────

@pytest.mark.parametrize("calls", [
    pytest.param([_call("tick", NATUR)], id="the picked one"),
    pytest.param([_call("tick", NATUR, ERDBEER)], id="both"),
    pytest.param([_call("tick", "Joghurt", all=True), _call("tick", NATUR)], id="the bare word, then the picked one"),
])
@pytest.mark.parametrize("asked_by", ["the runtime", "the model"])
async def test_the_answer_to_the_question_ticks_only_the_picked_item(
        stacky, memory, model_server, homeserver, calls, asked_by):  # noqa: F811
    if asked_by == "the runtime":
        model_server.calls(_call("tick", "Joghurt"))
    else:
        model_server.answers("Welchen meinst du, natur oder Erdbeer?")
    await stacky.types("Joghurt ist erledigt")
    assert _ticked(memory) == [] and "natur oder" in homeserver.sent[-1]["body"]

    await _asks(stacky, model_server, *calls, text="Stacky, den natur.")

    assert _ticked(memory) == [NATUR]
    assert homeserver.sent[-1]["body"] == f"Erledigt.\n\n✓ {NATUR} ist abgehakt."


@pytest.mark.parametrize("call", [_call("tick", "Joghurt", all=True), _call("tick", NATUR, ERDBEER)])
async def test_both_after_the_question_ticks_both(stacky, memory, model_server, call):  # noqa: F811
    model_server.calls(_call("tick", "Joghurt"))
    await stacky.types("Joghurt ist erledigt")
    await _asks(stacky, model_server, call, text="beide")

    assert _ticked(memory) == [NATUR, ERDBEER]


# ── What is no pick ───────────────────────────────────────────────────────

@pytest.mark.parametrize("text, call, ticked", [
    pytest.param("beide", _call("tick", NATUR, ERDBEER), [NATUR, ERDBEER], id="both"),
    pytest.param("den natur auch", _call("tick", NATUR), [NATUR, ERDBEER], id="one more"),
    pytest.param("Erdbeer ist wieder offen", _call("untick", ERDBEER), [NATUR], id="the one to open"),
    pytest.param("Milch hab ich", _call("tick", "Milch"), ["Milch", NATUR, ERDBEER], id="another item"),
    pytest.param("Joghurt natur war aus", _call("untick", NATUR), [ERDBEER], id="sold out"),
    pytest.param("natur ist aus", _call("untick", NATUR), [ERDBEER], id="sold out, now"),
    pytest.param("the natur one was off", _call("untick", NATUR), [ERDBEER], id="gone bad"),
])
async def test_a_message_that_is_no_pick_changes_what_the_call_says(
        stacky, memory, model_server, text, call, ticked):  # noqa: F811
    await _both_ticked(stacky, model_server)
    await _asks(stacky, model_server, call, text=text)

    assert _ticked(memory) == ticked


async def test_an_untick_of_the_picked_item_alone_is_not_turned_around(
        stacky, memory, model_server):  # noqa: F811
    """The call is the opposite of the pick. Nothing changes until the model says what it meant."""
    await _both_ticked(stacky, model_server)
    await _asks(stacky, model_server, _call("untick", NATUR), text="den natur")
    assert _ticked(memory) == [NATUR, ERDBEER] and "The message picks" in _read_back(model_server)


async def test_after_that_refusal_the_corrected_call_makes_the_pick(
        stacky, memory, model_server, homeserver):  # noqa: F811
    await _both_ticked(stacky, model_server)
    await _asks(stacky, model_server, _call("untick", NATUR), _call("tick", NATUR), text="den natur")

    assert _ticked(memory) == [NATUR] and homeserver.sent[-1]["body"].startswith("Erledigt.")


async def test_a_pick_after_an_item_was_opened_again_ticks_it_and_opens_nothing(
        stacky, memory, model_server):  # noqa: F811
    """Someone changed the list since the tick, thus the message can be about a new purchase."""
    await _both_ticked(stacky, model_server)
    memory.edited_in_forgejo({GROCERIES: memory.text(GROCERIES).replace(f"[x] {NATUR}", f"[ ] {NATUR}")})
    assert _ticked(memory) == [ERDBEER]
    await _asks(stacky, model_server, _call("tick", NATUR), text="den natur")

    assert _ticked(memory) == [NATUR, ERDBEER]


@pytest.mark.parametrize("text, items", [
    ("Öl und Milch gekauft", ["Milch", "Öl"]),
    ("Milch gekauft, Öl hab ich", ["Milch", "Öl"]),
    ("Milch und Joghurt natur gekauft", ["Milch", NATUR]),
])
async def test_every_named_item_is_ticked_also_one_of_two_letters(
        stacky, memory, model_server, text, items):  # noqa: F811
    await _asks(stacky, model_server, _call("tick", *items), text=text)

    assert _ticked(memory) == items


async def test_items_the_person_named_one_by_one_stay_ticked(stacky, memory, model_server):  # noqa: F811
    await _asks(stacky, model_server, _call("tick", NATUR, ERDBEER),
                text="Joghurt natur und Joghurt Erdbeer gekauft")
    await _asks(stacky, model_server, _call("tick", NATUR), text="Joghurt natur gekauft")

    assert _ticked(memory) == [NATUR, ERDBEER]


async def test_a_later_message_is_no_pick_from_an_earlier_tick(stacky, memory, model_server):  # noqa: F811
    await _both_ticked(stacky, model_server)
    model_server.answers("Gern.")
    await stacky.types("Super, bis später")
    await _asks(stacky, model_server, _call("tick", NATUR), text="Joghurt natur gekauft")

    assert _ticked(memory) == [NATUR, ERDBEER]


# ── A call that did not run ───────────────────────────────────────────────

@pytest.mark.parametrize("text, sentence", [
    ("Stacky, ich habe heute alles gekauft",
     NOT_CHANGED),
    ("Stacky, today I bought everything that we needed for the week",
     "I could not change that. What exactly do you mean, and on which list?"),
])
@pytest.mark.parametrize("name, fields", [
    pytest.param("change_list", {"action": "tick", "list": "groceries"}, id="no items"),
    pytest.param("change_list", {"action": "tick", "items": ["Milch"]}, id="no list"),
    pytest.param("change_list", {"action": "remove", "list": "groceries", "items": ["Milch"]}, id="the wrong action"),
    pytest.param("stack", {"command": "memory list tick groceries Milch"}, id="the wrong tool"),
])
async def test_the_person_reads_a_sentence_and_never_the_tools_error(
        stacky, memory, model_server, homeserver, name, fields, text, sentence):  # noqa: F811
    turn = await _asks(stacky, model_server, (name, fields), text=text)

    assert homeserver.sent[-1]["body"] == sentence
    assert memory.new_commits() == []
    assert turn["changes"][0]["reason"].startswith("Error: ")


async def test_two_calls_that_did_not_run_are_told_once(stacky, model_server, homeserver):  # noqa: F811
    await _asks(stacky, model_server, ("change_list", {"action": "tick", "items": ["Milch"]}),
                _call("add", "Kino", list="calendar"))

    assert homeserver.sent[-1]["body"] == NOT_CHANGED
