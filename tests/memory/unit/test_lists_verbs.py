"""Untick, remove and "everything" through the curator's lists API: which items change, and what stays.

Homer runs the commands as `./stack memory list` does, through `Stack.run_cli_command`.
The tests of `except` send the request of a client, because no command has it. Each test reads the
lists back as Forgejo holds them.
"""

from __future__ import annotations

import pytest

from stack.memory import MemoryAPI, Refused
from tests.memory.unit.dsl import commit
from tests.memory.unit.instance import AGENT_TOKEN, TOKEN, curator_serving, running_memory

GROCERIES, PHARMACY, DATES = (f"family/lists/{slug}.md" for slug in ("groceries", "pharmacy", "dates"))
OWN_DATES = "homer/lists/dates-homer.md"
HOMER = {"family/people/homer.md": "---\ntype: person\ntitle: Homer Simpson\naccount: homer\n---\n"}


def _page(path: str, *lines: str, kind: str = "todo") -> dict[str, str]:
    """A list at `path`. A line "x Milch" is ticked, "## Kühlregal" is a heading, any other is open."""
    slug = path.rsplit("/", 1)[1].removesuffix(".md")
    body = "".join(f"\n{line}\n\n" if line.startswith("##") else
                   f"- [x] {line[2:]} ✅ 2026-12-01\n" if line.startswith("x ") else f"- [ ] {line}\n" for line in lines)
    return {path: f"---\ntype: list\ncard_id: list-{slug}\ntitle: {slug.title()}\nkind: {kind}\n---\n\n{body}"}


@pytest.fixture
def memory_with(tmp_path):
    """Starts a memory with these pages. It stops after the test."""
    running = []

    def start(*pages: dict[str, str]):
        memory = running_memory(tmp_path, {**HOMER, **{path: text for page in pages for path, text in page.items()}})
        running.append(memory)
        return memory.__enter__()
    yield start
    for memory in running:
        memory.__exit__(None, None, None)


def _runs(memory, *words: str) -> dict:
    homer = memory.person("homer")
    return homer.runs("memory", "list", [*words, "--as", "homer"])


def _sends(url: str, action: str, **fields) -> dict:
    """The answer to a request of the agent, for Homer alone."""
    return MemoryAPI(url, token=AGENT_TOKEN, where="the curator").change_list(
        {"action": action, **fields}, by="homer", audience=["homer"])


def _lines(memory, path: str = GROCERIES) -> list[str]:
    """The items at `path`, a ticked one with "x " before it."""
    return [("x " if line.startswith("- [x]") else "") + line[6:].split(" ✅")[0]
            for line in memory.text(path).splitlines() if line.startswith("- [")]


EIGHT = ("Milch", "Eier", "Vollkornbrot", "Butter", "Käse", "Reis", "Nudeln", "Salz")


# ── Everything, and everything but ────────────────────────────────────────

def test_everything_but_the_bread_is_ticked(memory_with):
    memory = memory_with(_page(GROCERIES, *EIGHT))

    answer = _sends(memory.curator, "tick", list="groceries", all=True, **{"except": ["Brot"]})

    assert _lines(memory) == [item if item == "Vollkornbrot" else f"x {item}" for item in EIGHT]
    assert len(answer["changes"]) == 7 and len(memory.new_commits()) == 1


def test_an_untick_of_everything_can_leave_one_ticked_too(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch", "x Vollkornbrot", "Eier"))

    answer = _sends(memory.curator, "untick", list="groceries", all=True, **{"except": ["Brot"]})

    assert _lines(memory) == ["Milch", "x Vollkornbrot", "Eier"]
    assert [(c["item"], c["was"], c["now"]) for c in answer["changes"]] == [("Milch", "ticked", "open")]


def test_an_excepted_item_that_is_written_twice_stays_open_twice(memory_with):
    memory = memory_with(_page(GROCERIES, "Brot", "Milch", "Brot"))

    _sends(memory.curator, "tick", list="groceries", all=True, **{"except": ["Brot"]})

    assert _lines(memory) == ["Brot", "x Milch", "Brot"]


@pytest.mark.parametrize("unclear, field", [("Kaffee", "not_found"), ("Pizza", "ambiguous")])
def test_an_exception_that_is_not_clear_changes_nothing_and_is_named(memory_with, unclear, field):
    memory = memory_with(_page(GROCERIES, "Milch", "Pizza Käse", "Pizza Teig"))

    answer = _sends(memory.curator, "tick", list="groceries", all=True, **{"except": ["Milch", unclear]})

    assert list(answer[field]) == [unclear] and "changes" not in answer
    assert memory.new_commits() == []


def test_only_the_excepted_item_is_left_so_nothing_is_written(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch", "Brot"))

    answer = _sends(memory.curator, "tick", list="groceries", all=True, **{"except": ["Brot"]})

    assert answer["said"] == "nothing is open on Groceries but Brot" and memory.new_commits() == []
    assert [(after["list"], after["changed"]) for after in answer["after"]] == [("groceries", False)]


@pytest.mark.parametrize("action, line, said", [
    ("tick", "x Milch", "nothing is open on Groceries"),
    ("untick", "Milch", "nothing is ticked on Groceries; the list is already open"),
])
def test_everything_on_a_list_with_nothing_to_change_says_so(memory_with, action, line, said):
    memory = memory_with(_page(GROCERIES, line))

    answer = _runs(memory, action, "groceries", "--all")

    assert (answer["summary"], answer["committed"]) == (said, False) and memory.new_commits() == []


# ── Everything, without a list ────────────────────────────────────────────

@pytest.mark.parametrize("action, line", [("tick", "Milch"), ("untick", "x Milch")])
def test_everything_without_a_list_names_the_lists_to_choose_from(memory_with, action, line):
    memory = memory_with(_page(GROCERIES, line), _page(PHARMACY, line))

    answer = _runs(memory, action, "--all")

    assert "groceries" in answer["error"] and "pharmacy" in answer["error"] and memory.new_commits() == []
    with pytest.raises(Refused) as refused:
        _sends(memory.curator, action, all=True)
    assert (refused.value.status, refused.value.reason) == (422, "needs_list")


def test_everything_without_a_list_is_the_one_list_with_something_to_change(memory_with):
    """The open date on the calendar does not count, because "everything" never means the dates."""
    memory = memory_with(_page(GROCERIES, "Milch"), _page(PHARMACY, "x Pflaster"),
                         _page(DATES, "Zahnarzt 📅 2027-03-01", kind="calendar"))

    _runs(memory, "tick", "--all")

    assert _lines(memory) == ["x Milch"] and _lines(memory, DATES) == ["Zahnarzt 📅 2027-03-01"]


def test_everything_without_a_list_when_nothing_is_open_says_so(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch"))

    assert _runs(memory, "tick", "--all") == {"ok": True, "committed": False, "summary": "nothing is open on any list"}


# ── What a name means ─────────────────────────────────────────────────────

def test_an_untick_takes_the_whole_word_and_not_the_item_that_holds_it(memory_with):
    memory = memory_with(_page(GROCERIES, "Reis", "x Eis am Stiel"))

    _runs(memory, "untick", "groceries", "Eis")

    assert _lines(memory) == ["Reis", "Eis am Stiel"]
    assert memory.new_commits() == [
        commit(by="homer", saying="chore(lists): homer reopened Eis am Stiel on Groceries")]


def test_an_untick_finds_a_word_end_and_a_near_spelling_as_a_tick_does(memory_with):
    memory = memory_with(_page(GROCERIES, "x Vollmilch", "x Bananen"))

    _runs(memory, "untick", "groceries", "Milch", "Bananne")

    assert _lines(memory) == ["Vollmilch", "Bananen"]


@pytest.mark.parametrize("name", ["Milch", "Buttermilchh", "Brotchen"])
def test_a_remove_never_takes_an_item_that_only_resembles_the_name(memory_with, name):
    """A removed item is gone. Even an umlaut spelled otherwise is another name."""
    memory = memory_with(_page(GROCERIES, "Buttermilch", "Brötchen"))

    answer = _runs(memory, "remove", "groceries", name)

    assert answer["error"] == f"no item matching {name!r} on Groceries. Open items: Buttermilch; Brötchen"
    assert memory.new_commits() == []


def test_a_remove_takes_the_exact_name_in_any_case(memory_with):
    memory = memory_with(_page(GROCERIES, "Buttermilch", "Milch"))

    _runs(memory, "remove", "groceries", "MILCH")

    assert _lines(memory) == ["Buttermilch"]
    assert memory.new_commits() == [commit(by="homer", saying="chore(lists): homer removed Milch from Groceries")]


def test_a_remove_takes_the_open_item_before_a_ticked_one_of_its_name(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch", "Milch"))

    assert _sends(memory.curator, "remove", list="groceries", items=["Milch"])["changes"] == [
        {"item": "Milch", "list": "groceries", "section": "", "was": "open", "now": "none"}]
    assert _lines(memory) == ["x Milch"]
    _runs(memory, "remove", "groceries", "Milch")
    assert _lines(memory) == []


@pytest.mark.parametrize("box", ["", "x "])
def test_a_remove_asks_which_of_two_items_with_one_name_in_two_sections(memory_with, box):
    """Also when both are ticked. A tick takes the first one then, because it changes nothing."""
    memory = memory_with(_page(GROCERIES, "## Kühlregal", f"{box}Pizza", "## Tiefkühl", f"{box}Pizza", "Milch"))

    answer = _runs(memory, "remove", "groceries", "Milch", "Pizza")

    assert answer["error"] == ("'Pizza' matches several items: \"Pizza (Kühlregal)\"; \"Pizza (Tiefkühl)\". "
                               "Name the item more exactly.")
    assert memory.new_commits() == []


def test_an_untick_next_to_an_unclear_name_still_opens_the_clear_one(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch", "x Pizza Käse", "x Pizza Teig"))

    answer = _runs(memory, "untick", "groceries", "Milch", "Pizza")

    assert _lines(memory) == ["Milch", "x Pizza Käse", "x Pizza Teig"]
    assert answer["unclear"] == ["'Pizza' matches several items: \"Pizza Käse\"; \"Pizza Teig\". Name the item "
                                 "more exactly. If every one is meant, add --all to untick every one."]


@pytest.mark.parametrize("action", ["untick", "remove"])
@pytest.mark.parametrize("words", [("groceries", "Milch", "Kaffee"), ("Milch", "Pflaster", "Kaffee")])
def test_an_unknown_name_holds_the_whole_change_back(memory_with, action, words):
    memory = memory_with(_page(GROCERIES, "x Milch"), _page(PHARMACY, "x Pflaster"))

    answer = _runs(memory, action, *words)

    assert answer["error"].startswith("no item matching 'Kaffee' on") and memory.new_commits() == []


def test_an_unclear_name_keeps_a_remove_from_every_list(memory_with):
    memory = memory_with(_page(GROCERIES, "Milch", "Pflaster"), _page(PHARMACY, "Pflaster", "Salbe"))

    answer = _runs(memory, "remove", "Salbe", "Milch", "Pflaster")

    assert answer["error"] == ("'Pflaster' is on several lists (groceries: Pflaster; pharmacy: Pflaster). "
                               "Name the list.")
    assert memory.new_commits() == []


def test_without_a_list_an_untick_opens_the_item_where_it_is_ticked(memory_with):
    memory = memory_with(_page(GROCERIES, "Milch"), _page(PHARMACY, "x Milch"))

    _runs(memory, "untick", "Milch")

    assert _lines(memory, PHARMACY) == ["Milch"] and len(memory.new_commits()) == 1


def test_an_untick_of_an_open_item_says_so_and_writes_nothing(memory_with):
    memory = memory_with(_page(GROCERIES, "Milch"))

    assert _runs(memory, "untick", "groceries", "Milch")["summary"] == "'Milch' is already open"
    [change] = _sends(memory.curator, "untick", list="groceries", items=["Milch"])["changes"]
    assert (change["was"], change["now"], change["reason"]) == ("open", "open", "already")
    assert memory.new_commits() == []


def test_a_list_that_no_request_names_stays_as_it_is(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch", "Eier"), _page(PHARMACY, "x Milch"))
    before = memory.text(PHARMACY)

    _runs(memory, "untick", "groceries", "Milch")
    _runs(memory, "remove", "groceries", "Eier")
    _runs(memory, "tick", "groceries", "--all")

    assert memory.text(PHARMACY) == before and _lines(memory) == ["x Milch"]


# ── What a request may not say ────────────────────────────────────────────

@pytest.mark.parametrize("action, fields", [
    ("remove", {"items": ["Milch"], "all": True}),
    ("remove", {"all": True}),
    ("remove", {"items": ["Milch"], "except": ["Eier"]}),
    ("tick", {"items": ["Milch"], "except": ["Eier"]}),
    ("tick", {"items": ["Milch"], "all": True, "except": ["Eier"]}),
    ("tick", {"items": [" "], "all": True}),
    ("tick", {"items": ["Milch", ""], "all": True}),
    ("untick", {"all": True, "except": [""]}),
    ("untick", {}),
    ("reset", {"all": True}),
])
def test_a_request_that_could_mean_the_whole_list_by_mistake_is_refused(memory_with, action, fields):
    memory = memory_with(_page(GROCERIES, "Milch", "x Eier"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, action, list="groceries", **fields)

    assert (refused.value.status, refused.value.reason) == (422, "bad_request") and memory.new_commits() == []


def test_an_exception_next_to_a_typed_name_is_refused_and_not_left_out(memory_with):
    memory = memory_with(_page(GROCERIES, "Pizza Käse", "Pizza Teig"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, "tick", words=["groceries", "Pizza"], all=True, **{"except": ["Teig"]})

    assert refused.value.reason == "bad_request" and memory.new_commits() == []


def test_an_empty_word_next_to_the_list_never_means_the_whole_list(memory_with):
    memory = memory_with(_page(GROCERIES, "Milch"))

    assert "error" in _runs(memory, "tick", "groceries", "", "--all") and memory.new_commits() == []


# ── A list that changed in between ────────────────────────────────────────

class _Overtaken:
    """The real card store. Right before a commit, the first after `written`, Marge makes the groceries read `lines`."""

    def __init__(self, memory, *lines: str, written: int = 0):
        self._memory, self._store, self._lines, self._left = memory, memory.store, lines, written

    def __getattr__(self, name):
        return getattr(self._store, name)

    def commit(self, changes, **how):
        if self._left == 0:
            self._memory.edited_in_forgejo(_page(GROCERIES, *self._lines))
        self._left -= 1
        return self._store.commit(changes, **how)


@pytest.mark.parametrize("action, fields, before, meanwhile, after", [
    pytest.param("untick", {"items": ["Eis"]}, ["x Eis am Stiel"], ["x Eis am Stiel", "Brot"],
                 ["Eis am Stiel", "Brot"], id="untick"),
    pytest.param("remove", {"items": ["Milch"]}, ["Milch"], ["Milch", "Brot"], ["Brot"], id="remove"),
    pytest.param("untick", {"items": ["Pizza"], "all": True}, ["x Pizza Käse", "x Pizza Teig"],
                 ["x Pizza Käse", "x Pizza Teig", "Brot"], ["Pizza Käse", "Pizza Teig", "Brot"], id="every one"),
    pytest.param("untick", {"all": True}, ["x Milch", "x Eier"], ["x Milch", "x Eier", "Brot"],
                 ["Milch", "Eier", "Brot"], id="the whole list"),
    pytest.param("tick", {"all": True, "except": ["Brot"]}, ["Milch", "Vollkornbrot"],
                 ["Milch", "Vollkornbrot", "Eier"], ["x Milch", "Vollkornbrot", "x Eier"], id="everything but"),
    pytest.param("tick", {"all": True, "except": ["Brot"]}, ["Milch", "Vollkornbrot"], ["Milch", "Eier"],
                 ["x Milch", "x Eier"], id="everything but an item that is gone"),
])
def test_the_second_try_makes_the_same_change(memory_with, action, fields, before, meanwhile, after):
    memory = memory_with(_page(GROCERIES, *before))

    with curator_serving(_Overtaken(memory, *meanwhile), TOKEN) as url:
        answer = _sends(url, action, list="groceries", **fields)

    assert _lines(memory) == after and answer["action"] == action
    assert len(memory.new_commits()) == 2, "Marge's edit and Homer's change"


@pytest.mark.parametrize("action, before, meanwhile", [
    pytest.param("untick", ["x Eis am Stiel"], ["x Eis Vanille"], id="untick"),
    pytest.param("tick", ["Eis am Stiel"], ["Eis Vanille"], id="tick"),
])
def test_the_second_try_never_takes_another_item_for_one_that_is_gone(memory_with, action, before, meanwhile):
    memory = memory_with(_page(GROCERIES, *before))

    with curator_serving(_Overtaken(memory, *meanwhile), TOKEN) as url:
        answer = _sends(url, action, list="groceries", items=["Eis"])

    assert answer["not_found"] == ["Eis"] and _lines(memory) == meanwhile


def test_the_second_try_removes_no_ticked_item_for_the_open_one_that_is_gone(memory_with):
    memory = memory_with(_page(GROCERIES, "x Milch", "Milch"))

    with curator_serving(_Overtaken(memory, "x Milch"), TOKEN) as url:
        answer = _sends(url, "remove", list="groceries", items=["Milch"])

    assert answer["not_found"] == ["Milch"] and _lines(memory) == ["x Milch"]


def test_what_was_written_on_one_list_is_told_next_to_the_item_that_is_gone_on_another(memory_with):
    """Each list has its own commit. The remove from the pharmacy list stays."""
    memory = memory_with(_page(GROCERIES, "Milch"), _page(PHARMACY, "Pflaster"))

    with curator_serving(_Overtaken(memory, "Brot", written=1), TOKEN) as url:
        answer = _sends(url, "remove", items=["Pflaster", "Milch"])

    assert answer["said"].splitlines() == ["removed Pflaster from Pharmacy",
                                           "no item matching 'Milch' on Groceries. Open items: Brot"]
    assert [after["list"] for after in answer["after"]] == ["pharmacy"] and answer["not_found"] == ["Milch"]


# ── Dates ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("words", [("calendar", "Zahnarzt"), ("dates", "Zahnarzt"), ("Zahnarzt",)])
@pytest.mark.parametrize("action, box, after", [("untick", "x ", ["Zahnarzt Bart 📅 2027-03-01"]), ("remove", "", [])])
def test_an_entry_of_the_calendar_is_still_found_by_a_part_of_its_name(memory_with, action, box, after, words):
    entry = f"{box}Zahnarzt Bart 📅 2027-03-01"
    memory = memory_with(_page(GROCERIES, "Milch"), _page(DATES, entry, kind="calendar"))

    _runs(memory, action, *words)

    assert _lines(memory, DATES) == after and _lines(memory) == ["Milch"]


@pytest.mark.parametrize("action, fields", [
    ("untick", {"list": "calendar", "items": ["Zahnarzt"]}),
    ("remove", {"list": "dates", "items": ["Zahnarzt"]}),
    ("remove", {"items": ["Zahnarzt"]}),
    ("tick", {"list": "calendar", "all": True}),
])
def test_the_service_leaves_a_calendar_to_the_command(memory_with, action, fields):
    memory = memory_with(_page(DATES, "x Zahnarzt 📅 2027-03-01", "Kino 📅 2027-03-02", kind="calendar"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, action, **fields)

    assert (refused.value.status, refused.value.reason) == (422, "on_calendar") and memory.new_commits() == []


def test_a_private_date_is_removed_and_the_familys_entry_of_that_name_stays(memory_with):
    memory = memory_with(_page(DATES, "Zahnarzt 📅 2027-03-01", kind="calendar"))
    _runs(memory, "add", "calendar", "Zahnarzt", "--due", "2027-03-01", "--private")

    _runs(memory, "remove", "calendar", "Zahnarzt", "--private")

    assert _lines(memory, OWN_DATES) == [] and _lines(memory, DATES) == ["Zahnarzt 📅 2027-03-01"]


def test_a_date_and_an_item_in_one_remove_take_the_whole_name_of_the_item(memory_with):
    """The command makes this whole change, and its own rule finds parts of names. The exact item still comes first."""
    memory = memory_with(_page(GROCERIES, "Buttermilch", "Milch"),
                         _page(DATES, "Zahnarzt Bart 📅 2027-03-01", kind="calendar"))

    _runs(memory, "remove", "Milch", "Zahnarzt")

    assert _lines(memory) == ["Buttermilch"] and _lines(memory, DATES) == []


@pytest.mark.parametrize("action, groceries, pharmacy, date, names, after", [
    pytest.param("remove", ["Buttermilch"], ["Salbe"], "x Milch abholen", ["Milch"],
                 (["Buttermilch"], ["Salbe"], []), id="only a date has the word"),
    pytest.param("remove", ["x Milch"], ["Sonnenmilch"], "Zahnarzt", ["Milch", "Zahnarzt"],
                 ([], ["Sonnenmilch"], []), id="a ticked item next to a date"),
    pytest.param("remove", ["x Zahnarzt Rechnung"], ["Zahnarztseide"], "x Zahnarzt Bart", ["Zahnarzt"],
                 (["x Zahnarzt Rechnung"], ["Zahnarztseide"], []), id="parts of names on every list"),
    pytest.param("untick", ["Eis am Stiel"], ["x Reis"], "x Zahnarzt", ["Zahnarzt", "Eis"],
                 (["Eis am Stiel"], ["x Reis"], ["Zahnarzt"]), id="an untick"),
])
def test_next_to_a_date_an_item_is_still_found_by_the_one_name_rule(
        memory_with, action, groceries, pharmacy, date, names, after):
    """The command changes only the date, because its own rule finds parts of names."""
    memory = memory_with(_page(GROCERIES, *groceries), _page(PHARMACY, *pharmacy),
                         _page(DATES, f"{date} 📅 2027-03-01", kind="calendar"))

    _runs(memory, action, *names)

    dates = [line.split(" 📅")[0] for line in _lines(memory, DATES)]
    assert (_lines(memory), _lines(memory, PHARMACY), dates) == after


def test_a_date_that_is_not_clear_keeps_the_whole_remove_back(memory_with):
    """The service finds one entry by the whole word. The command also finds the other one, and asks."""
    memory = memory_with(_page(GROCERIES, "Milch"), _page(
        DATES, "Zahnarzt Bart 📅 2027-03-01", "Zahnarzttermin 📅 2027-03-02", kind="calendar"))

    answer = _runs(memory, "remove", "Milch", "Zahnarzt")

    assert "'Zahnarzt' matches several items" in answer["error"] and memory.new_commits() == []


def test_an_untick_of_a_date_and_an_unclear_item_opens_the_date_and_asks(memory_with):
    memory = memory_with(_page(GROCERIES, "x Pizza Käse", "x Pizza Teig", "x Milch"),
                         _page(DATES, "x Zahnarzt 📅 2027-03-01", kind="calendar"))

    answer = _runs(memory, "untick", "Pizza", "Zahnarzt", "Milch")

    assert [one["summary"] for one in answer["lists"]] == ["reopened Zahnarzt on Dates", "reopened Milch on Groceries"]
    assert len(answer["unclear"]) == 1 and "'Pizza' matches several items" in answer["unclear"][0]


def test_a_calendar_entry_by_the_start_of_a_word_needs_the_calendar_named(memory_with):
    memory = memory_with(_page(DATES, "Zahnarzt Bart 📅 2027-03-01", kind="calendar"))

    assert _runs(memory, "remove", "Zahn")["error"] == "no item matching 'Zahn' on any list"
    _runs(memory, "remove", "calendar", "Zahn")

    assert _lines(memory, DATES) == []
