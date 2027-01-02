"""Stacky changes list items with the `change_list` tool, whose `items` are whole names.

The bot is loaded as the bot runner loads it. A scripted model makes the calls.
A tick, an untick and a remove go to the lists API of memory's test instance. Each other
command goes through the host API's own checks and runs on that memory. A test reads the family's lists as Forgejo holds them.

- A name of several words is one item, on a list and on the calendar.
- A name that fits several items changes nothing and asks. `all` takes them all.
- A model's item change through the `stack` tool runs nothing, in every form.
  A person's `!memory list ...` runs.
- A call that cannot run as written changes nothing and names the field.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from stack.memory import MemoryAPI
from tests.memory.unit.instance import AGENT_TOKEN

from .home import running_home
from .home_seed import list_page, person_page
from .matrix_bot import DIRECT, FAMILY

GROCERIES = "family/lists/groceries.md"
FROZEN = "family/lists/tiefkuhl.md"
DATES = "family/lists/dates.md"
MARGES = "marge/lists/gifts.md"
HOMERS_DATES = "homer/lists/dates-homer.md"
# What the family reads when a call did not run and the model did not repair it.
NOT_CHANGED = "Das konnte ich nicht ändern. Was genau meinst du, und auf welcher Liste?"
SOON = (date.today() + timedelta(days=10)).isoformat()


SEED = {**{f"family/people/{slug}.md": person_page(slug) for slug in ("homer", "marge", "bart")},
        GROCERIES: list_page("groceries", "Groceries", "Pizza Käse", "Pizza Teig", "Milch", "Lisa's Tofu"),
        FROZEN: list_page("tiefkuhl", "Tiefkühl", "Eis"),
        DATES: list_page("dates", "Dates", f"Zahnarzt 📅 {SOON}", kind="calendar"),
        MARGES: list_page("gifts", "Gifts", "Bowling ball")}


@pytest.fixture
async def home(tmp_path, model_server):
    async with running_home(tmp_path, SEED, model_url=model_server.url) as home:
        yield home


@pytest.fixture
def stacky(home):
    """The bot, whose commands the host API checks and the family's memory runs."""
    return home.bot


@pytest.fixture
def memory(home):
    return home.memory


@pytest.fixture
def homeserver(home):
    return home.homeserver


def _items(memory, path: str, box: str) -> list[str]:
    """The texts of the items on the list at `path` with `box` ("x" or " ")."""
    start = f"- [{box}] "
    return [line.removeprefix(start).split(" ✅")[0] for line in memory.text(path).splitlines()
            if line.startswith(start)]


def _ticked(memory, path: str = GROCERIES) -> list[str]:
    return _items(memory, path, "x")


def _open(memory, path: str = GROCERIES) -> list[str]:
    return _items(memory, path, " ")


def _read_back(model_server) -> str:
    """What the model read from its last call."""
    return [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "tool"][-1]


async def _asks(stacky, model_server, *calls, text="Kümmer dich um die Listen", room=DIRECT) -> dict:
    """The turn's record after the model made `calls`, one reply each.

    The default message names no change and no item, because a call that
    contradicts its message does not run (`test_agent_list_asked.py`)."""
    for name, fields in calls:
        model_server.calls((name, fields))
    model_server.answers("Erledigt.")
    await stacky.types(text, room=room)
    return {"changes": [], **stacky.turns()[-1]}


# ── What the family asked for ─────────────────────────────────────────────

async def test_a_name_of_several_words_ticks_that_item_only(stacky, memory, model_server, homeserver):
    await _asks(stacky, model_server,
                ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]}))

    assert _ticked(memory) == ["Pizza Teig"]
    assert "✓ Pizza Teig ist abgehakt." in homeserver.sent[-1]["body"]
    assert memory.authors() == ["homer <homer@simpson>"]


async def test_a_name_that_fits_two_items_changes_nothing_and_asks_once(
        stacky, memory, model_server, homeserver):
    """The turn ends with the question. The answer's hint names the tool's field."""
    model_server.calls(("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza"]}))
    await stacky.types("Pizza gekauft")

    assert _ticked(memory) == []
    assert "Pizza Käse oder Pizza Teig" in homeserver.sent[-1]["body"]
    assert len(model_server.requests) == 1
    assert [c["ok"] for c in stacky.turns()[-1]["changes"]] == [False]

    await _asks(stacky, model_server, ("change_list", {"action": "tick", "list": "groceries",
                                                "items": ["Pizza"], "all": True}), text="beide")

    asked = [m["content"] for m in model_server.requests[1]["messages"] if m["role"] == "tool"][0]
    assert "set all to tick every one" in asked and "--all" not in asked
    assert _ticked(memory) == ["Pizza Käse", "Pizza Teig"]


async def test_a_name_ticks_the_item_with_that_word_and_never_one_that_holds_it(stacky, memory, model_server):
    """"Eis" is a word of "Eis am Stiel". It is only the end of "Reis"."""
    memory.edited_in_forgejo({GROCERIES: list_page("groceries", "Groceries", "Reis", "Eis am Stiel")})

    await _asks(stacky, model_server, ("change_list", {"action": "tick", "list": "groceries", "items": ["Eis"]}),
                text="Eis hab ich")

    assert _ticked(memory) == ["Eis am Stiel"] and _open(memory) == ["Reis"]


async def test_an_item_that_is_ticked_already_is_no_failure_and_nobodys_change(stacky, memory, model_server):
    """The model reads who ticked only for a tick that was written."""
    tick = ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]})
    await _asks(stacky, model_server, tick)
    assert "ticked off Pizza Teig on Groceries (by homer)" in _read_back(model_server)

    turn = await _asks(stacky, model_server, tick)

    assert "'Pizza Teig' is already ticked" in _read_back(model_server)
    assert "already ticked (by" not in _read_back(model_server)
    assert [c["ok"] for c in turn["changes"]] == [True] and len(memory.new_commits()) == 1


async def test_both_ticks_what_the_question_offered_and_no_more(stacky, memory, model_server):
    """The question offers the two ice creams. "Beide" never means the rice."""
    memory.edited_in_forgejo({GROCERIES: list_page("groceries", "Groceries", "Reis", "Eis am Stiel", "Eis Vanille")})
    eis = {"action": "tick", "list": "groceries", "items": ["Eis"]}
    model_server.calls(("change_list", eis))
    await stacky.types("Eis hab ich")
    assert _ticked(memory) == []

    await _asks(stacky, model_server, ("change_list", {**eis, "all": True}), text="beide")

    assert _ticked(memory) == ["Eis am Stiel", "Eis Vanille"] and _open(memory) == ["Reis"]


async def test_the_model_reads_the_sections_of_the_choices_and_no_id(stacky, memory, model_server, homeserver):
    """The person reads the names alone, because they tell the two apart."""
    memory.edited_in_forgejo({GROCERIES: list_page("groceries", "Groceries", sections={
        "Kühlregal": ["Pizza Käse"], "Backen": ["Pizza Teig"]})})
    await _asks(stacky, model_server, ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza"]}),
                text="Pizza gekauft")
    assert homeserver.sent[-1]["body"] == "Was genau meinst du mit Pizza: Pizza Käse oder Pizza Teig?"

    model_server.answers("Gern.")
    await stacky.types("Danke")
    [read] = [m["content"] for m in model_server.requests[-1]["messages"] if m["role"] == "tool"]
    assert '"Pizza Käse" in "Kühlregal"; "Pizza Teig" in "Backen"' in read
    pizza = {"action": "tick", "items": ["Pizza"]}
    [choices] = MemoryAPI(memory.curator, token=AGENT_TOKEN, where="the curator").change_list(
        pizza, by="homer", audience=["homer"])["ambiguous"].values()
    assert len(choices) == 2 and not any(choice["id"] in read for choice in choices)


async def test_a_calendar_title_of_several_words_is_one_entry(stacky, memory, model_server, homeserver):
    await _asks(stacky, model_server, ("change_list", {
        "action": "add", "list": "calendar", "items": ["Wandertag für Bart"], "due": SOON}))

    assert [i for i in _open(memory, DATES) if "Zahnarzt" not in i] == [f"Wandertag für Bart 📅 {SOON}"]
    assert "✓ Wandertag für Bart steht im Kalender." in homeserver.sent[-1]["body"]


async def test_a_moved_item_is_on_the_other_list(stacky, memory, model_server):
    await _asks(stacky, model_server, ("change_list", {
        "action": "move", "list": "groceries", "items": ["Pizza Teig"], "to": "Tiefkühl"}))

    assert "Pizza Teig" in _open(memory, FROZEN) and "Pizza Teig" not in _open(memory)


async def test_untick_and_remove_take_whole_names_too(stacky, memory, model_server):
    await _asks(stacky, model_server,
                ("change_list", {"action": "tick", "list": "groceries", "all": True}),
                ("change_list", {"action": "untick", "list": "groceries", "items": ["Pizza Teig"]}),
                ("change_list", {"action": "remove", "list": "groceries", "items": ["Pizza Teig"]}))

    assert _ticked(memory) == ["Pizza Käse", "Milch", "Lisa's Tofu"] and _open(memory) == []


async def test_a_part_of_a_name_removes_nothing_and_the_model_reads_what_is_open(stacky, memory, model_server):
    memory.edited_in_forgejo({GROCERIES: list_page("groceries", "Groceries", "Buttermilch")})

    turn = await _asks(stacky, model_server,
                       ("change_list", {"action": "remove", "list": "groceries", "items": ["Milch"]}))

    assert _open(memory) == ["Buttermilch"]
    assert "no item matching 'Milch' on Groceries. Open items: Buttermilch" in _read_back(model_server)
    assert [(c["line"], c["ok"]) for c in turn["changes"]] == [("memory list remove groceries Milch", False)]


@pytest.mark.parametrize("action, box, hint", [
    ("untick", "x", " If every one is meant, set all to untick every one."), ("remove", " ", "")])
async def test_a_name_on_the_list_twice_is_asked_for_and_the_model_reads_both_places(
        stacky, memory, model_server, homeserver, action, box, hint):
    page = list_page("groceries", "Groceries", sections={"Kühlregal": ["Pizza"], "Backen": ["Pizza"]})
    memory.edited_in_forgejo({GROCERIES: page.replace("- [ ]", f"- [{box}]")})
    model_server.calls(("change_list", {"action": action, "list": "groceries", "items": ["Pizza"]}))
    await stacky.types("Kümmer dich um die Listen")

    assert len(memory.new_commits()) == 1, "only the edit in Forgejo"
    assert homeserver.sent[-1]["body"] == \
        "Was genau meinst du mit Pizza: Pizza (Kühlregal) oder Pizza (Backen)?"
    [asked] = stacky.turns()[-1]["changes"]
    assert asked["reason"] == ("'Pizza' matches several items: \"Pizza (Kühlregal)\"; \"Pizza (Backen)\". "
                               f"Name the item more exactly.{hint}")


@pytest.mark.parametrize("name", ["calendar", "Dates"])
async def test_a_date_is_removed_by_a_part_of_its_name_as_before(stacky, memory, model_server, name):
    memory.edited_in_forgejo({DATES: list_page("dates", "Dates", f"Zahnarzt Bart 📅 {SOON}", kind="calendar")})

    await _asks(stacky, model_server, ("change_list", {"action": "remove", "list": name, "items": ["Zahnarzt"]}))

    assert _open(memory, DATES) == [] and "removed Zahnarzt Bart from Dates" in _read_back(model_server)


async def test_a_private_date_is_removed_and_the_familys_date_of_that_name_stays(stacky, memory, model_server):
    private = {"list": "calendar", "items": ["Zahnarzt"], "private": True}
    await _asks(stacky, model_server, ("change_list", {"action": "add", "due": SOON, **private}),
                ("change_list", {"action": "remove", **private}))

    assert _open(memory, HOMERS_DATES) == [] and _open(memory, DATES) == [f"Zahnarzt 📅 {SOON}"]


async def test_the_clear_names_are_ticked_and_the_question_names_the_rest(
        stacky, memory, model_server, homeserver):
    await _asks(stacky, model_server, ("change_list", {
        "action": "tick", "list": "groceries", "items": ["Lisa's Tofu", "Pizza"]}))

    assert _ticked(memory) == ["Lisa's Tofu"]
    assert "Lisa's Tofu ist abgehakt." in homeserver.sent[-1]["body"]
    assert "Pizza Käse oder Pizza Teig" in homeserver.sent[-1]["body"]


async def test_without_a_list_each_item_goes_where_it_was_and_is_in_the_receipt(
        stacky, memory, model_server):
    """The first item of several is an item, never the list. An unknown one holds none back."""
    turn = await _asks(stacky, model_server, ("change_list", {"action": "add", "items": ["Eis", "Milch", "Socken"]}),
                       ("change_list", {"action": "add", "list": "groceries", "items": ["Socken"]}))

    assert [c["line"] for c in turn["changes"] if c["ok"]] == [
        "memory list add Eis", "memory list add Milch", "memory list add groceries Socken"]
    assert [c for c in turn["changes"] if not c["ok"] and not c.get("repaired")] == []
    assert "Socken" in _open(memory)


# ── How a model writes the names ──────────────────────────────────────────

@pytest.mark.parametrize("items", [
    pytest.param('["Pizza Teig"]', id="the array as text"),
    pytest.param("Pizza Teig", id="one plain text"),
    pytest.param(['"Pizza Teig"'], id="quotes around the name"),
    pytest.param(["Pizza\n  Teig"], id="a line break in the name"),
])
async def test_each_way_to_write_the_name_is_the_whole_item(stacky, memory, model_server, items):
    await _asks(stacky, model_server, ("change_list", {"action": "tick", "list": "groceries", "items": items}))

    assert _ticked(memory) == ["Pizza Teig"]


# ── A question about a list ───────────────────────────────────────────────

async def test_the_tool_says_that_it_changes_and_where_a_question_goes(stacky, model_server):
    """A model can take the tool for a way to read, and fill in `add` for a
    question about the calendar. An invented date is then on it.

    The description names the tool that a question goes to, and no command. A
    model calls a command that it reads there as if it were a tool."""
    model_server.answers("Hallo.")
    await stacky.types("Hallo")

    offered = [t["function"] for t in model_server.requests[-1]["tools"]]
    tool = next(t for t in offered if "items" in t["parameters"]["properties"])
    assert tool["name"] == "change_list"
    assert "stack tool" in tool["description"]
    assert "memory list" not in tool["description"]


# ── The stack tool no longer changes items for the model ──────────────────

@pytest.mark.parametrize("name, fields", [
    ("stack", {"args": ["memory", "list", "tick", "groceries", "Pizza", "Teig"]}),
    ("stack", {"command": "stack memory list tick groceries Milch"}),
    ("stack", {"command": "stack stack memory list tick groceries Milch"}),
    ("stack", {"command": "memory list --json tick groceries Milch"}),
    ("stack", {"command": "memory list --as homer tick groceries Milch"}),
    ("stack", {"command": "memory list show groceries\nmemory list tick groceries Milch"}),
    ("stack memory list tick", {"args": ["groceries", "Milch"]}),
    ("stack memory list", {"command": "remove groceries Milch"}),
    ("stack", {"args": ["memory", "list", "add", "groceries", "Brot"]}),
    ("stack", {"args": ["memory", "list", "untick", "groceries", "Milch"]}),
    ("stack", {"args": ["memory", "list", "move", "groceries", "Milch", "--to", "Tiefkühl"]}),
])
async def test_a_models_item_command_runs_nothing_and_names_the_list_tool(
        stacky, memory, model_server, homeserver, name, fields):
    """The family reads a failure in place of the model's "done", because nothing ran."""
    turn = await _asks(stacky, model_server, (name, fields))

    assert memory.new_commits() == []
    assert "`change_list` tool" in _read_back(model_server)
    assert [c["ok"] for c in turn["changes"]] == [False]
    assert "Erledigt." not in homeserver.sent[-1]["body"]


async def test_an_item_command_written_as_the_answer_runs_nothing(
        stacky, memory, model_server, homeserver):
    model_server.answers("stack memory list tick groceries Milch").answers("Erledigt.")

    await stacky.types("Milch gekauft")

    assert memory.new_commits() == [] and "`change_list` tool" in _read_back(model_server)
    assert "Erledigt." not in homeserver.sent[-1]["body"]


async def test_after_a_refused_command_the_list_call_leaves_no_failure_to_tell(
        stacky, memory, model_server, homeserver):
    turn = await _asks(stacky, model_server,
                       ("stack", {"args": ["memory", "list", "tick", "groceries", "Pizza", "Teig"]}),
                       ("change_list", {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]}))

    assert _ticked(memory) == ["Pizza Teig"]
    assert [c for c in turn["changes"] if not c["ok"] and not c.get("repaired")] == []
    assert homeserver.sent[-1]["body"].startswith("Erledigt.")


async def test_the_other_list_commands_still_run_for_the_model(stacky, memory, model_server):
    await _asks(stacky, model_server,
                ("stack", {"args": ["memory", "list", "create", "baumarkt", "--title", "Baumarkt"]}),
                ("change_list", {"action": "add", "list": "baumarkt", "items": ["Lange Schrauben"]}),
                ("stack", {"args": ["memory", "list", "show", "baumarkt"]}))

    assert "Lange Schrauben" in _read_back(model_server)


async def test_a_persons_own_command_still_ticks(stacky, memory, model_server):
    await stacky.types("!memory list tick groceries 'Pizza Teig'")

    assert _ticked(memory) == ["Pizza Teig"] and model_server.requests == []


async def test_a_persons_help_names_the_item_commands(stacky, homeserver):
    await stacky.types("!")

    assert "memory list add|tick|untick|remove|move" in homeserver.sent[-1]["body"]


# ── Whose lists ───────────────────────────────────────────────────────────

async def test_another_persons_own_list_stays_out_of_reach(stacky, memory, model_server):
    await _asks(stacky, model_server,
                ("change_list", {"action": "tick", "list": "gifts", "items": ["Bowling ball"]}))

    assert memory.new_commits() == [] and "Bowling ball" not in _read_back(model_server)


@pytest.mark.parametrize("field", ["as", "audience"])
async def test_a_model_never_says_who_ticks(stacky, memory, model_server, field):
    """The tick is by the person who wrote the message, whatever the model fills in."""
    await _asks(stacky, model_server, ("change_list", {
        "action": "tick", "list": "groceries", "items": ["Milch"], field: "marge"}))
    assert _ticked(memory) == ["Milch"] and memory.authors() == ["homer <homer@simpson>"]

    await _asks(stacky, model_server, ("change_list", {
        "action": "tick", "list": "gifts", "items": ["Bowling ball"], field: "marge"}))
    assert _ticked(memory, MARGES) == []


async def test_a_tick_that_the_memory_refuses_is_told_and_the_claim_is_not(tmp_path, model_server):
    """The person reads one sentence, without an error text. The model claims the tick all the same."""
    async with running_home(tmp_path, SEED, model_url=model_server.url, agent_token="outdated") as home:
        await _asks(home.bot, model_server, (
            "change_list", {"action": "tick", "list": "groceries", "items": ["Milch"]}), text="Milch gekauft")

        assert home.homeserver.sent[-1]["body"] == "Milch konnte ich nicht abhaken."
        assert home.memory.new_commits() == []


async def test_a_private_date_is_on_the_persons_own_calendar(stacky, memory, model_server):
    await _asks(stacky, model_server, ("change_list", {
        "action": "add", "list": "calendar", "items": ["09:00 Urologe"], "due": SOON, "private": True}))

    assert "Urologe" in memory.text(HOMERS_DATES) and "Urologe" not in memory.text(DATES)


async def test_a_list_that_does_not_exist_is_never_read_as_an_item(stacky, memory, model_server):
    """The command reads a first word that names no list as an item: "milch" would be ticked."""
    await _asks(stacky, model_server,
                ("change_list", {"action": "tick", "list": "milch", "items": ["Pizza Teig"]}), room=DIRECT)

    assert memory.new_commits() == []


# ── A call that cannot run as written ─────────────────────────────────────

@pytest.mark.parametrize("fields, named", [
    ({"action": "buy", "list": "groceries", "items": ["Milch"]}, "action"),
    ({"action": "tick", "items": ["Milch"]}, "list"),
    ({"action": "tick", "list": "groceries"}, "items"),
    ({"action": "tick", "list": "groceries", "items": [""], "all": True}, "items"),
    ({"action": "tick", "list": "groceries", "items": " ", "all": True}, "items"),
    ({"action": "tick", "list": "groceries", "items": [True], "all": True}, "items"),
    ({"action": "tick", "list": "groceries", "items": {"a": "Milch"}, "all": True}, "items"),
    ({"action": "tick", "list": "groceries", "items": ["--all"]}, "items"),
    ({"action": "tick", "list": "--all", "items": ["Milch"]}, "list"),
    ({"action": "add", "list": "groceries", "items": ["Brot"], "section": "--as"}, "section"),
    ({"action": "add", "list": "groceries", "items": ["Brot"], "for": ["--as"]}, "for"),
    ({"action": "remove", "list": "groceries", "items": ["Milch"], "all": True}, "all"),
    ({"action": "move", "list": "groceries", "items": ["Milch"], "to": "Tiefkühl", "all": True}, "all"),
    ({"action": "add", "list": "groceries", "items": ["Brot"], "all": True}, "all"),
    ({"action": "tick", "list": "groceries", "items": ["Milch"], "due": SOON}, "due"),
    ({"action": "tick", "list": "groceries", "items": ["Milch"], "all": "maybe"}, "all"),
    ({"action": "tick", "list": "groceries", "items": ["Milch"], "private": True}, "private"),
    ({"action": "add", "list": "calendar", "items": ["Kino"], "due": SOON, "private": True,
      "for": ["bart"]}, "for"),
    ({"action": "add", "list": "calendar", "items": ["Kino"]}, "due"),
    ({"action": "add", "list": "calendar", "items": ["Kino"], "due": "Freitag"}, "due"),
    ({"action": "move", "list": "groceries", "items": ["Milch"]}, "to"),
    ({"action": "add", "list": "groceries", "item": "Brot"}, "item"),
])
async def test_a_call_that_does_not_fit_changes_nothing_and_names_the_field(
        stacky, memory, model_server, fields, named):
    turn = await _asks(stacky, model_server, ("change_list", fields))

    assert memory.new_commits() == [] and [c["ok"] for c in turn["changes"]] == [False]
    assert f"`{named}`" in _read_back(model_server)


async def test_a_change_the_model_only_claims_is_told_as_failed(stacky, memory, model_server, homeserver):
    """The family reads the failure in place of the model's "done", because nothing ran."""
    model_server.calls(("change_list", {"action": "add", "list": "calendar", "items": ["Kino"]})) \
        .answers("Kino steht im Kalender.")

    await stacky.types("Trag Kino ein")

    assert memory.new_commits() == []
    said = homeserver.sent[-1]["body"]
    assert said == NOT_CHANGED


@pytest.mark.parametrize("wrong, right", [
    pytest.param({"action": "add", "list": "calendar", "items": ["Kino"]},
                 {"action": "add", "list": "calendar", "items": ["Kino"], "due": SOON}, id="the calendar"),
    pytest.param({"action": "add", "list": "groceries", "items": ["Milch"], "to": "Tiefkühl"},
                 {"action": "move", "list": "groceries", "items": ["Milch"], "to": "Tiefkühl"},
                 id="another action"),
    pytest.param({"action": "move", "list": "groceries", "items": ["Pizza Teig"]},
                 {"action": "move", "list": "groceries", "items": ["Pizza Teig"], "to": "Tiefkühl"},
                 id="a move of a name of several words"),
    pytest.param({"action": "remove", "items": ["Milch"]},
                 {"action": "remove", "list": "groceries", "items": ["Milch"]}, id="the list named"),
])
async def test_a_corrected_call_leaves_no_failure_to_tell(
        stacky, model_server, homeserver, wrong, right):
    turn = await _asks(stacky, model_server, ("change_list", wrong), ("change_list", right))

    assert homeserver.sent[-1]["body"].startswith("Erledigt.")
    assert [c for c in turn["changes"] if not c["ok"] and not c.get("repaired")] == []


KINO_UNDATED = {"action": "add", "list": "calendar", "items": ["Kino"]}
TICK_MILCH = {"action": "tick", "list": "groceries", "items": ["Milch"]}
ADD_BROT = {"action": "add", "list": "groceries", "items": ["Brot"]}


@pytest.mark.parametrize("failed, worked, receipt", [
    pytest.param(("change_list", KINO_UNDATED), TICK_MILCH, "Milch ist abgehakt.", id="unreadable fields"),
    pytest.param(("stack", {"command": "stack memory list tick groceries Milch"}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="a refused command"),
    pytest.param(("stack", {"command": "memory list move groceries Milch --to Tiefkühl"}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="a refused move"),
    pytest.param(("stack", {"command": "memory list tick groceries Brot\nmemory list tick groceries Milch"}),
                 ADD_BROT, "Brot steht auf der Liste Groceries.", id="two refused lines, one made up for"),
    pytest.param(("change_list", {"action": "tick", "items": ["Brot", "Milch"]}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="only one of the items"),
    pytest.param(("change_list", {"action": "tick", "items": ["Milch"]}), {**ADD_BROT, "items": ["Hafer Milch"]},
                 "Hafer Milch steht auf der Liste Groceries.", id="a longer name that holds the failed one"),
    pytest.param(("change_list", {"action": "tick", "items": ["Eis", "Eis am Stiel"]}),
                 {**ADD_BROT, "items": ["Eis am Stiel"]},
                 "Eis am Stiel steht auf der Liste Groceries.", id="one of two names that share a word"),
    pytest.param(("stack", {"command": "memory list tick --private calendar Kino"}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="a flag before the item"),
    pytest.param(("stack", {"command": f"memory list add --due {SOON} calendar Kino"}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="an option's value before the item"),
    pytest.param(("stack", {"command": "memory list tick groceries --all Milch"}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="all before the item"),
    pytest.param(("stack", {"command": "memory list tick Milch --all"}), ADD_BROT,
                 "Brot steht auf der Liste Groceries.", id="a lone item with all"),
])
async def test_a_change_of_other_items_leaves_the_failure_to_tell(
        stacky, model_server, homeserver, failed, worked, receipt):
    """The family reads the failure in place of the model's claim, and what did work."""
    turn = await _asks(stacky, model_server, failed, ("change_list", worked))

    said = homeserver.sent[-1]["body"]
    assert "Erledigt." not in said and NOT_CHANGED in said and "Error" not in said
    assert receipt in said
    assert [c["ok"] for c in turn["changes"] if not c.get("repaired")] == [True, False]


async def test_each_of_two_failures_is_told_until_its_own_items_are_changed(
        stacky, model_server, homeserver):
    """The second failed call does not take the place of the first, because it names another item."""
    turn = await _asks(stacky, model_server, ("change_list", KINO_UNDATED),
                       ("change_list", {"action": "tick", "items": ["Milch"]}), ("change_list", TICK_MILCH))

    assert homeserver.sent[-1]["body"].endswith(NOT_CHANGED)
    assert [("`due`" in c["reason"], c.get("repaired", False)) for c in turn["changes"] if not c["ok"]] == [
        (False, True), (True, False)]


@pytest.mark.parametrize("wrong, right", [
    pytest.param(("change_list", {"action": "add", "items": ["Eis", "Milch"], "due": "Freitag"}),
                 [{"action": "add", "items": ["Eis", "Milch"]}], id="one line for each item"),
    pytest.param(("change_list", {"action": "tick", "items": ["Milch", "Pizza Teig"]}),
                 [TICK_MILCH, {"action": "tick", "list": "groceries", "items": ["Pizza Teig"]}],
                 id="one call for each item"),
    pytest.param(("stack", {"command": f"memory list add calendar Kino --due {SOON}"}),
                 [{**KINO_UNDATED, "due": SOON}], id="a refused command with an option"),
    pytest.param(("stack", {"command": f"memory list add --due {SOON} calendar Kino"}),
                 [{**KINO_UNDATED, "due": SOON}], id="an option before the item"),
    pytest.param(("stack", {"command": "memory list tick groceries Pizza Teig Pizza Käse"}),
                 [{"action": "tick", "list": "groceries", "items": ["Pizza Teig"]},
                  {"action": "tick", "list": "groceries", "items": ["Pizza Käse"]}],
                 id="split names that share a word"),
    pytest.param(("stack", {"command": "memory list tick groceries --all"}),
                 [{"action": "tick", "list": "groceries", "all": True}], id="the whole list"),
    pytest.param(("change_list", {"action": "tick", "list": "groceries"}), [TICK_MILCH], id="no item named"),
])
async def test_a_failure_is_repaired_once_all_its_items_are_changed(
        stacky, model_server, homeserver, wrong, right):
    turn = await _asks(stacky, model_server, wrong, *(("change_list", fields) for fields in right))

    assert homeserver.sent[-1]["body"].startswith("Erledigt.")
    assert [c for c in turn["changes"] if not c["ok"] and not c.get("repaired")] == []


async def test_a_corrected_call_that_asks_back_tells_only_the_question(stacky, model_server, homeserver):
    items = ["Milch", "Pizza"]
    model_server.calls(("change_list", {"action": "tick", "items": items})) \
        .calls(("change_list", {"action": "tick", "list": "groceries", "items": items}))

    await stacky.types("Milch und Pizza gekauft")

    said = homeserver.sent[-1]["body"]
    assert "Pizza Käse oder Pizza Teig" in said and "Error: " not in said


async def test_all_without_items_tells_the_whole_list_also_for_a_new_list(
        stacky, model_server, homeserver):
    """The turn read the lists' titles before the list was made. The one word is still the list."""
    await _asks(stacky, model_server,
                ("stack", {"args": ["memory", "list", "create", "baumarkt", "--title", "Baumarkt"]}),
                ("change_list", {"action": "add", "list": "baumarkt", "items": ["Schrauben"]}),
                ("change_list", {"action": "tick", "list": "baumarkt", "all": True}))

    assert "✓ Auf der Liste baumarkt ist alles abgehakt." in homeserver.sent[-1]["body"]


async def test_a_move_to_its_own_list_names_no_command_the_model_may_not_run(
        stacky, memory, model_server):
    await _asks(stacky, model_server, ("change_list", {
        "action": "move", "list": "groceries", "items": ["Milch"], "to": "Groceries"}))

    answer = _read_back(model_server)
    assert memory.new_commits() == []
    assert "section" in answer and "memory list add" not in answer and "--" not in answer


async def test_the_command_answers_with_the_tools_fields(stacky, memory, model_server):
    """The tool does not know that `dates` is a calendar. The command asks for the date."""
    await _asks(stacky, model_server, ("change_list", {"action": "add", "list": "dates", "items": ["Kino"]}))

    assert memory.new_commits() == []
    assert "due" in _read_back(model_server) and "--due" not in _read_back(model_server)


# ── The prompt's start ────────────────────────────────────────────────────

async def test_the_tools_are_the_same_bytes_in_every_room(stacky, model_server):
    model_server.answers("Hallo.").answers("Hallo.")

    await stacky.types("Hallo")
    await stacky.types("Stacky, hallo", room=FAMILY)

    first, second = (json.dumps(r["tools"]) for r in model_server.requests)
    assert first == second
    names = [t["function"]["name"] for t in model_server.requests[0]["tools"]]
    assert names == ["stack", "remind", "change_list", "send"]
    row = next(line for line in model_server.requests[0]["tools"][0]["function"]["description"].splitlines()
               if "stack memory list" in line)
    assert not {"add", "tick", "untick", "remove", "move"} & set(row.split("  ")[1].replace("|", " ").split())
