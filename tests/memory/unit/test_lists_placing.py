"""Add and move through the curator's lists API: where the items go, and what stays.

Homer runs the commands as `./stack memory list` does, through `Stack.run_cli_command`. Some tests send the
request of a client, because no command shows the fields of the answer. Each test reads the lists back
as Forgejo holds them.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from stack import clock
from stack.memory import Refused
from tests.memory.unit.dsl import commit
from tests.memory.unit.instance import TOKEN, curator_serving

from .test_lists_verbs import (  # noqa: F401
    DATES,
    GROCERIES,
    OWN_DATES,
    PHARMACY,
    _lines,
    _page,
    _runs,
    _sends,
    memory_with,
)

BAUMARKT = "family/lists/baumarkt.md"
GIFTS, HOMERS = "marge/lists/gifts.md", "homer/lists/garage.md"
YESTERDAY = (clock.today() - timedelta(days=1)).isoformat()


def _sections(page: dict[str, str], *names: str) -> dict[str, str]:
    """`page` with these sections in its frontmatter."""
    listed = "".join(f"  - {name}\n" for name in names)
    return {path: text.replace("\nkind:", f"\nsections:\n{listed}kind:") for path, text in page.items()}


def _archive(slug: str, *lines: str, bucket: str = "family") -> dict[str, str]:
    return _page(f"{bucket}/lists/archive/{slug}/2026-11.md", *lines, kind="archive")


def _body(memory, path: str) -> str:
    return memory.text(path).split("---\n", 2)[2].strip("\n")


# ── An add opens a ticked item again ──────────────────────────────────────

def test_an_item_ticked_yesterday_is_open_again_in_its_section(memory_with):  # noqa: F811
    page = _sections(_page(GROCERIES, "Brot", "## Kühlregal", "x Joghurt natur"), "Kühlregal")
    memory = memory_with({GROCERIES: page[GROCERIES].replace("2026-12-01", YESTERDAY)})

    answer = _runs(memory, "add", "groceries", "Joghurt")

    assert _body(memory, GROCERIES) == "- [ ] Brot\n\n## Kühlregal\n\n- [ ] Joghurt natur"
    assert answer["summary"] == "added Joghurt natur to Groceries"
    assert memory.new_commits() == [
        commit(by="homer", saying="chore(lists): homer added Joghurt natur to Groceries")]


def test_the_answer_says_that_the_item_was_ticked(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "## Kühlregal", "x Joghurt natur"))

    answer = _sends(memory.curator, "add", list="groceries", items=["Joghurt"])

    assert answer["changes"] == [{"item": "Joghurt natur", "list": "groceries", "section": "Kühlregal",
                                  "was": "ticked", "now": "open", "named": "Joghurt"}]
    assert "without_section" not in answer


@pytest.mark.parametrize("ticked, name", [
    pytest.param(["Buttermilch"], "Milch", id="a word end"),
    pytest.param(["Bananen"], "Bananne", id="a near spelling"),
    pytest.param(["Joghurt natur", "Joghurt Erdbeer"], "Joghurt", id="two that read differently"),
])
def test_a_name_that_only_resembles_a_ticked_item_gets_its_own_line(memory_with, ticked, name):  # noqa: F811
    memory = memory_with(_page(GROCERIES, *(f"x {item}" for item in ticked)))

    _runs(memory, "add", "groceries", name)

    assert sorted(_lines(memory)) == sorted([*(f"x {item}" for item in ticked), name])


def test_the_exact_name_is_opened_before_a_longer_one(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "x Joghurt natur", "x Joghurt"))

    _runs(memory, "add", "groceries", "joghurt")

    assert _lines(memory) == ["x Joghurt natur", "Joghurt"]


def test_of_two_ticked_lines_of_one_name_only_the_last_bought_is_opened(memory_with):  # noqa: F811
    page = _page(GROCERIES, "x Milch", "Brot", "x Milch")[GROCERIES]
    memory = memory_with({GROCERIES: page.replace("2026-12-01", YESTERDAY, 1)})

    _runs(memory, "add", "groceries", "Milch")

    assert _lines(memory) == ["Milch", "Brot", "x Milch"]


def test_an_item_that_is_open_next_to_its_ticked_line_is_not_opened_twice(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch", "x Milch"))

    assert _runs(memory, "add", "groceries", "Milch")["committed"] is False
    assert _lines(memory) == ["Milch", "x Milch"] and memory.new_commits() == []


def test_a_word_of_an_item_that_is_open_and_ticked_gets_its_own_line(memory_with):  # noqa: F811
    """The ticked line stays ticked, because "Joghurt natur" would be on the list twice."""
    memory = memory_with(_page(GROCERIES, "Joghurt natur", "x Joghurt natur"))

    _runs(memory, "add", "groceries", "Joghurt")

    assert _lines(memory) == ["Joghurt natur", "x Joghurt natur", "Joghurt"]


def test_an_add_with_a_section_opens_the_ticked_item_there(memory_with):  # noqa: F811
    memory = memory_with(_sections(_page(GROCERIES, "x Milch", "## Obst", "Äpfel"), "Obst", "Kühlregal"))

    _runs(memory, "add", "groceries", "Milch", "--section", "kühlregal")

    assert _body(memory, GROCERIES) == "## Obst\n\n- [ ] Äpfel\n\n## Kühlregal\n- [ ] Milch"


# ── Where an add goes ─────────────────────────────────────────────────────

def test_without_a_list_an_item_goes_where_it_was_last_bought(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch"), _page(BAUMARKT, "Farbe"),
                         _archive("groceries", "x Batterien AA"),
                         {path: text.replace("2026-12-01", "2026-12-20")
                          for path, text in _archive("baumarkt", "x Batterien AA").items()})
    before = memory.text(GROCERIES)

    _runs(memory, "add", "batterien aa")

    assert _lines(memory, BAUMARKT) == ["Farbe", "Batterien AA"] and memory.text(GROCERIES) == before


def test_the_answer_for_several_lists_keeps_the_order_of_the_names(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "x Milch"), _page(PHARMACY, "x Pflaster"))

    answer = _runs(memory, "add", "Pflaster", "Milch")

    assert [one["summary"] for one in answer["lists"]] == ["added Pflaster to Pharmacy", "added Milch to Groceries"]
    assert len(memory.new_commits()) == 2, "one commit for each list"


def test_an_item_that_no_list_has_had_keeps_the_whole_add_back(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "x Milch"))

    answer = _runs(memory, "add", "Milch", "Kerzen")

    assert "no list has had 'Kerzen' before" in answer["error"] and "groceries" in answer["error"]
    assert memory.new_commits() == []


def test_an_item_known_from_another_persons_list_is_known_to_nobody_else(memory_with):  # noqa: F811
    """Neither Marge's list nor its archive tells that there is a bowling ball."""
    memory = memory_with(_page(GROCERIES, "Milch"), _page(GIFTS, "Ring"),
                         _archive("gifts", "x Bowling ball", bucket="marge"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, "add", items=["Bowling ball"])

    assert refused.value.reason == "bad_request" and "gifts" not in str(refused.value)
    assert memory.new_commits() == []


def test_two_lists_of_one_name_are_told_apart_by_where_the_item_was(memory_with):  # noqa: F811
    own = "homer/lists/groceries.md"
    memory = memory_with(_page(GROCERIES, "x Milch"), _page(own, "x Duff"))

    _runs(memory, "add", "Milch")

    assert _lines(memory) == ["Milch"] and _lines(memory, own) == ["x Duff"]


def test_a_topic_narrows_the_lists_an_add_looks_at(memory_with):  # noqa: F811
    camping = _page("family/lists/camping.md", "x Batterien")
    memory = memory_with(_page(GROCERIES, "Batterien"), {
        path: text.replace("\nkind:", "\ntopics:\n  - camping\nkind:") for path, text in camping.items()})

    _runs(memory, "add", "Batterien", "--topic", "camping")

    assert _lines(memory, "family/lists/camping.md") == ["Batterien"] and len(memory.new_commits()) == 1


# ── Sections ──────────────────────────────────────────────────────────────

def test_a_new_item_without_a_section_is_named_with_the_sections_to_choose_from(memory_with):  # noqa: F811
    memory = memory_with(_sections(_page(GROCERIES, "## Obst", "Äpfel"), "Obst", "Kühlregal"))

    answer = _sends(memory.curator, "add", list="groceries", items=["Tomaten", "Äpfel"])

    assert answer["without_section"] == [
        {"list": "groceries", "items": ["Tomaten"], "sections": ["Obst", "Kühlregal"]}]
    assert [(c["item"], c["was"], c["now"], c.get("reason")) for c in answer["changes"]] == [
        ("Tomaten", "none", "open", None), ("Äpfel", "open", "open", "already")]
    assert _body(memory, GROCERIES) == "- [ ] Tomaten\n\n## Obst\n\n- [ ] Äpfel"


@pytest.mark.parametrize("sections, fields", [((), {}), (("Obst",), {"section": "Obst"})])
def test_nothing_is_without_a_section_on_a_plain_list_or_in_a_named_one(memory_with, sections, fields):  # noqa: F811
    page = _page(GROCERIES, "Brot")
    memory = memory_with(_sections(page, *sections) if sections else page)

    assert "without_section" not in _sends(memory.curator, "add", list="groceries", items=["Tomaten"], **fields)


@pytest.mark.parametrize("action, fields", [
    ("add", {"section": "Dairy"}), ("move", {"section": "Dairy"}), ("move", {"to_list": "Dairy"}), ("move", {})])
def test_a_place_that_is_not_there_is_refused_with_a_code_that_the_agent_repairs(
        memory_with, action, fields):  # noqa: F811
    memory = memory_with(_sections(_page(GROCERIES, "Milch"), "Obst"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, action, list="groceries", items=["Milch"], **fields)

    assert refused.value.reason in ("no_list", "bad_request") and "Obst" in str(refused.value)
    assert memory.new_commits() == []


def test_an_item_that_changes_its_section_says_which_one_it_left(memory_with):  # noqa: F811
    memory = memory_with(_sections(_page(GROCERIES, "## Obst", "Milch"), "Obst", "Kühlregal"))

    answer = _sends(memory.curator, "move", list="groceries", items=["Milch"], section="Kühlregal")

    assert answer["changes"] == [{"item": "Milch", "list": "groceries", "section": "Kühlregal",
                                  "was": "open", "now": "open", "from_section": "Obst"}]


# ── A move to another list ────────────────────────────────────────────────

@pytest.mark.parametrize("box, line", [("", "- [ ] Batterien AA"), ("x ", "- [x] Batterien AA ✅ 2026-12-01")])
def test_a_move_is_one_commit_and_takes_the_tick_and_the_sub_items_along(memory_with, box, line):  # noqa: F811
    page = _page(GROCERIES, "Milch", "## Technik", f"{box}Batterien AA")[GROCERIES]
    memory = memory_with({GROCERIES: page + "  - [x] 8 Stück\n  die von Duracell\n"}, _page(BAUMARKT, "Farbe"))

    answer = _runs(memory, "move", "groceries", "Batterien AA", "--to", "baumarkt")

    assert _body(memory, BAUMARKT).endswith(f"{line}\n  - [x] 8 Stück\n  die von Duracell")
    assert _body(memory, GROCERIES) == "- [ ] Milch", "no heading and no sub-item is left behind"
    assert memory.new_commits() == [
        commit(by="homer", saying="chore(lists): homer moved Batterien AA from Groceries to Baumarkt")]
    assert (answer["path"], answer["summary"]) == (GROCERIES, "moved Batterien AA from Groceries to Baumarkt")


def test_the_answer_to_a_move_has_both_lists_and_tells_it_once(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch"), _page(BAUMARKT, "Farbe"))

    answer = _sends(memory.curator, "move", list="groceries", items=["Milch"], to_list="Baumarkt")

    assert answer["said"] == "moved Milch from Groceries to Baumarkt"
    assert [(a["list"], a["said"], a["changed"]) for a in answer["after"]] == [
        ("groceries", answer["said"], True), ("baumarkt", "", True)]
    assert [(c["list"], c["was"], c["now"]) for c in answer["changes"]] == [
        ("groceries", "open", "none"), ("baumarkt", "none", "open")]


@pytest.mark.parametrize("here, there, after", [
    ("Milch", "Milch", "Milch"), ("Milch", "x Milch", "Milch"),
    ("x Milch", "Milch", "Milch"), ("x Milch", "x Milch", "x Milch")])
def test_an_item_that_the_other_list_has_is_one_line_there(memory_with, here, there, after):  # noqa: F811
    """It is open when one of the two was, because someone still needs it."""
    memory = memory_with(_page(GROCERIES, here), _page(BAUMARKT, there, "Farbe"))

    _runs(memory, "move", "groceries", "Milch", "--to", "baumarkt")

    assert _lines(memory) == [] and _lines(memory, BAUMARKT) == [after, "Farbe"]
    assert len(memory.new_commits()) == 1


def test_a_merged_item_keeps_the_people_the_day_and_the_sub_items_of_both(memory_with):  # noqa: F811
    marge, homer = "[Marge](../people/marge.md)", "[Homer](../people/homer.md)"
    memory = memory_with(
        {GROCERIES: _page(GROCERIES, f"Farbe {homer} 📅 2027-02-01")[GROCERIES] + "  - weiß\n  - matt\n"},
        {BAUMARKT: _page(BAUMARKT, f"Farbe {marge}")[BAUMARKT] + "  - weiß\n- [ ] Pinsel\n"})

    _runs(memory, "move", "groceries", "Farbe", "--to", "baumarkt")

    assert _body(memory, BAUMARKT) == \
        f"- [ ] Farbe {marge} {homer} 📅 2027-02-01\n  - weiß\n  - matt\n- [ ] Pinsel"


def test_an_item_keeps_its_links_when_it_moves_to_a_persons_own_list(memory_with):  # noqa: F811
    """This is also true for a link in the words of an item or under it."""
    page = _page(GROCERIES, "Frag [Bart](../people/bart.md) nach Öl [Homer](../people/homer.md)")[GROCERIES]
    memory = memory_with({GROCERIES: page + "  - siehe [Liste](https://duff.example/a.md) und [Rezept](../notes/oil.md)\n"},
                         _page(HOMERS, "Auto"))

    _runs(memory, "move", "groceries", "Frag [Bart](../people/bart.md) nach Öl", "--to", "garage")

    assert _body(memory, HOMERS).splitlines()[1:] == [
        "- [ ] Frag [Bart](../../family/people/bart.md) nach Öl [Homer](../../family/people/homer.md)",
        "  - siehe [Liste](https://duff.example/a.md) und [Rezept](../../family/notes/oil.md)"]


def test_several_items_move_in_one_commit_in_their_order(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch", "Farbe", "Brot", "Pinsel"), _page(BAUMARKT, "Holz"))

    _runs(memory, "move", "groceries", "Pinsel", "Farbe", "--to", "baumarkt")

    assert _lines(memory) == ["Milch", "Brot"] and _lines(memory, BAUMARKT) == ["Holz", "Pinsel", "Farbe"]
    assert len(memory.new_commits()) == 1


@pytest.mark.parametrize("name", ["Milch", "Buttermilchh", "Eier"])
def test_a_move_takes_no_item_that_only_resembles_the_name(memory_with, name):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Buttermilch", "Bio Eier"), _page(BAUMARKT, "Farbe"))

    answer = _runs(memory, "move", "groceries", name, "--to", "baumarkt")

    assert answer["error"] == f"no item matching {name!r} on Groceries. Open items: Buttermilch; Bio Eier"
    assert memory.new_commits() == []


def test_a_move_asks_which_of_two_items_with_one_name(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "## Kühlregal", "Pizza", "## Tiefkühl", "Pizza"), _page(BAUMARKT, "Farbe"))

    answer = _runs(memory, "move", "groceries", "Pizza", "--to", "baumarkt")

    assert answer["error"].startswith("'Pizza' matches several items: \"Pizza (Kühlregal)\"; \"Pizza (Tiefkühl)\"")
    assert memory.new_commits() == []


def test_a_list_of_another_person_is_no_place_to_move_to(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch"), _page(GIFTS, "Ring"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, "move", list="groceries", items=["Milch"], to_list="gifts")

    assert refused.value.reason == "no_list" and "Lists: groceries." in str(refused.value)
    assert memory.new_commits() == []


# ── Dates ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("words", [("dates", "Zahnarzt"), ("Dates", "Zahnarzt"), ("Zahnarzt",)])
def test_an_add_to_the_calendar_without_a_day_is_refused_and_asks_for_it(memory_with, words):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch"), _page(DATES, "x Zahnarzt 📅 2027-03-01", kind="calendar"))

    assert "--due" in _runs(memory, "add", *words)["error"] and memory.new_commits() == []
    with pytest.raises(Refused) as refused:
        _sends(memory.curator, "add", items=["Zahnarzt"])
    assert refused.value.reason == "on_calendar"


def test_a_date_moves_between_a_list_and_the_calendar_with_its_day(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Kino 📅 2027-03-02"),
                         _page(DATES, "Zahnarzt 📅 2027-03-01", "Zoo 📅 2027-03-03", kind="calendar"))

    _runs(memory, "move", "groceries", "Kino", "--to", "calendar")
    assert _lines(memory, DATES) == ["Zahnarzt 📅 2027-03-01", "Kino 📅 2027-03-02", "Zoo 📅 2027-03-03"]

    _runs(memory, "move", "calendar", "Mon 1 Mar (in 59 days) Zahnarzt", "--to", "groceries")
    assert _lines(memory) == ["Zahnarzt 📅 2027-03-01"]


def test_the_same_name_on_another_day_stays_a_date_of_its_own(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Kino 📅 2027-03-09"), _page(DATES, "Kino 📅 2027-03-02", kind="calendar"))

    _runs(memory, "move", "groceries", "Kino", "--to", "calendar")

    assert _lines(memory, DATES) == ["Kino 📅 2027-03-02", "Kino 📅 2027-03-09"]


def test_an_add_with_a_day_a_person_or_private_still_works(memory_with):  # noqa: F811
    """These are made by the command. A day gives a ticked item a line of its own."""
    memory = memory_with(_page(GROCERIES, "x Kuchen"))

    _runs(memory, "add", "Kuchen", "--due", "2027-02-01", "--for", "homer")
    _runs(memory, "add", "calendar", "Arzt", "--due", "2027-02-01", "--private")

    assert _lines(memory) == ["x Kuchen", "Kuchen [Homer](../people/homer.md) 📅 2027-02-01"]
    assert _lines(memory, OWN_DATES) == ["Arzt 📅 2027-02-01"]


# ── What a request may not say, and nothing to change ─────────────────────

@pytest.mark.parametrize("action, fields, named", [
    ("add", {"all": True}, "all"), ("add", {"except": ["Brot"]}, "except"), ("add", {"to_list": "pharmacy"}, "to_list"),
    ("add", {"due": "2027-02-01"}, "due"), ("add", {"private": True}, "private"),
    ("move", {"all": True, "to_list": "pharmacy"}, "all"), ("move", {"topic": "camping"}, "topic"),
    ("tick", {"section": "Obst"}, "section"), ("remove", {"to_list": "pharmacy"}, "to_list"),
])
def test_a_field_of_another_action_is_refused_and_not_left_out(memory_with, action, fields, named):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch"), _page(PHARMACY, "Salbe"))

    with pytest.raises(Refused) as refused:
        _sends(memory.curator, action, list="groceries", items=["Milch"], **fields)

    assert refused.value.reason == "bad_request" and f"`{named}`" in str(refused.value)
    assert memory.new_commits() == []


def test_a_request_that_changes_nothing_writes_nothing_and_still_shows_the_list(memory_with):  # noqa: F811
    memory = memory_with(_sections(_page(GROCERIES, "## Obst", "Äpfel"), "Obst"), _page(PHARMACY, "Äpfel"))
    before = memory.text(GROCERIES), memory.text(PHARMACY)

    added = _sends(memory.curator, "add", list="groceries", items=["äpfel"])
    moved = _sends(memory.curator, "move", list="groceries", items=["Äpfel"], section="obst")

    for answer in (added, moved):
        assert [(a["list"], a["changed"]) for a in answer["after"]] == [("groceries", False)]
        assert answer["changes"][0]["reason"] == "already"
    assert (memory.text(GROCERIES), memory.text(PHARMACY)) == before and memory.new_commits() == []


# ── A list that changed in between ────────────────────────────────────────

class _Overtaken:
    """The real card store. Right before each of the first `times` commits, Marge writes `pages`."""

    def __init__(self, memory, *pages: dict[str, str], times: int = 1):
        self._memory, self._store, self._left = memory, memory.store, times
        self._pages = {path: text for page in pages for path, text in page.items()}

    def __getattr__(self, name):
        return getattr(self._store, name)

    def commit(self, changes, **how):
        if self._left:
            self._left -= 1
            self._memory.edited_in_forgejo({path: text + f"- [ ] Extra {self._left}\n"
                                            for path, text in self._pages.items()})
        return self._store.commit(changes, **how)


def test_a_second_try_still_adds_the_new_item(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Milch"))

    with curator_serving(_Overtaken(memory, _page(GROCERIES, "Milch", "x Brot")), TOKEN) as url:
        answer = _sends(url, "add", list="groceries", items=["Kaffee", "Brot"])

    assert _lines(memory) == ["Milch", "Brot", "Extra 0", "Kaffee"] and "not_found" not in answer
    assert [c["was"] for c in answer["changes"]] == ["none", "ticked"]


def test_a_second_try_for_one_list_keeps_what_the_other_got(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "x Milch"), _page(PHARMACY, "x Salbe"))

    with curator_serving(_Overtaken(memory, _page(GROCERIES, "x Milch")), TOKEN) as url:
        answer = _sends(url, "add", items=["Milch", "Salbe"])

    assert _lines(memory) == ["Milch", "Extra 0"] and _lines(memory, PHARMACY) == ["Salbe"]
    assert [a["list"] for a in answer["after"]] == ["groceries", "pharmacy"]


@pytest.mark.parametrize("pages, target", [
    pytest.param([_page(GROCERIES, "Farbe", "Brot")], ["Holz", "Farbe"], id="the list it leaves"),
    pytest.param([_page(BAUMARKT, "Holz", "Leim")], ["Holz", "Leim", "Extra 0", "Farbe"], id="the other list"),
])
def test_a_second_try_moves_the_item_on_the_newest_version_of_both_lists(memory_with, pages, target):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Farbe"), _page(BAUMARKT, "Holz"))

    with curator_serving(_Overtaken(memory, *pages), TOKEN) as url:
        _sends(url, "move", items=["Farbe"], to_list="baumarkt")

    assert "Farbe" not in _lines(memory) and _lines(memory, BAUMARKT) == target


def test_an_item_that_marge_takes_off_the_other_list_meanwhile_is_not_lost(memory_with):  # noqa: F811
    """The move had nothing to write there, because the item was on both lists."""
    memory = memory_with(_page(GROCERIES, "Farbe", "Milch"), _page(BAUMARKT, "Farbe", "Holz"))

    with curator_serving(_Overtaken(memory, _page(BAUMARKT, "Holz")), TOKEN) as url:
        _sends(url, "move", list="groceries", items=["Farbe"], to_list="baumarkt")

    assert _lines(memory) == ["Milch"] and _lines(memory, BAUMARKT) == ["Holz", "Extra 0", "Farbe"]


@pytest.mark.parametrize("action, fields", [("add", {}), ("move", {"to_list": "baumarkt"})])
def test_a_list_that_changes_twice_meanwhile_is_told_and_keeps_its_items(memory_with, action, fields):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Farbe"), _page(BAUMARKT, "Holz"))
    name = "Kaffee" if action == "add" else "Farbe"

    with curator_serving(_Overtaken(memory, _page(GROCERIES, "Farbe"), times=2), TOKEN) as url, \
            pytest.raises(Refused) as refused:
        _sends(url, action, list="groceries", items=[name], **fields)

    assert (refused.value.status, refused.value.reason) == (412, "changed")
    assert "Farbe" in _lines(memory) and _lines(memory, BAUMARKT) == ["Holz"]


def test_a_move_of_an_item_that_is_gone_meanwhile_says_so(memory_with):  # noqa: F811
    memory = memory_with(_page(GROCERIES, "Farbe"), _page(BAUMARKT, "Holz"))

    with curator_serving(_Overtaken(memory, _page(GROCERIES, "Milch")), TOKEN) as url:
        answer = _sends(url, "move", items=["Farbe"], to_list="baumarkt")

    assert answer["not_found"] == ["Farbe"] and "after" not in answer and _lines(memory, BAUMARKT) == ["Holz"]
